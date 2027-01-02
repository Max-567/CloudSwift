# -*- coding: utf-8 -*-
"""生成高清应用图标并通过 PyInstaller 打包为 Windows 可执行文件"""

import shutil
import struct
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QBuffer, QIODevice, QPointF
from PySide6.QtGui import QColor, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPixmap


ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
ICON_PATH = ASSETS / "app_icon.ico"


def generate_ico():
    """使用 Qt 绘制精美蓝紫渐变闪电云盘图标并写入多尺寸 .ico"""
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    sizes = [16, 32, 48, 64, 128, 256]
    png_blobs = []

    for sz in sizes:
        pix = QPixmap(sz, sz)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 圆角渐变背景
        grad = QLinearGradient(0, 0, sz, sz)
        grad.setColorAt(0.0, QColor("#2563EB"))
        grad.setColorAt(0.55, QColor("#4F46E5"))
        grad.setColorAt(1.0, QColor("#06B6D4"))
        p.setBrush(grad)
        p.setPen(Qt.PenStyle.NoPen)
        r = sz * 0.22
        p.drawRoundedRect(0, 0, sz, sz, r, r)

        # 绘制白色极速闪电图形
        path = QPainterPath()
        pts = [
            (0.56, 0.16),
            (0.28, 0.54),
            (0.49, 0.54),
            (0.42, 0.84),
            (0.74, 0.44),
            (0.53, 0.44),
        ]
        path.moveTo(QPointF(pts[0][0] * sz, pts[0][1] * sz))
        for x, y in pts[1:]:
            path.lineTo(QPointF(x * sz, y * sz))
        path.closeSubpath()

        p.setBrush(QColor("#FFFFFF"))
        p.drawPath(path)
        p.end()

        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pix.save(buf, "PNG")
        png_blobs.append((sz, bytes(buf.data())))

    # 拼装标准 ICO 文件头（支持 PNG 嵌入）
    header = struct.pack("<HHH", 0, 1, len(png_blobs))
    entries = bytearray()
    offset = 6 + 16 * len(png_blobs)
    body = bytearray()
    for sz, blob in png_blobs:
        w = 0 if sz == 256 else sz
        h = 0 if sz == 256 else sz
        entries += struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(blob), offset)
        body += blob
        offset += len(blob)

    ICON_PATH.write_bytes(header + bytes(entries) + bytes(body))
    print(f"[OK] 已生成高清图标: {ICON_PATH} ({ICON_PATH.stat().st_size} bytes)")


def build_exe():
    generate_ico()
    pyinstaller = ROOT / ".venv" / "Scripts" / "pyinstaller.exe"
    cmd = [
        str(pyinstaller),
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name", "CloudSwift",
        "--icon", str(ICON_PATH),
        "--add-data", f"{ASSETS};assets",
        "--exclude-module", "PySide6.Qt3DCore",
        "--exclude-module", "PySide6.Qt3DRender",
        "--exclude-module", "PySide6.Qt3DInput",
        "--exclude-module", "PySide6.Qt3DLogic",
        "--exclude-module", "PySide6.Qt3DExtras",
        "--exclude-module", "PySide6.Qt3DAnimation",
        "--exclude-module", "PySide6.QtMultimedia",
        "--exclude-module", "PySide6.QtMultimediaWidgets",
        "--exclude-module", "PySide6.QtCharts",
        "--exclude-module", "PySide6.QtDataVisualization",
        "--exclude-module", "PySide6.QtGraphs",
        "--exclude-module", "PySide6.QtPdf",
        "--exclude-module", "PySide6.QtPdfWidgets",
        "--exclude-module", "PySide6.QtQuick3D",
        "--exclude-module", "PySide6.QtSensors",
        "--exclude-module", "PySide6.QtBluetooth",
        "--exclude-module", "PySide6.QtNfc",
        "--exclude-module", "PySide6.QtPositioning",
        "--exclude-module", "PySide6.QtLocation",
        "--exclude-module", "PySide6.QtSerialPort",
        "--exclude-module", "PySide6.QtSql",
        "--exclude-module", "PySide6.QtTest",
        str(ROOT / "main.py"),
    ]
    print("[BUILD] 正在执行 PyInstaller 打包...")
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    exe_path = ROOT / "dist" / "CloudSwift" / "CloudSwift.exe"
    assert exe_path.exists(), f"未找到生成的 exe: {exe_path}"
    print(f"[SUCCESS] 打包完成: {exe_path}")

    # 生成绿色免安装 ZIP 分发包（用于上传 GitHub Release）
    zip_base = ROOT / "dist" / "CloudSwift-v4.0.0-win-x64"
    zip_file = Path(str(zip_base) + ".zip")
    if zip_file.exists():
        zip_file.unlink()
    shutil.make_archive(str(zip_base), "zip", root_dir=str(ROOT / "dist"), base_dir="CloudSwift")
    print(f"[SUCCESS] 已生成发布压缩包: {zip_file} ({zip_file.stat().st_size / 1024 / 1024:.1f} MB)")


if __name__ == "__main__":
    build_exe()
