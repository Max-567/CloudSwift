# -*- coding: utf-8 -*-
"""应用配置、路径管理与八大网盘定义"""

import json
import os
import sys
from pathlib import Path

APP_NAME = "CloudSwift"
APP_TITLE = "CloudSwift v4.0 Ultimate — 全能网盘·视频·AI模型高速下载器"
APP_VERSION = "4.0.0"

# 十家主流网盘配置（国内 9 大主流网盘 + PikPak）
CLOUD_DRIVES = [
    {
        "id": "baidu",
        "name": "百度网盘",
        "short": "度",
        "color": "#06A7FF",
        "url": "https://pan.baidu.com/disk/main",
        "domains": ["baidu.com", "baidupcs.com"],
        "desc": "百度网盘网页版 · 自动加载直链助手",
    },
    {
        "id": "quark",
        "name": "夸克网盘",
        "short": "夸",
        "color": "#4F46E5",
        "url": "https://pan.quark.cn/",
        "domains": ["quark.cn"],
        "desc": "夸克网盘网页版 · 自动加载直链助手",
    },
    {
        "id": "alipan",
        "name": "阿里云盘",
        "short": "阿",
        "color": "#6366F1",
        "url": "https://www.alipan.com/drive",
        "domains": ["alipan.com", "aliyundrive.com", "alicloudccp.com"],
        "desc": "阿里云盘网页版 · 自动加载直链助手",
    },
    {
        "id": "uc",
        "name": "UC网盘",
        "short": "UC",
        "color": "#F97316",
        "url": "https://drive.uc.cn/",
        "domains": ["uc.cn"],
        "desc": "UC网盘网页版 · 自动加载直链助手",
    },
    {
        "id": "pan123",
        "name": "123云盘",
        "short": "123",
        "color": "#2563EB",
        "url": "https://www.123pan.com/",
        "domains": ["123pan.com", "123pan.cn", "123684.com", "123865.com", "123952.com", "123912.com"],
        "desc": "123云盘网页版 · 自动加载直链助手",
    },
    {
        "id": "xunlei",
        "name": "迅雷云盘",
        "short": "迅",
        "color": "#0EA5E9",
        "url": "https://pan.xunlei.com/",
        "domains": ["xunlei.com"],
        "desc": "迅雷云盘网页版 · 自动加载直链助手",
    },
    {
        "id": "tianyi",
        "name": "天翼云盘",
        "short": "翼",
        "color": "#10B981",
        "url": "https://cloud.189.cn/web/main/",
        "domains": ["189.cn"],
        "desc": "天翼云盘网页版 · 自动加载直链助手",
    },
    {
        "id": "cmcc",
        "name": "移动云盘",
        "short": "移",
        "color": "#14B8A6",
        "url": "https://yun.139.com/w/",
        "domains": ["139.com", "cmecloud.cn"],
        "desc": "中国移动云盘 · 自动加载直链助手",
    },
    {
        "id": "pan115",
        "name": "115网盘",
        "short": "115",
        "color": "#22C55E",
        "url": "https://115.com/",
        "domains": ["115.com", "115cdn.com", "anxia.com"],
        "desc": "115 网盘网页版 · 独立登录态",
    },
    {
        "id": "pikpak",
        "name": "PikPak",
        "short": "PK",
        "color": "#8B5CF6",
        "url": "https://mypikpak.com/drive/all",
        "domains": ["mypikpak.com", "pikpak.com"],
        "desc": "PikPak 云盘网页版 · 独立登录态",
    },
]

# LinkSwift 支持注入的域名关键字
LINKSWIFT_HOST_PATTERNS = [
    "pan.baidu.com",
    "yun.baidu.com",
    "openapi.baidu.com",
    "aliyundrive.com",
    "alipan.com",
    "yun.139.com",
    "caiyun.139.com",
    "cloud.189.cn",
    "pan.xunlei.com",
    "pan.quark.cn",
    "drive.uc.cn",
    "123pan.com",
    "123pan.cn",
    "123684.com",
    "123865.com",
    "123952.com",
    "123912.com",
]


def get_resource_dir() -> Path:
    """获取打包或源码运行时的静态资源根目录"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "assets"
    return Path(__file__).resolve().parent.parent / "assets"


def get_data_dir() -> Path:
    """获取持久化用户数据目录（登录态、配置、下载历史）"""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    data_dir = Path(base) / APP_NAME
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_default_download_dir() -> Path:
    """获取默认下载文件夹"""
    dl = Path.home() / "Downloads" / APP_NAME
    dl.mkdir(parents=True, exist_ok=True)
    return dl


# 三档性能模式（单文件最大并发通道数）
PERFORMANCE_MODES = {
    "standard": {"label": "稳健模式 (32通道)", "max_conn": 32, "write_buf_kb": 256},
    "turbo": {"label": "极速模式 (128通道)", "max_conn": 128, "write_buf_kb": 512},
    "overload": {"label": "狂暴模式 (256通道)", "max_conn": 256, "write_buf_kb": 1024},
}

# 按网盘特征智能分配最佳默认并发通道（兼顾极限速度与防429风控）
DRIVE_SMART_CONCURRENCY = {
    "quark": 128,
    "uc": 128,
    "alipan": 64,
    "cmcc": 64,
    "pan123": 64,
    "tianyi": 32,
    "pan115": 32,
    "pikpak": 32,
    "baidu": 4,
    "xunlei": 8,
}

DEFAULT_CONFIG = {
    "download_dir": str(get_default_download_dir()),
    "performance_mode": "turbo",  # standard | turbo | overload
    "threads_per_task": 128,
    "max_concurrent_tasks": 3,
    "rpc_port": 6800,
    "rpc_secret": "",
    "intercept_browser_downloads": True,
    "enable_linkswift": True,
    "minimize_to_tray": True,
    "auto_retry_on_error": True,
    "smart_drive_concurrency": True,
    "speed_limit_mbps": 0,  # 0 表示不限速
    "clipboard_monitor": False,
    "shutdown_on_complete": False,
    "vlc_path": "",
    "default_user_agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
}


class AppConfig:
    """应用配置持久化管理"""

    def __init__(self):
        self.path = get_data_dir() / "config.json"
        self.data = dict(DEFAULT_CONFIG)
        self.load()

    def load(self):
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.data.update(loaded)
            except Exception:
                pass
        # 确保下载目录存在
        try:
            Path(self.data["download_dir"]).mkdir(parents=True, exist_ok=True)
        except Exception:
            self.data["download_dir"] = str(get_default_download_dir())

    def save(self):
        try:
            self.path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        self.save()


def should_inject_linkswift(host: str) -> bool:
    """判断给定域名是否应注入 LinkSwift 脚本"""
    if not host:
        return False
    host_l = host.lower()
    for pat in LINKSWIFT_HOST_PATTERNS:
        if host_l == pat or host_l.endswith("." + pat):
            return True
    return False
