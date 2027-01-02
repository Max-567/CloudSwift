# -*- coding: utf-8 -*-
"""
CloudSwift v3.0 HyperEngine 超高并发异步下载内核：
- 基于 asyncio + aiohttp 协程池（单任务最高支持 256~512 并发通道，内存占用极低）
- IDM 同款「动态分片窃取 (Work-Stealing Dynamic Segmentation)」：
  任意通道提前完成时，自动把最慢通道的剩余区段一刀切半接手，全程满通道拉满带宽，彻底告别卡 99%
- 独立异步合并写盘线程：零锁竞争、大块合并落盘，高并发不卡硬盘
- 按网盘域名智能匹配最佳并发数 + 429/503 自适应限速退避 + 磁盘空间预检 + 失败自动重试
"""

import asyncio
import ctypes
import json
import os
import queue
import re
import shlex
import shutil
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

import aiohttp
import requests
import urllib3
from PySide6.QtCore import QObject, Signal

from .config import (
    CLOUD_DRIVES,
    DRIVE_SMART_CONCURRENCY,
    PERFORMANCE_MODES,
    AppConfig,
    get_data_dir,
)

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def sanitize_filename(name: str) -> str:
    """清理 Windows 非法文件名字符"""
    if not name:
        return f"download_{int(time.time())}"
    name = unquote(name).strip()
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name)
    name = name.strip(". ")
    return name[:200] if name else f"download_{int(time.time())}"


def format_size(num_bytes: float) -> str:
    if num_bytes < 0:
        return "未知"
    units = ["B", "KB", "MB", "GB", "TB"]
    val = float(num_bytes)
    for u in units:
        if val < 1024.0 or u == units[-1]:
            return f"{val:.2f} {u}" if u != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.2f} TB"


def format_eta(seconds: float) -> str:
    if seconds <= 0 or seconds > 86400 * 7:
        return "--:--"
    sec = int(seconds)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def parse_curl_or_url(raw_text: str) -> Tuple[str, Dict[str, str], Optional[str]]:
    """
    智能解析纯 URL 或完整 cURL 命令。
    返回: (url, headers_dict, filename_or_none)
    """
    text = raw_text.strip()
    if not text:
        return "", {}, None

    text = re.sub(r"[\^\\]\r?\n\s*", " ", text)

    if not text.lower().startswith("curl "):
        m = re.search(r"https?://[^\s'\"<>]+", text)
        return (m.group(0) if m else text), {}, None

    try:
        tokens = shlex.split(text, posix=True)
    except Exception:
        tokens = text.split()

    url = ""
    headers: Dict[str, str] = {}
    filename: Optional[str] = None
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("-H", "--header") and i + 1 < len(tokens):
            hdr = tokens[i + 1]
            if ":" in hdr:
                k, v = hdr.split(":", 1)
                headers[k.strip()] = v.strip()
            i += 2
        elif tok in ("-A", "--user-agent") and i + 1 < len(tokens):
            headers["User-Agent"] = tokens[i + 1]
            i += 2
        elif tok in ("-e", "--referer") and i + 1 < len(tokens):
            headers["Referer"] = tokens[i + 1]
            i += 2
        elif tok in ("-b", "--cookie") and i + 1 < len(tokens):
            headers["Cookie"] = tokens[i + 1]
            i += 2
        elif tok in ("-o", "--output") and i + 1 < len(tokens):
            filename = os.path.basename(tokens[i + 1])
            i += 2
        elif tok.startswith("http://") or tok.startswith("https://"):
            url = tok
            i += 1
        else:
            i += 1

    return url, headers, filename


def detect_smart_concurrency(url: str, headers: Dict[str, str], config: AppConfig) -> int:
    """根据性能模式与网盘特征智能计算最佳并发通道数"""
    mode_key = config.get("performance_mode", "turbo")
    mode_info = PERFORMANCE_MODES.get(mode_key, PERFORMANCE_MODES["turbo"])
    mode_cap = int(mode_info["max_conn"])

    if not config.get("smart_drive_concurrency", True):
        return max(1, min(512, int(config.get("threads_per_task", mode_cap))))

    probe_str = (url + " " + headers.get("Referer", "") + " " + headers.get("referer", "")).lower()
    for d in CLOUD_DRIVES:
        for dom in d.get("domains", []):
            if dom in probe_str:
                rec = DRIVE_SMART_CONCURRENCY.get(d["id"], 64)
                # 狂暴模式下允许夸克/UC 等高速网盘拉到 mode_cap (256)
                if mode_key == "overload" and d["id"] in ("quark", "uc", "alipan", "cmcc", "pan123"):
                    return min(512, max(rec, mode_cap))
                return min(mode_cap, rec)

    return mode_cap


@dataclass
class DownloadTask:
    id: str
    url: str
    filename: str
    save_dir: str
    headers: Dict[str, str] = field(default_factory=dict)
    threads: int = 128
    status: str = "waiting"  # waiting | downloading | paused | completed | error
    total_size: int = 0
    downloaded: int = 0
    speed: float = 0.0
    error_msg: str = ""
    created_at: float = field(default_factory=time.time)
    source: str = "手动"  # 手动 | LinkSwift | 浏览器拦截
    supports_range: bool = False
    # 动态分片池：[[start, end, current_pos], ...]
    chunks: List[List[int]] = field(default_factory=list)
    retry_count: int = 0
    throttle_level: int = 0
    active_conns: int = 0  # 当前实时活跃连接通道数

    @property
    def file_path(self) -> Path:
        return Path(self.save_dir) / self.filename

    @property
    def part_path(self) -> Path:
        return Path(self.save_dir) / (self.filename + ".cspart")

    @property
    def progress(self) -> float:
        if self.status == "completed":
            return 100.0
        if self.total_size <= 0:
            return 0.0
        return min(100.0, (self.downloaded / self.total_size) * 100.0)

    def export_curl_command(self) -> str:
        parts = ["curl", "-L", f'"{self.url}"']
        for k, v in self.headers.items():
            safe_v = str(v).replace('"', '\\"')
            parts.append(f'-H "{k}: {safe_v}"')
        parts.append(f'-o "{self.filename}"')
        return " ".join(parts)

    def export_aria2c_command(self) -> str:
        conns = min(16, max(1, self.threads))
        parts = ["aria2c", "-x", str(conns), "-s", str(conns), "-c"]
        for k, v in self.headers.items():
            safe_v = str(v).replace('"', '\\"')
            if k.lower() == "user-agent":
                parts.append(f'--user-agent="{safe_v}"')
            elif k.lower() == "referer":
                parts.append(f'--referer="{safe_v}"')
            else:
                parts.append(f'--header="{k}: {safe_v}"')
        parts.append(f'-o "{self.filename}"')
        parts.append(f'"{self.url}"')
        return " ".join(parts)

    def to_persist_dict(self) -> dict:
        d = asdict(self)
        d["speed"] = 0.0
        d["throttle_level"] = 0
        d["active_conns"] = 0
        if d["status"] == "downloading":
            d["status"] = "paused"
        return d


def _preallocate_sparse_file(path: Path, size: int):
    """在 Windows NTFS 上以稀疏文件方式瞬时预分配大文件（5GB+ 耗时 <1ms，零全零写盘阻塞）"""
    with open(path, "wb") as f:
        if sys.platform == "win32" and size > 0:
            try:
                import msvcrt
                handle = msvcrt.get_osfhandle(f.fileno())
                FSCTL_SET_SPARSE = 0x000900C4
                bytes_ret = ctypes.c_ulong(0)
                ctypes.windll.kernel32.DeviceIoControl(
                    ctypes.c_void_p(handle),
                    FSCTL_SET_SPARSE,
                    None,
                    0,
                    None,
                    0,
                    ctypes.byref(bytes_ret),
                    None,
                )
            except Exception:
                pass
        if size > 0:
            f.seek(size - 1)
            f.write(b"\0")


class AsyncDiskWriter:
    """独立专属落盘线程：单文件句柄复用 + 批量合并写入，彻底消除高并发磁盘 IO 争抢"""

    def __init__(self, part_path: Path):
        self.part_path = part_path
        self._q: "queue.Queue[Optional[Tuple[int, bytes]]]" = queue.Queue(maxsize=256)
        self._error: Optional[Exception] = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def write(self, offset: int, data: bytes):
        if self._error:
            raise self._error
        self._q.put((offset, data))

    def close(self):
        self._q.put(None)
        self._thread.join(timeout=15)
        if self._error:
            raise self._error

    def _run(self):
        try:
            with open(self.part_path, "r+b") as f:
                while True:
                    item = self._q.get()
                    if item is None:
                        f.flush()
                        break
                    offset, data = item
                    f.seek(offset)
                    f.write(data)
        except Exception as e:
            self._error = e


class DownloadManager(QObject):
    """CloudSwift v3.0 HyperEngine 下载管理器"""

    task_added = Signal(str)
    task_updated = Signal(str)
    task_removed = Signal(str)
    task_completed = Signal(str, str)
    global_speed_updated = Signal(float, int)

    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self.config = config
        self.history_path = get_data_dir() / "tasks.json"
        self.tasks: Dict[str, DownloadTask] = {}
        self._order: List[str] = []
        self._stop_events: Dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._load_history()

        self._shutting_down = False
        self._ticker = threading.Thread(target=self._speed_loop, daemon=True)
        self._ticker.start()

    def _load_history(self):
        if not self.history_path.exists():
            return
        try:
            raw = json.loads(self.history_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                valid_fields = set(DownloadTask.__dataclass_fields__.keys())
                for item in raw:
                    try:
                        cleaned = {k: v for k, v in item.items() if k in valid_fields}
                        t = DownloadTask(**cleaned)
                        if t.status in ("downloading", "waiting"):
                            t.status = "paused"
                        self.tasks[t.id] = t
                        self._order.append(t.id)
                    except Exception:
                        continue
        except Exception:
            pass

    def save_history(self):
        with self._lock:
            data = [self.tasks[tid].to_persist_dict() for tid in self._order if tid in self.tasks]
        try:
            self.history_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def get_all_tasks(self) -> List[DownloadTask]:
        with self._lock:
            return [self.tasks[tid] for tid in reversed(self._order) if tid in self.tasks]

    def get_task(self, task_id: str) -> Optional[DownloadTask]:
        with self._lock:
            return self.tasks.get(task_id)

    def add_task(
        self,
        url: str,
        filename: Optional[str] = None,
        save_dir: Optional[str] = None,
        headers: Optional[Dict[str, str]] = None,
        threads: Optional[int] = None,
        source: str = "手动",
        auto_start: bool = True,
    ) -> str:
        url = url.strip()
        save_dir = save_dir or self.config.get("download_dir")
        Path(save_dir).mkdir(parents=True, exist_ok=True)

        if not filename:
            parsed = urlparse(url)
            base = os.path.basename(parsed.path)
            filename = sanitize_filename(base) if base else f"file_{int(time.time())}.bin"
        else:
            filename = sanitize_filename(filename)

        filename = self._ensure_unique_filename(save_dir, filename)

        final_headers = dict(headers or {})
        if not any(k.lower() == "user-agent" for k in final_headers):
            final_headers["User-Agent"] = self.config.get("default_user_agent")

        chosen_threads = (
            max(1, min(512, int(threads)))
            if threads
            else detect_smart_concurrency(url, final_headers, self.config)
        )

        task_id = uuid.uuid4().hex[:12]
        task = DownloadTask(
            id=task_id,
            url=url,
            filename=filename,
            save_dir=save_dir,
            headers=final_headers,
            threads=chosen_threads,
            status="waiting" if auto_start else "paused",
            source=source,
        )

        with self._lock:
            self.tasks[task_id] = task
            self._order.append(task_id)
        self.save_history()
        self.task_added.emit(task_id)

        if auto_start:
            self._schedule_queue()
        return task_id

    def _ensure_unique_filename(self, save_dir: str, filename: str) -> str:
        p = Path(save_dir) / filename
        if not p.exists() and not Path(str(p) + ".cspart").exists():
            return filename
        stem = p.stem
        suffix = p.suffix
        for idx in range(1, 1000):
            cand = f"{stem} ({idx}){suffix}"
            cp = Path(save_dir) / cand
            if not cp.exists() and not Path(str(cp) + ".cspart").exists():
                return cand
        return f"{stem}_{int(time.time())}{suffix}"

    def _schedule_queue(self):
        max_conc = int(self.config.get("max_concurrent_tasks", 3))
        to_start: List[str] = []
        with self._lock:
            running = sum(1 for t in self.tasks.values() if t.status == "downloading")
            for tid in self._order:
                if running >= max_conc:
                    break
                t = self.tasks.get(tid)
                if t and t.status == "waiting":
                    t.status = "downloading"
                    t.error_msg = ""
                    ev = threading.Event()
                    self._stop_events[tid] = ev
                    to_start.append(tid)
                    running += 1
        for tid in to_start:
            self.task_updated.emit(tid)
            threading.Thread(target=self._run_task, args=(tid,), daemon=True).start()

    def pause_task(self, task_id: str):
        with self._lock:
            t = self.tasks.get(task_id)
            if not t:
                return
            ev = self._stop_events.get(task_id)
            if ev:
                ev.set()
            if t.status in ("downloading", "waiting"):
                t.status = "paused"
                t.speed = 0.0
                t.active_conns = 0
        self.save_history()
        self.task_updated.emit(task_id)
        self._schedule_queue()

    def resume_task(self, task_id: str):
        with self._lock:
            t = self.tasks.get(task_id)
            if not t or t.status in ("downloading", "completed"):
                return
            t.status = "waiting"
            t.error_msg = ""
        self.task_updated.emit(task_id)
        self._schedule_queue()

    def remove_task(self, task_id: str, delete_file: bool = False):
        self.pause_task(task_id)
        with self._lock:
            t = self.tasks.pop(task_id, None)
            if task_id in self._order:
                self._order.remove(task_id)
            self._stop_events.pop(task_id, None)
        if t and delete_file:
            for p in (t.file_path, t.part_path):
                try:
                    if p.exists():
                        p.unlink()
                except Exception:
                    pass
        elif t:
            if t.status != "completed" and t.part_path.exists():
                try:
                    t.part_path.unlink()
                except Exception:
                    pass
        self.save_history()
        self.task_removed.emit(task_id)

    def pause_all(self):
        with self._lock:
            ids = list(self._order)
        for tid in ids:
            t = self.get_task(tid)
            if t and t.status in ("downloading", "waiting"):
                self.pause_task(tid)

    def resume_all(self):
        with self._lock:
            ids = list(self._order)
        for tid in ids:
            t = self.get_task(tid)
            if t and t.status in ("paused", "error"):
                self.resume_task(tid)

    def shutdown(self):
        self._shutting_down = True
        self.pause_all()
        self.save_history()

    def _probe_url(self, task: DownloadTask) -> Tuple[int, bool, Optional[str]]:
        """探测文件总大小、Range 支持与服务器文件名"""
        headers = dict(task.headers)
        headers["Range"] = "bytes=0-0"
        session = requests.Session()
        session.verify = False
        resp = session.get(task.url, headers=headers, stream=True, timeout=25, allow_redirects=True)
        try:
            resp.raise_for_status()
            total_size = 0
            supports_range = False
            cd_name = None

            cd = resp.headers.get("Content-Disposition", "")
            if cd:
                m = re.search(r"filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;\r\n]+)", cd)
                if m:
                    cd_name = sanitize_filename(unquote(m.group(1).strip('"\'')))
                else:
                    m2 = re.search(r'filename\s*=\s*"?([^";\r\n]+)"?', cd)
                    if m2:
                        raw_fn = m2.group(1).strip()
                        try:
                            raw_fn = raw_fn.encode("latin-1").decode("utf-8")
                        except Exception:
                            pass
                        cd_name = sanitize_filename(raw_fn)

            if resp.status_code == 206:
                supports_range = True
                cr = resp.headers.get("Content-Range", "")
                m = re.search(r"/(\d+)$", cr)
                if m:
                    total_size = int(m.group(1))
            else:
                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit():
                    total_size = int(cl)
                if resp.headers.get("Accept-Ranges", "").lower() == "bytes" and total_size > 0:
                    supports_range = True

            if resp.url and resp.url != task.url:
                task.url = resp.url

            return total_size, supports_range, cd_name
        finally:
            resp.close()
            session.close()

    def _run_task(self, task_id: str):
        task = self.get_task(task_id)
        if not task:
            return
        stop_ev = self._stop_events.get(task_id)
        if not stop_ev:
            return

        try:
            if task.total_size <= 0 or not task.part_path.exists():
                total_size, supports_range, cd_name = self._probe_url(task)
                if stop_ev.is_set():
                    return

                # 磁盘剩余空间预检
                if total_size > 0:
                    free_bytes = shutil.disk_usage(task.save_dir).free
                    if free_bytes < total_size + 10 * 1024 * 1024:
                        raise IOError(
                            f"磁盘剩余空间不足（需要 {format_size(total_size)}，可用 {format_size(free_bytes)}）"
                        )

                task.total_size = total_size
                task.supports_range = supports_range
                if cd_name and (task.filename.startswith("file_") or task.filename.endswith(".bin")):
                    task.filename = self._ensure_unique_filename(task.save_dir, cd_name)

                # 按文件大小自适应切分初始分片（每片最小 256KB，最多 task.threads 片）
                if supports_range and total_size >= 512 * 1024:
                    min_chunk = 256 * 1024
                    num_chunks = min(task.threads, max(1, total_size // min_chunk))
                    chunk_size = total_size // num_chunks
                    task.chunks = []
                    for i in range(num_chunks):
                        s = i * chunk_size
                        e = (total_size - 1) if i == num_chunks - 1 else (s + chunk_size - 1)
                        task.chunks.append([s, e, s])
                    _preallocate_sparse_file(task.part_path, total_size)
                else:
                    task.chunks = [[0, max(0, total_size - 1), 0]]
                    with open(task.part_path, "wb") as f:
                        pass
                task.downloaded = 0
                self.save_history()
                self.task_updated.emit(task_id)

            if task.supports_range and len(task.chunks) > 1:
                asyncio.run(self._download_hyper_async(task, stop_ev))
            else:
                self._download_single_stream(task, stop_ev)

            if stop_ev.is_set():
                return

            if task.file_path.exists():
                try:
                    task.file_path.unlink()
                except Exception:
                    pass
            os.replace(task.part_path, task.file_path)

            with self._lock:
                task.status = "completed"
                task.speed = 0.0
                task.active_conns = 0
                if task.total_size > 0:
                    task.downloaded = task.total_size
                else:
                    task.total_size = task.downloaded
            self.save_history()
            self.task_updated.emit(task_id)
            self.task_completed.emit(task_id, task.filename)

        except Exception as e:
            if not stop_ev.is_set():
                auto_retry = bool(self.config.get("auto_retry_on_error", True))
                with self._lock:
                    task.speed = 0.0
                    task.active_conns = 0
                    if auto_retry and task.retry_count < 2 and "空间不足" not in str(e):
                        task.retry_count += 1
                        task.status = "error"
                        task.error_msg = f"连接异常（将在3分钟后自动第 {task.retry_count}/2 轮重试）: {str(e)[:120]}"
                        should_sched_retry = True
                    else:
                        task.status = "error"
                        task.error_msg = str(e)[:200]
                        should_sched_retry = False
                self.save_history()
                self.task_updated.emit(task_id)
                if should_sched_retry:
                    threading.Thread(
                        target=self._delayed_auto_retry,
                        args=(task_id, 180),
                        daemon=True,
                    ).start()
        finally:
            self._schedule_queue()

    def _delayed_auto_retry(self, task_id: str, delay_sec: int = 180):
        for _ in range(delay_sec):
            if self._shutting_down:
                return
            t = self.get_task(task_id)
            if not t or t.status != "error":
                return
            time.sleep(1)
        t = self.get_task(task_id)
        if t and t.status == "error" and not self._shutting_down:
            self.resume_task(task_id)

    async def _download_hyper_async(self, task: DownloadTask, stop_ev: threading.Event):
        """
        HyperEngine 核心：
        - aiohttp 异步协程池（突破多线程 GIL 与系统线程栈瓶颈）
        - IDM 动态分片窃取（Work-Stealing）：快通道自动切分接手慢通道的剩余区段
        - AsyncDiskWriter 独立落盘线程批量合并写入
        - 429/503 自适应限速退避
        """
        mode_key = self.config.get("performance_mode", "turbo")
        buf_kb = int(PERFORMANCE_MODES.get(mode_key, PERFORMANCE_MODES["turbo"])["write_buf_kb"])
        flush_threshold = buf_kb * 1024

        writer = AsyncDiskWriter(task.part_path)
        chunk_lock = asyncio.Lock()
        errors: List[Exception] = []
        task.throttle_level = 0
        task.active_conns = 0

        # 待认领分片队列
        ready_indices: asyncio.Queue[int] = asyncio.Queue()
        for idx, (_s, e, cur) in enumerate(task.chunks):
            if cur <= e:
                ready_indices.put_nowait(idx)

        async def try_steal_chunk() -> Optional[int]:
            """IDM 动态分片窃取：找剩余最多的未完成分片，从中间一刀切半给空闲协程"""
            async with chunk_lock:
                best_idx = -1
                best_rem = 0
                for idx, (_s, e, cur) in enumerate(task.chunks):
                    rem = e - cur + 1
                    if rem > best_rem:
                        best_rem = rem
                        best_idx = idx
                # 仅当剩余字节 >= 512KB 时才值得切半窃取
                if best_idx >= 0 and best_rem >= 512 * 1024:
                    _s, old_end, cur = task.chunks[best_idx]
                    mid = cur + (old_end - cur) // 2
                    task.chunks[best_idx][1] = mid
                    new_idx = len(task.chunks)
                    task.chunks.append([mid + 1, old_end, mid + 1])
                    return new_idx
                return None

        connector = aiohttp.TCPConnector(
            limit=0,
            limit_per_host=0,
            ttl_dns_cache=300,
            ssl=False,
            force_close=False,
        )
        timeout = aiohttp.ClientTimeout(total=None, connect=20, sock_read=45)

        async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
            worker_count = min(task.threads, max(1, len(task.chunks)))

            async def channel_worker():
                while not stop_ev.is_set():
                    try:
                        chunk_idx = ready_indices.get_nowait()
                    except asyncio.QueueEmpty:
                        stolen = await try_steal_chunk()
                        if stolen is None:
                            return
                        chunk_idx = stolen

                    retries = 5
                    for attempt in range(retries):
                        if stop_ev.is_set():
                            return
                        c_start, c_end, c_cur = task.chunks[chunk_idx]
                        if c_cur > c_end:
                            break

                        if task.throttle_level > 0:
                            await asyncio.sleep(min(3.0, 0.4 * task.throttle_level))

                        headers = dict(task.headers)
                        headers["Range"] = f"bytes={c_cur}-{c_end}"
                        task.active_conns += 1
                        try:
                            async with session.get(task.url, headers=headers, allow_redirects=True) as resp:
                                if resp.status in (429, 503):
                                    task.throttle_level = min(6, task.throttle_level + 1)
                                    raise aiohttp.ClientResponseError(
                                        resp.request_info,
                                        resp.history,
                                        status=resp.status,
                                        message=f"限速退避 ({resp.status})",
                                    )
                                if resp.status >= 400:
                                    raise aiohttp.ClientResponseError(
                                        resp.request_info,
                                        resp.history,
                                        status=resp.status,
                                        message=f"HTTP {resp.status}",
                                    )

                                buf = bytearray()
                                write_pos = c_cur
                                last_flush = time.monotonic()
                                async for data in resp.content.iter_chunked(32768):
                                    if stop_ev.is_set():
                                        break
                                    if not data:
                                        continue

                                    # 动态读取最新 end（可能已被其他快通道窃取了后半段）
                                    cur_end = task.chunks[chunk_idx][1]
                                    max_need = cur_end - (write_pos + len(buf)) + 1
                                    if max_need <= 0:
                                        break
                                    take = data[:max_need] if len(data) > max_need else data
                                    buf.extend(take)
                                    # 收到网络数据立即实时累加进度，让速度与进度条零延迟响应
                                    task.downloaded += len(take)

                                    # 可选全局限速控制（MB/s，0 = 不限速）
                                    limit_mb = float(self.config.get("speed_limit_mbps", 0) or 0)
                                    if limit_mb > 0 and task.speed > limit_mb * 1024 * 1024:
                                        await asyncio.sleep(0.08)

                                    now_m = time.monotonic()
                                    if (
                                        len(buf) >= flush_threshold
                                        or (now_m - last_flush) >= 1.0
                                        or (write_pos + len(buf) > cur_end)
                                    ):
                                        n = len(buf)
                                        writer.write(write_pos, bytes(buf))
                                        write_pos += n
                                        task.chunks[chunk_idx][2] = write_pos
                                        buf.clear()
                                        last_flush = now_m
                                        if task.throttle_level > 0:
                                            task.throttle_level = max(0, task.throttle_level - 1)
                                        if write_pos > cur_end:
                                            break

                                if buf:
                                    n = len(buf)
                                    writer.write(write_pos, bytes(buf))
                                    write_pos += n
                                    task.chunks[chunk_idx][2] = write_pos
                                    buf.clear()

                            # 校验分片是否完整接收
                            if not stop_ev.is_set() and task.chunks[chunk_idx][2] <= task.chunks[chunk_idx][1]:
                                raise IOError("分片未完整接收，自动重连补齐尾片")
                            break
                        except Exception as ex:
                            if attempt == retries - 1:
                                errors.append(ex)
                            else:
                                task.throttle_level = min(6, task.throttle_level + 1)
                                await asyncio.sleep(min(6.0, 0.9 * (attempt + 1)))
                        finally:
                            task.active_conns = max(0, task.active_conns - 1)

            try:
                workers = [asyncio.create_task(channel_worker()) for _ in range(worker_count)]
                await asyncio.gather(*workers)
            finally:
                writer.close()

        if errors and not stop_ev.is_set():
            # 若仍有未完成的字节，抛出异常触发自动重试
            incomplete = any(cur <= e for _s, e, cur in task.chunks)
            if incomplete:
                raise errors[0]

    def _download_single_stream(self, task: DownloadTask, stop_ev: threading.Event):
        headers = dict(task.headers)
        existing = task.part_path.stat().st_size if task.part_path.exists() else 0
        mode = "wb"
        if task.supports_range and existing > 0:
            headers["Range"] = f"bytes={existing}-"
            mode = "ab"
            task.downloaded = existing
        else:
            task.downloaded = 0

        task.active_conns = 1
        session = requests.Session()
        session.verify = False
        try:
            with session.get(task.url, headers=headers, stream=True, timeout=30) as resp:
                resp.raise_for_status()
                if resp.status_code == 200 and mode == "ab":
                    mode = "wb"
                    task.downloaded = 0
                with open(task.part_path, mode) as f:
                    for data in resp.iter_content(chunk_size=131072):
                        if stop_ev.is_set():
                            break
                        if data:
                            f.write(data)
                            task.downloaded += len(data)
        finally:
            task.active_conns = 0
            session.close()

    def _speed_loop(self):
        last_bytes: Dict[str, int] = {}
        last_save = time.time()
        while not self._shutting_down:
            time.sleep(0.6)
            total_speed = 0.0
            active_count = 0
            updated_ids: List[str] = []

            with self._lock:
                for tid, task in list(self.tasks.items()):
                    if task.status == "downloading":
                        active_count += 1
                        prev = last_bytes.get(tid, task.downloaded)
                        delta = max(0, task.downloaded - prev)
                        inst_speed = delta / 0.6
                        task.speed = inst_speed if task.speed == 0 else (task.speed * 0.35 + inst_speed * 0.65)
                        last_bytes[tid] = task.downloaded
                        total_speed += task.speed
                        updated_ids.append(tid)
                    else:
                        last_bytes.pop(tid, None)

            for tid in updated_ids:
                self.task_updated.emit(tid)
            self.global_speed_updated.emit(total_speed, active_count)

            if active_count > 0 and (time.time() - last_save) >= 5.0:
                self.save_history()
                last_save = time.time()
