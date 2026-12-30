# -*- coding: utf-8 -*-
"""
分享链接 / 口令 / 二维码截图智能解析器：
- 自动从带文案、提取码、访问码的分享口令中提取真实 URL 和密码
- 自动识别所属网盘（覆盖 10 家网盘）
- 支持直接从剪贴板 QImage / 本地图片文件识别二维码中的分享链接
"""

import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

from .config import CLOUD_DRIVES


@dataclass
class ParsedShare:
    url: str
    drive_id: Optional[str]
    drive_name: str
    passcode: str = ""
    raw_text: str = ""


# 匹配各类提取码/密码/访问码格式
PASSCODE_PATTERNS = [
    re.compile(r"(?:提取码|密码|访问码|口令|pwd|code)\s*[:：=]?\s*([a-zA-Z0-9]{4,8})", re.IGNORECASE),
    re.compile(r"[?&]pwd=([a-zA-Z0-9]{4,8})", re.IGNORECASE),
]

URL_PATTERN = re.compile(r"https?://[^\s<>'\"，。；！？、（）【】《》]+", re.IGNORECASE)


def detect_drive_by_url(url: str):
    """根据 URL 域名匹配对应的网盘 ID 和名称"""
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        host = ""
    if not host:
        return None, "未知网盘"

    for d in CLOUD_DRIVES:
        for dom in d.get("domains", []):
            if host == dom or host.endswith("." + dom):
                return d["id"], d["name"]
    return None, "网页链接"


def parse_share_text(raw_text: str) -> Optional[ParsedShare]:
    """解析分享链接或带口令/提取码的整段分享文案"""
    text = (raw_text or "").strip()
    if not text:
        return None

    m_url = URL_PATTERN.search(text)
    if not m_url:
        return None

    url = m_url.group(0).rstrip(").,;!?]}'\"")
    passcode = ""
    for pat in PASSCODE_PATTERNS:
        m_pwd = pat.search(text)
        if m_pwd:
            passcode = m_pwd.group(1)
            break

    # 若百度/夸克/123链接本身不带 pwd 参数且解析到了提取码，自动拼接 ?pwd= 方便免手动输入
    drive_id, drive_name = detect_drive_by_url(url)
    if passcode and "pwd=" not in url.lower() and drive_id in ("baidu", "quark", "pan123", "uc"):
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}pwd={passcode}"

    return ParsedShare(
        url=url,
        drive_id=drive_id,
        drive_name=drive_name,
        passcode=passcode,
        raw_text=text,
    )


def decode_qr_from_bytes(img_bytes: bytes) -> Optional[str]:
    """使用 OpenCV QRCodeDetector 从 PNG/JPG 字节流解码二维码文本"""
    try:
        import cv2
        import numpy as np

        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return None

        detector = cv2.QRCodeDetector()
        data, _pts, _ = detector.detectAndDecode(img)
        if data:
            return data.strip()

        # 若原图较小或对比度偏低，尝试灰度放大再识别一次
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        scaled = cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        data2, _pts2, _ = detector.detectAndDecode(scaled)
        return data2.strip() if data2 else None
    except Exception:
        return None


def decode_qr_from_qimage(qimg: QImage) -> Optional[str]:
    """从剪贴板粘贴的 QImage 直接解码二维码"""
    if qimg is None or qimg.isNull():
        return None
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    qimg.save(buf, "PNG")
    return decode_qr_from_bytes(bytes(buf.data()))


def decode_qr_from_file(file_path: str) -> Optional[str]:
    """从本地图片文件解码二维码"""
    try:
        with open(file_path, "rb") as f:
            return decode_qr_from_bytes(f.read())
    except Exception:
        return None
