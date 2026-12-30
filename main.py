# -*- coding: utf-8 -*-
"""CloudSwift v3.0 应用入口（含深空霓虹暗黑主题与 Win11 原生暗色标题栏）"""

import ctypes
import os
import sys

# 优化 Chromium WebEngine 在 Windows 上的兼容性与渲染性能
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu-sandbox --no-sandbox")

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from src.config import APP_NAME
from src.main_window import MainWindow

MODERN_DARK_QSS = """
QMainWindow, QDialog, QWidget {
    background-color: #070B14;
    color: #E2E8F0;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

/* ==================== 左侧导航栏 ==================== */
#Sidebar {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0B1120, stop:1 #080D19);
    border-right: 1px solid rgba(148, 163, 184, 0.12);
}

#BrandCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(37, 99, 235, 0.18), stop:1 rgba(6, 182, 212, 0.10));
    border: 1px solid rgba(99, 102, 241, 0.28);
    border-radius: 12px;
}

#VersionPill {
    background-color: rgba(56, 189, 248, 0.16);
    color: #38BDF8;
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 8px;
    padding: 1px 7px;
    font-size: 10px;
    font-weight: 700;
}

#NavButton {
    background-color: transparent;
    color: #94A3B8;
    border: 1px solid transparent;
    border-left: 3px solid transparent;
    border-radius: 9px;
    text-align: left;
    padding-left: 9px;
    font-size: 13px;
    font-weight: 500;
}
#NavButton:hover {
    background-color: rgba(30, 41, 59, 0.72);
    color: #F8FAFC;
    border: 1px solid rgba(148, 163, 184, 0.12);
    border-left: 3px solid rgba(56, 189, 248, 0.45);
}
#NavButton:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(37, 99, 235, 0.34), stop:1 rgba(79, 70, 229, 0.14));
    color: #FFFFFF;
    font-weight: 600;
    border: 1px solid rgba(99, 102, 241, 0.38);
    border-left: 3px solid #38BDF8;
}

/* ==================== 顶部工具栏 ==================== */
#TopToolbar {
    background-color: #0B1120;
    border-bottom: 1px solid rgba(148, 163, 184, 0.12);
}

#UrlPill {
    background-color: #0F172A;
    color: #F1F5F9;
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 17px;
    padding: 5px 15px;
    font-size: 12.5px;
    selection-background-color: #3B82F6;
}
#UrlPill:focus {
    background-color: #111C33;
    border: 1px solid #38BDF8;
}

/* ==================== 通用按钮体系 ==================== */
QPushButton {
    background-color: #131C31;
    color: #E2E8F0;
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 8px;
    padding: 5px 13px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #1E293B;
    border-color: rgba(148, 163, 184, 0.35);
    color: #FFFFFF;
}
QPushButton:pressed {
    background-color: #0F172A;
}

#IconToolButton {
    background-color: rgba(30, 41, 59, 0.65);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 17px;
    padding: 0px;
    font-size: 16px;
    font-weight: 700;
    color: #CBD5E1;
}
#IconToolButton:hover {
    background-color: rgba(59, 130, 246, 0.25);
    border-color: rgba(56, 189, 248, 0.5);
    color: #FFFFFF;
}

#PrimaryButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563EB, stop:1 #4F46E5);
    color: #FFFFFF;
    border: 1px solid rgba(96, 165, 250, 0.5);
    border-radius: 8px;
    font-weight: 600;
}
#PrimaryButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3B82F6, stop:1 #6366F1);
    border-color: #93C5FD;
}

#AccentButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(14, 165, 233, 0.22), stop:1 rgba(99, 102, 241, 0.22));
    color: #7DD3FC;
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 8px;
    font-weight: 600;
}
#AccentButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(14, 165, 233, 0.36), stop:1 rgba(99, 102, 241, 0.36));
    color: #FFFFFF;
    border-color: #38BDF8;
}

#DangerButton {
    background-color: rgba(127, 29, 29, 0.32);
    color: #FCA5A5;
    border: 1px solid rgba(248, 113, 113, 0.3);
}
#DangerButton:hover {
    background-color: #991B1B;
    color: #FFFFFF;
    border-color: #F87171;
}

/* ==================== 输入框与下拉框 ==================== */
QLineEdit, QTextEdit, QSpinBox, QComboBox {
    background-color: #0D1526;
    color: #F8FAFC;
    border: 1px solid rgba(148, 163, 184, 0.20);
    border-radius: 8px;
    padding: 5px 10px;
    selection-background-color: #2563EB;
}
QLineEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: #38BDF8;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #0F172A;
    color: #F8FAFC;
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-radius: 8px;
    selection-background-color: #2563EB;
    padding: 4px;
}

QCheckBox {
    spacing: 8px;
    color: #CBD5E1;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1px solid rgba(148, 163, 184, 0.35);
    background-color: #0D1526;
}
QCheckBox::indicator:checked {
    background-color: #2563EB;
    border-color: #60A5FA;
}

/* ==================== 卡片与仪表盘 ==================== */
#TaskCard {
    background-color: #0E1628;
    border: 1px solid rgba(148, 163, 184, 0.13);
    border-radius: 13px;
}
#TaskCard:hover {
    border: 1px solid rgba(99, 102, 241, 0.42);
    background-color: #111B30;
}

#KpiCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0F172A, stop:1 #111C33);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 12px;
}

#EmptyCard {
    background-color: rgba(15, 23, 42, 0.55);
    border: 1px dashed rgba(148, 163, 184, 0.22);
    border-radius: 16px;
}

#SourceBadge {
    background-color: rgba(56, 189, 248, 0.14);
    color: #38BDF8;
    border: 1px solid rgba(56, 189, 248, 0.26);
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}

#BadgeActive {
    background-color: rgba(16, 185, 129, 0.15);
    color: #34D399;
    border: 1px solid rgba(52, 211, 153, 0.38);
    border-radius: 12px;
    padding: 3px 11px;
    font-size: 11.5px;
    font-weight: 600;
}

#BadgeIdle {
    background-color: rgba(30, 41, 59, 0.65);
    color: #94A3B8;
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 12px;
    padding: 3px 11px;
    font-size: 11.5px;
}

/* ==================== 进度条 ==================== */
QProgressBar {
    background-color: rgba(30, 41, 59, 0.85);
    border: none;
    border-radius: 4px;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563EB, stop:0.55 #6366F1, stop:1 #06B6D4);
    border-radius: 4px;
}

/* ==================== 状态栏与菜单 ==================== */
#AppStatusBar {
    background-color: #090E1A;
    border-top: 1px solid rgba(148, 163, 184, 0.12);
    padding: 3px 12px;
}

QMenu {
    background-color: #0F172A;
    color: #F1F5F9;
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 10px;
    padding: 5px;
}
QMenu::item {
    padding: 6px 18px;
    border-radius: 6px;
}
QMenu::item:selected {
    background-color: #2563EB;
    color: #FFFFFF;
}

/* ==================== 精致滚动条 ==================== */
QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 2px 0;
}
QScrollBar::handle:vertical {
    background: rgba(100, 116, 139, 0.45);
    border-radius: 3px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: rgba(148, 163, 184, 0.75);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""


def enable_windows_dark_titlebar(window):
    """开启 Windows 10/11 原生沉浸式暗色标题栏，彻底消除顶部白边"""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(window.winId())
        val = ctypes.c_int(1)
        dwmapi = ctypes.windll.dwmapi
        # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE (Win10 20H1+ & Win11), 19 为旧版兼容
        if dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val)) != 0:
            dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))
        # Win11 可进一步将标题栏背景色精确同步为 #0B1120 (BGR = 0x0020110B)
        caption_color = ctypes.c_int(0x0020110B)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color))
    except Exception:
        pass


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(MODERN_DARK_QSS)

    # 单实例守护：避免重复双击导致 WebProfile 锁冲突或 RPC 端口占用
    instance_key = "CloudSwift_SingleInstance_v1"
    probe = QLocalSocket()
    probe.connectToServer(instance_key)
    if probe.waitForConnected(250):
        probe.write(b"WAKE")
        probe.flush()
        probe.waitForBytesWritten(200)
        probe.disconnectFromServer()
        sys.exit(0)

    QLocalServer.removeServer(instance_key)
    local_server = QLocalServer(app)
    local_server.listen(instance_key)

    win = MainWindow()
    enable_windows_dark_titlebar(win)

    def _on_wake():
        conn = local_server.nextPendingConnection()
        if conn:
            conn.close()
            conn.deleteLater()
        win.showNormal()
        win.raise_()
        win.activateWindow()

    local_server.newConnection.connect(_on_wake)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
