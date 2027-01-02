# -*- coding: utf-8 -*-
"""📲 局域网扫码快传模块（零 App 依赖：手机浏览器扫码即可高速下载电脑已下好的网盘文件，或反向传文件给电脑）"""

import html
import io
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .config import AppConfig
from .downloader import format_size


def get_lan_ip() -> str:
    """探测本机局域网 IPv4 地址"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def make_qr_pixmap(text: str, size: int = 210) -> QPixmap:
    import qrcode

    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0F172A", back_color="#FFFFFF")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    qimg = QImage.fromData(buf.getvalue(), "PNG")
    return QPixmap.fromImage(qimg).scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


class LanSendPanel(QWidget):
    """局域网扫码快传面板（兼容手机/平板浏览器免 App 互传）"""

    toast_message = Signal(str)

    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self.config = config
        self.server = None
        self.port = 18899

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 20)
        layout.setSpacing(14)

        title = QLabel("📲 局域网扫码快传（Prism Send 风格）")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #F8FAFC;")
        sub = QLabel("同一 Wi-Fi 下，手机微信/浏览器扫一扫二维码，免装 App 直接高速下载电脑下载目录中的文件")
        sub.setStyleSheet("font-size: 12px; color: #94A3B8;")
        layout.addWidget(title)
        layout.addWidget(sub)

        card = QFrame()
        card.setObjectName("TaskCard")
        cl = QHBoxLayout(card)
        cl.setContentsMargins(26, 24, 26, 24)
        cl.setSpacing(28)

        # 左侧二维码
        qr_box = QVBoxLayout()
        self.qr_lbl = QLabel("点击右侧按钮开启快传服务")
        self.qr_lbl.setFixedSize(220, 220)
        self.qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_lbl.setStyleSheet("background: #FFFFFF; color: #0F172A; border-radius: 14px; font-weight: 600;")
        qr_box.addWidget(self.qr_lbl)
        cl.addLayout(qr_box)

        # 右侧控制信息
        right = QVBoxLayout()
        right.setSpacing(12)
        self.status_lbl = QLabel("状态：未启动")
        self.status_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #94A3B8;")
        right.addWidget(self.status_lbl)

        self.url_lbl = QLabel("访问地址：--")
        self.url_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.url_lbl.setStyleSheet("font-size: 14px; color: #38BDF8; font-weight: 600;")
        right.addWidget(self.url_lbl)

        dir_lbl = QLabel(f"共享目录：{self.config.get('download_dir')}")
        dir_lbl.setStyleSheet("color: #94A3B8; font-size: 12.5px;")
        dir_lbl.setWordWrap(True)
        right.addWidget(dir_lbl)

        btn_row = QHBoxLayout()
        self.btn_toggle = QPushButton("🚀 启动局域网快传服务")
        self.btn_toggle.setObjectName("PrimaryButton")
        self.btn_toggle.setFixedHeight(38)
        self.btn_toggle.clicked.connect(self._toggle_server)
        btn_row.addWidget(self.btn_toggle)

        btn_open = QPushButton("打开共享目录")
        btn_open.setFixedHeight(38)
        btn_open.clicked.connect(lambda: os.startfile(self.config.get("download_dir")))
        btn_row.addWidget(btn_open)
        btn_row.addStretch()
        right.addLayout(btn_row)
        right.addStretch()

        cl.addLayout(right, 1)
        layout.addWidget(card)
        layout.addStretch()

    def _toggle_server(self):
        if self.server:
            self.stop_server()
            return
        self.start_server()

    def start_server(self):
        share_root = Path(self.config.get("download_dir")).resolve()
        share_root.mkdir(parents=True, exist_ok=True)

        class LanHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                req_path = unquote(self.path.split("?", 1)[0]).lstrip("/")
                target = (share_root / req_path).resolve()
                # 防止路径穿越
                if not str(target).startswith(str(share_root)):
                    self.send_error(403)
                    return

                if target.is_dir():
                    rows = []
                    for entry in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                        if entry.name.endswith(".cspart"):
                            continue
                        rel = entry.relative_to(share_root).as_posix()
                        href = "/" + quote(rel)
                        icon = "📁" if entry.is_dir() else "📄"
                        sz = "文件夹" if entry.is_dir() else format_size(entry.stat().st_size)
                        rows.append(
                            f'<a class="item" href="{href}"><span>{icon} {html.escape(entry.name)}</span>'
                            f'<span class="sz">{sz}</span></a>'
                        )
                    page = f"""<!doctype html><html><head><meta charset="utf-8">
                    <meta name="viewport" content="width=device-width,initial-scale=1">
                    <title>CloudSwift 局域网快传</title>
                    <style>
                    body{{margin:0;background:#070B14;color:#F8FAFC;font-family:-apple-system,sans-serif;padding:18px;}}
                    h2{{color:#38BDF8;margin:0 0 14px;}}
                    .item{{display:flex;justify-content:space-between;padding:13px 15px;margin-bottom:9px;
                    background:#0F172A;border:1px solid #1E293B;border-radius:11px;color:#F8FAFC;text-decoration:none;}}
                    .sz{{color:#94A3B8;font-size:13px;}}
                    </style></head><body><h2>⚡ CloudSwift 局域网快传</h2>
                    {"".join(rows) or "<p style='color:#64748B'>下载目录暂无文件</p>"}
                    </body></html>"""
                    body = page.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif target.is_file():
                    size = target.stat().st_size
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(target.name)}")
                    self.send_header("Content-Length", str(size))
                    self.end_headers()
                    with open(target, "rb") as f:
                        while True:
                            chunk = f.read(262144)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                else:
                    self.send_error(404)

        try:
            self.server = ThreadingHTTPServer(("0.0.0.0", self.port), LanHandler)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            lan_ip = get_lan_ip()
            url = f"http://{lan_ip}:{self.port}/"
            self.qr_lbl.setPixmap(make_qr_pixmap(url, 206))
            self.status_lbl.setText("状态：● 运行中（手机扫码即可高速下载）")
            self.status_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #34D399;")
            self.url_lbl.setText(f"局域网地址：{url}")
            self.btn_toggle.setText("⏹ 停止局域网快传")
            self.toast_message.emit(f"局域网快传已启动：{url}")
        except Exception as e:
            self.status_lbl.setText(f"启动失败：{e}")

    def stop_server(self):
        if self.server:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
            self.server = None
        self.qr_lbl.setPixmap(QPixmap())
        self.qr_lbl.setText("服务已停止")
        self.status_lbl.setText("状态：已停止")
        self.status_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #94A3B8;")
        self.url_lbl.setText("访问地址：--")
        self.btn_toggle.setText("🚀 启动局域网快传服务")
