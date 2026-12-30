# -*- coding: utf-8 -*-
"""CloudSwift 应用入口"""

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

DARK_QSS = """
QMainWindow, QDialog, QWidget {
    background-color: #0B1120;
    color: #E2E8F0;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

#Sidebar {
    background-color: #0F172A;
    border-right: 1px solid #1E293B;
}

#TopToolbar {
    background-color: #0F172A;
    border-bottom: 1px solid #1E293B;
}

#NavButton {
    background-color: transparent;
    color: #CBD5E1;
    border: none;
    border-radius: 8px;
    text-align: left;
    padding-left: 10px;
    font-size: 13px;
    font-weight: 500;
}
#NavButton:hover {
    background-color: #1E293B;
    color: #FFFFFF;
}
#NavButton:checked {
    background-color: #1D4ED8;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton {
    background-color: #1E293B;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 7px;
    padding: 5px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #334155;
    border-color: #475569;
}
QPushButton:pressed {
    background-color: #0F172A;
}

#IconToolButton {
    padding: 0px;
    font-size: 16px;
    font-weight: 700;
}

#PrimaryButton {
    background-color: #2563EB;
    color: #FFFFFF;
    border: 1px solid #3B82F6;
    font-weight: 600;
}
#PrimaryButton:hover {
    background-color: #3B82F6;
}

#DangerButton {
    background-color: #3B1822;
    color: #FDA4AF;
    border: 1px solid #7F1D1D;
}
#DangerButton:hover {
    background-color: #7F1D1D;
    color: #FFFFFF;
}

QLineEdit, QTextEdit, QSpinBox, QComboBox {
    background-color: #0F172A;
    color: #F8FAFC;
    border: 1px solid #334155;
    border-radius: 7px;
    padding: 5px 10px;
    selection-background-color: #2563EB;
}
QLineEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: #3B82F6;
}
QComboBox QAbstractItemView {
    background-color: #0F172A;
    color: #F8FAFC;
    border: 1px solid #334155;
    selection-background-color: #2563EB;
}

#TaskCard {
    background-color: #111827;
    border: 1px solid #1F2937;
    border-radius: 11px;
}

#SourceBadge {
    background-color: #1E293B;
    color: #38BDF8;
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}

#BadgeActive {
    background-color: #064E3B;
    color: #34D399;
    border: 1px solid #059669;
    border-radius: 6px;
    padding: 3px 9px;
    font-size: 12px;
    font-weight: 600;
}

#BadgeIdle {
    background-color: #1E293B;
    color: #94A3B8;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 3px 9px;
    font-size: 12px;
}

QProgressBar {
    background-color: #1E293B;
    border: none;
    border-radius: 3px;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563EB, stop:1 #38BDF8);
    border-radius: 3px;
}

#AppStatusBar {
    background-color: #0F172A;
    border-top: 1px solid #1E293B;
    padding: 2px 10px;
}

QScrollBar:vertical {
    background: transparent;
    width: 8px;
}
QScrollBar::handle:vertical {
    background: #334155;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(DARK_QSS)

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
