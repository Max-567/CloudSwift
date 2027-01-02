# -*- coding: utf-8 -*-
"""🎬 视频与音乐嗅探下载模块（基于 yt-dlp，支持 YouTube / B站 / X / 抖音 / 1,800+ 站点及 HLS m3u8）"""

import os
import threading
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .config import AppConfig
from .downloader import format_size


class MediaSnifferPanel(QWidget):
    """视频与音乐嗅探下载面板"""

    toast_message = Signal(str)
    _info_ready = Signal(dict)
    _info_error = Signal(str)
    _progress_sig = Signal(float, str)
    _download_done = Signal(bool, str)

    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self.config = config
        self._downloading = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 20)
        layout.setSpacing(14)

        title = QLabel("🎬 视频与音乐嗅探下载")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #F8FAFC;")
        sub = QLabel("内置 yt-dlp 引擎 · 支持 YouTube / B站 / X(Twitter) / TikTok / HLS(m3u8) 等 1,800+ 站点")
        sub.setStyleSheet("font-size: 12px; color: #94A3B8;")
        layout.addWidget(title)
        layout.addWidget(sub)

        # 输入卡片
        card = QFrame()
        card.setObjectName("TaskCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(12)

        row_url = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("粘贴任意视频网页链接（如 YouTube / Bilibili / X / m3u8 链接）...")
        self.url_edit.setFixedHeight(36)
        self.btn_parse = QPushButton("🔍 解析视频信息")
        self.btn_parse.setObjectName("AccentButton")
        self.btn_parse.setFixedHeight(36)
        self.btn_parse.clicked.connect(self._parse_video)
        row_url.addWidget(self.url_edit, 1)
        row_url.addWidget(self.btn_parse)
        cl.addLayout(row_url)

        # 参数行
        opt_row = QHBoxLayout()
        opt_row.addWidget(QLabel("画质 / 格式:"))
        self.fmt_combo = QComboBox()
        self.fmt_combo.addItem("最佳画质 MP4 (最高 4K/8K)", "best_mp4")
        self.fmt_combo.addItem("高清 1080P MP4", "1080p")
        self.fmt_combo.addItem("流畅 720P MP4", "720p")
        self.fmt_combo.addItem("仅提取音频 (最佳音质 M4A/MP3)", "audio_only")
        self.fmt_combo.setFixedHeight(34)
        opt_row.addWidget(self.fmt_combo)

        self.chk_subs = QCheckBox("同时下载字幕（中/英）")
        opt_row.addWidget(self.chk_subs)
        opt_row.addStretch()

        self.btn_download = QPushButton("⬇ 立即开始下载")
        self.btn_download.setObjectName("PrimaryButton")
        self.btn_download.setFixedHeight(36)
        self.btn_download.clicked.connect(self._start_download)
        opt_row.addWidget(self.btn_download)

        btn_open_dir = QPushButton("打开目录")
        btn_open_dir.setFixedHeight(36)
        btn_open_dir.clicked.connect(self._open_dir)
        opt_row.addWidget(btn_open_dir)
        cl.addLayout(opt_row)
        layout.addWidget(card)

        # 信息展示与进度卡片
        info_card = QFrame()
        info_card.setObjectName("TaskCard")
        il = QVBoxLayout(info_card)
        il.setContentsMargins(18, 16, 18, 16)
        il.setSpacing(10)

        self.info_title = QLabel("等待解析或直接输入链接开始下载...")
        self.info_title.setStyleSheet("font-size: 14px; font-weight: 600; color: #E2E8F0;")
        self.info_title.setWordWrap(True)
        il.addWidget(self.info_title)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(9)
        il.addWidget(self.progress)

        self.status_lbl = QLabel("就绪")
        self.status_lbl.setStyleSheet("color: #38BDF8; font-size: 12px;")
        il.addWidget(self.status_lbl)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setPlaceholderText("解析详情与实时下载日志将显示在这里...")
        il.addWidget(self.log_box, 1)
        layout.addWidget(info_card, 1)

        self._info_ready.connect(self._on_info_ready)
        self._info_error.connect(self._on_info_error)
        self._progress_sig.connect(self._on_progress)
        self._download_done.connect(self._on_download_done)

    def _open_dir(self):
        d = Path(self.config.get("download_dir")) / "Media"
        d.mkdir(parents=True, exist_ok=True)
        os.startfile(str(d))

    def _parse_video(self):
        url = self.url_edit.text().strip()
        if not url.startswith(("http://", "https://")):
            QMessageBox.warning(self, "提示", "请输入有效的视频网页链接。")
            return
        self.btn_parse.setEnabled(False)
        self.status_lbl.setText("正在解析视频元数据...")
        self.log_box.append(f"[解析] {url}")

        def _worker():
            try:
                import yt_dlp
                opts = {"quiet": True, "no_warnings": True, "skip_download": True}
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(url, download=False)
                self._info_ready.emit(
                    {
                        "title": info.get("title", "未知标题"),
                        "uploader": info.get("uploader", "未知作者"),
                        "duration": info.get("duration") or 0,
                        "extractor": info.get("extractor_key", ""),
                        "formats_count": len(info.get("formats") or []),
                    }
                )
            except Exception as e:
                self._info_error.emit(str(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_info_ready(self, info: dict):
        self.btn_parse.setEnabled(True)
        dur = int(info.get("duration", 0))
        m, s = divmod(dur, 60)
        self.info_title.setText(f"🎬 {info['title']}  （{info['uploader']} · {m:02d}:{s:02d}）")
        self.status_lbl.setText(f"解析成功 · 站点：{info['extractor']} · 可选流：{info['formats_count']} 个")
        self.log_box.append(f"[完成] 标题: {info['title']} | 作者: {info['uploader']} | 时长: {m:02d}:{s:02d}")

    def _on_info_error(self, err: str):
        self.btn_parse.setEnabled(True)
        self.status_lbl.setText("解析失败")
        self.log_box.append(f"[错误] {err}")

    def _start_download(self):
        if self._downloading:
            return
        url = self.url_edit.text().strip()
        if not url.startswith(("http://", "https://")):
            QMessageBox.warning(self, "提示", "请输入有效的视频网页链接。")
            return

        out_dir = Path(self.config.get("download_dir")) / "Media"
        out_dir.mkdir(parents=True, exist_ok=True)
        mode = self.fmt_combo.currentData()
        want_subs = self.chk_subs.isChecked()

        self._downloading = True
        self.btn_download.setEnabled(False)
        self.progress.setValue(0)
        self.status_lbl.setText("正在连接并拉取媒体流...")
        self.log_box.append(f"[开始下载] 模式={mode} 目录={out_dir}")

        def _hook(d):
            st = d.get("status")
            if st == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                done = d.get("downloaded_bytes") or 0
                spd = d.get("speed") or 0
                pct = (done / total * 100.0) if total > 0 else 0.0
                msg = f"下载中 {pct:.1f}%  ({format_size(done)} / {format_size(total)})  ·  {format_size(spd)}/s"
                self._progress_sig.emit(pct, msg)
            elif st == "finished":
                self._progress_sig.emit(100.0, f"流接收完成，正在封装输出：{os.path.basename(d.get('filename', ''))}")

        def _worker():
            try:
                import yt_dlp

                if mode == "best_mp4":
                    fmt = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
                elif mode == "1080p":
                    fmt = "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080]/best"
                elif mode == "720p":
                    fmt = "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720]/best"
                else:
                    fmt = "bestaudio[ext=m4a]/bestaudio/best"

                opts = {
                    "format": fmt,
                    "outtmpl": str(out_dir / "%(title)s.%(ext)s"),
                    "progress_hooks": [_hook],
                    "quiet": True,
                    "no_warnings": True,
                    "concurrent_fragment_downloads": 8,
                    "writesubtitles": want_subs,
                    "subtitleslangs": ["zh-Hans", "zh-CN", "en"],
                }
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(url, download=True)
                    title = info.get("title", "媒体文件")
                self._download_done.emit(True, f"下载完成：{title}（保存于 {out_dir}）")
            except Exception as e:
                self._download_done.emit(False, str(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_progress(self, pct: float, msg: str):
        self.progress.setValue(int(min(100.0, pct) * 10))
        self.status_lbl.setText(msg)

    def _on_download_done(self, ok: bool, msg: str):
        self._downloading = False
        self.btn_download.setEnabled(True)
        if ok:
            self.progress.setValue(1000)
            self.status_lbl.setText("✓ " + msg)
            self.log_box.append("[成功] " + msg)
            self.toast_message.emit(msg)
        else:
            self.status_lbl.setText("下载失败")
            self.log_box.append("[失败] " + msg)
