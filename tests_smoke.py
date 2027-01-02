# -*- coding: utf-8 -*-
"""CloudSwift 全链路端到端自测脚本"""

import os
import sys
import tempfile
import time
from pathlib import Path

import requests
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from src.config import AppConfig
from src.downloader import DownloadManager, parse_curl_or_url
from src.gm_bridge import GMStore, build_linkswift_bundle_js
from src.rpc_server import Aria2CompatServer


def test_curl_parser():
    cmd = (
        "curl 'https://example.com/file.zip?a=1' "
        "-H 'Referer: https://pan.baidu.com/' "
        "-A 'netdisk;P2SP' -b 'BDUSS=abc123' -o '测试文件.zip'"
    )
    url, headers, fn = parse_curl_or_url(cmd)
    assert url == "https://example.com/file.zip?a=1", f"bad url: {url}"
    assert headers.get("Referer") == "https://pan.baidu.com/"
    assert headers.get("User-Agent") == "netdisk;P2SP"
    assert headers.get("Cookie") == "BDUSS=abc123"
    assert fn == "测试文件.zip"
    print("[PASS] cURL 解析测试通过")


def test_linkswift_bundle():
    store = GMStore()
    js = build_linkswift_bundle_js(store, rpc_port=6800)
    assert len(js) > 500000, f"bundle too small: {len(js)}"
    assert "GM_xmlhttpRequest" in js
    assert "LinkSwift" in js
    print(f"[PASS] LinkSwift 离线注入包生成成功 ({len(js)} chars)")


def test_rpc_and_real_download():
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AppConfig()
    test_port = 16801
    cfg.data["rpc_port"] = test_port
    tmp_dir = tempfile.mkdtemp(prefix="cloudswift_test_")
    cfg.data["download_dir"] = tmp_dir

    mgr = DownloadManager(cfg)
    rpc = Aria2CompatServer(cfg, mgr)
    assert rpc.start(), "RPC server failed to start"

    try:
        # 1. 测试 aria2.getVersion
        r1 = requests.post(
            f"http://127.0.0.1:{test_port}/jsonrpc",
            json={"jsonrpc": "2.0", "id": "1", "method": "aria2.getVersion", "params": []},
            timeout=5,
        ).json()
        assert r1["result"]["version"] == "1.37.0"
        print("[PASS] Aria2 RPC getVersion 响应正常")

        # 2. 通过 Aria2 RPC 推送一个真实文件下载（GitHub raw README）
        test_url = "https://raw.githubusercontent.com/hmjz100/LinkSwift/main/README.md"
        r2 = requests.post(
            f"http://127.0.0.1:{test_port}/jsonrpc",
            json={
                "jsonrpc": "2.0",
                "id": "2",
                "method": "aria2.addUri",
                "params": [[test_url], {"out": "linkswift_readme_test.md", "dir": tmp_dir}],
            },
            timeout=5,
        ).json()
        gid = r2["result"]
        assert gid, "no gid returned"
        print(f"[PASS] Aria2 RPC addUri 接管成功, gid={gid}")

        # 等待下载完成
        deadline = time.time() + 25
        while time.time() < deadline:
            app.processEvents()
            t = mgr.get_task(gid)
            if t and t.status in ("completed", "error"):
                break
            time.sleep(0.2)

        t = mgr.get_task(gid)
        assert t and t.status == "completed", f"download failed: {t.status if t else None} {t.error_msg if t else ''}"
        out_file = Path(tmp_dir) / "linkswift_readme_test.md"
        assert out_file.exists() and out_file.stat().st_size > 1000
        print(f"[PASS] 真实多线程下载完成: {out_file} ({out_file.stat().st_size} bytes)")
    finally:
        mgr.shutdown()
        rpc.stop()


def test_gui_boot():
    from src.main_window import MainWindow
    app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow()
    win.show()
    # 运行 1.5 秒事件循环验证窗口渲染与网盘视图加载无报错
    QTimer.singleShot(1500, app.quit)
    app.exec()
    win.close()
    print("[PASS] 主窗口与八大网盘视图初始化无异常")


def test_v2_features():
    from src.config import CLOUD_DRIVES
    from src.downloader import DownloadTask
    from src.share_parser import parse_share_text
    import cv2

    assert len(CLOUD_DRIVES) >= 10, f"expected >=10 drives, got {len(CLOUD_DRIVES)}"

    # 测试带口令/提取码的分享文案解析
    s1 = parse_share_text("我用夸克网盘分享了「电影.mkv」，点击链接即可保存：https://pan.quark.cn/s/abc123456 提取码：8899")
    assert s1 and s1.drive_id == "quark" and s1.passcode == "8899" and "pwd=8899" in s1.url
    s2 = parse_share_text("115分享 https://115.com/s/sw3abc123 访问码: ab12")
    assert s2 and s2.drive_id == "pan115" and s2.passcode == "ab12"
    s3 = parse_share_text("https://mypikpak.com/s/VO123456")
    assert s3 and s3.drive_id == "pikpak"

    # 测试 cURL / aria2c 导出命令
    t = DownloadTask(
        id="t1",
        url="https://cdn.example.com/demo.mp4",
        filename="demo.mp4",
        save_dir=".",
        headers={"User-Agent": "TestUA", "Referer": "https://pan.quark.cn/"},
        threads=16,
    )
    curl_cmd = t.export_curl_command()
    aria_cmd = t.export_aria2c_command()
    assert 'curl -L "https://cdn.example.com/demo.mp4"' in curl_cmd
    assert '--user-agent="TestUA"' in aria_cmd and '--referer="https://pan.quark.cn/"' in aria_cmd

    # 验证 OpenCV QRCodeDetector 可用
    det = cv2.QRCodeDetector()
    assert det is not None
    print(f"[PASS] v2.0 特性测试通过（{len(CLOUD_DRIVES)} 家网盘、口令解析、导出 cURL/aria2c、QR 引擎就绪）")


def test_hyperengine_work_stealing_sha256():
    """在本地启动支持 HTTP Range 的测试服务器，实测 HyperEngine 多通道动态窃取分片 + SHA256 零损坏校验"""
    import hashlib
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    payload = os.urandom(6 * 1024 * 1024 + 137)  # 6MB + 非对齐尾字节
    expected_sha256 = hashlib.sha256(payload).hexdigest()

    class RangeHandler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                s_str, e_str = rng[6:].split("-", 1)
                s = int(s_str)
                e = int(e_str) if e_str else len(payload) - 1
                e = min(e, len(payload) - 1)
                part = payload[s : e + 1]
                self.send_response(206)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {s}-{e}/{len(payload)}")
                self.send_header("Content-Length", str(len(part)))
                self.end_headers()
                self.wfile.write(part)
            else:
                self.send_response(200)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AppConfig()
    tmp_dir = tempfile.mkdtemp(prefix="cs_hyper_")
    cfg.data["download_dir"] = tmp_dir
    cfg.data["performance_mode"] = "overload"
    mgr = DownloadManager(cfg)

    try:
        tid = mgr.add_task(
            url=f"http://127.0.0.1:{port}/hyper_test.bin",
            filename="hyper_test.bin",
            threads=32,
            source="压测",
        )
        deadline = time.time() + 20
        while time.time() < deadline:
            app.processEvents()
            t = mgr.get_task(tid)
            if t and t.status in ("completed", "error"):
                break
            time.sleep(0.05)

        t = mgr.get_task(tid)
        assert t and t.status == "completed", f"HyperEngine failed: {t.status if t else None} {t.error_msg if t else ''}"
        out_p = Path(tmp_dir) / "hyper_test.bin"
        actual_sha256 = hashlib.sha256(out_p.read_bytes()).hexdigest()
        assert actual_sha256 == expected_sha256, "SHA256 mismatch!"
        print(f"[PASS] HyperEngine 32通道动态分片压测通过 (6MB, chunks={len(t.chunks)}, SHA256=100%匹配)")
    finally:
        mgr.shutdown()
        srv.shutdown()
        srv.server_close()


def test_v4_prism_modules():
    """实测 v4.0 整合模块：yt-dlp 引擎、hf-mirror.com 真实接口、局域网扫码快传服务与二维码生成"""
    import yt_dlp
    from src.ui_lan_send import LanSendPanel, make_qr_pixmap

    assert yt_dlp.YoutubeDL is not None

    # 实测 hf-mirror.com 拉取真实模型文件列表
    r = requests.get("https://hf-mirror.com/api/models/Qwen/Qwen2.5-0.5B-Instruct/tree/main", timeout=15)
    assert r.status_code == 200 and len(r.json()) > 0

    # 实测局域网快传服务启动与 HTTP 访问 + 二维码图片生成
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AppConfig()
    lan = LanSendPanel(cfg)
    lan.port = 18898
    lan.start_server()
    try:
        resp = requests.get("http://127.0.0.1:18898/", timeout=5)
        assert resp.status_code == 200 and "CloudSwift" in resp.text
        pix = make_qr_pixmap("http://127.0.0.1:18898/")
        assert not pix.isNull()
    finally:
        lan.stop_server()
    print("[PASS] v4.0 全新模块实测通过（yt-dlp + hf-mirror 真实拉取 + 局域网扫码快传 HTTP/QR）")


if __name__ == "__main__":
    test_curl_parser()
    test_v2_features()
    test_v4_prism_modules()
    test_hyperengine_work_stealing_sha256()
    test_linkswift_bundle()
    test_rpc_and_real_download()
    test_gui_boot()
    print("=== ALL SMOKE TESTS PASSED ===")
