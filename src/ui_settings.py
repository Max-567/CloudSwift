# -*- coding: utf-8 -*-
"""应用设置面板"""

import threading
import requests
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .config import APP_VERSION, CLOUD_DRIVES, PERFORMANCE_MODES, AppConfig, get_data_dir, get_resource_dir


class SettingsPanel(QWidget):
    """设置页面"""

    settings_saved = Signal()
    script_updated = Signal(bool, str)
    clear_cache_requested = Signal()
    clear_drive_cookies_requested = Signal(str)  # drive_id

    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self.config = config

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(18)

        title = QLabel("偏好设置")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #F8FAFC;")
        layout.addWidget(title)

        card = QFrame()
        card.setObjectName("TaskCard")
        form = QFormLayout(card)
        form.setContentsMargins(22, 20, 22, 20)
        form.setSpacing(14)

        # 默认下载目录
        dir_row = QHBoxLayout()
        self.dir_edit = QLineEdit(self.config.get("download_dir"))
        btn_dir = QPushButton("选择目录")
        btn_dir.clicked.connect(self._browse_dir)
        dir_row.addWidget(self.dir_edit)
        dir_row.addWidget(btn_dir)
        form.addRow("默认下载目录:", dir_row)

        # 性能模式
        self.mode_combo = QComboBox()
        cur_mode = self.config.get("performance_mode", "turbo")
        for m_key, m_info in PERFORMANCE_MODES.items():
            self.mode_combo.addItem(m_info["label"], m_key)
        idx = self.mode_combo.findData(cur_mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        form.addRow("HyperEngine 性能档位:", self.mode_combo)

        # 单任务通道数
        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, 512)
        self.threads_spin.setValue(int(self.config.get("threads_per_task", 128)))
        self.threads_spin.setFixedWidth(100)
        form.addRow("单任务最大并发通道 (1-512):", self.threads_spin)

        self.chk_smart_conc = QCheckBox("按网盘特征智能分配最佳通道数（夸克/UC高并发，百度/迅雷防风控）")
        self.chk_smart_conc.setChecked(bool(self.config.get("smart_drive_concurrency", True)))
        form.addRow("智能并发调度:", self.chk_smart_conc)

        # 同时下载任务数
        self.conc_spin = QSpinBox()
        self.conc_spin.setRange(1, 10)
        self.conc_spin.setValue(int(self.config.get("max_concurrent_tasks", 3)))
        self.conc_spin.setFixedWidth(100)
        form.addRow("最大同时下载任务数:", self.conc_spin)

        # Aria2 RPC 端口
        self.rpc_port_spin = QSpinBox()
        self.rpc_port_spin.setRange(1024, 65535)
        self.rpc_port_spin.setValue(int(self.config.get("rpc_port", 6800)))
        self.rpc_port_spin.setFixedWidth(100)
        form.addRow("内置 Aria2 RPC 端口:", self.rpc_port_spin)

        # 开关项
        self.chk_linkswift = QCheckBox("自动为八大网盘注入 LinkSwift 直链助手")
        self.chk_linkswift.setChecked(bool(self.config.get("enable_linkswift", True)))
        form.addRow("直链增强:", self.chk_linkswift)

        self.chk_intercept = QCheckBox("自动拦截网页下载并转入内置多线程高速引擎")
        self.chk_intercept.setChecked(bool(self.config.get("intercept_browser_downloads", True)))
        form.addRow("下载接管:", self.chk_intercept)

        self.chk_tray = QCheckBox("点击关闭按钮时最小化到系统托盘继续后台下载")
        self.chk_tray.setChecked(bool(self.config.get("minimize_to_tray", True)))
        form.addRow("后台运行:", self.chk_tray)

        self.chk_auto_retry = QCheckBox("连接失败时自动延迟 3 分钟重试（最多 2 轮）")
        self.chk_auto_retry.setChecked(bool(self.config.get("auto_retry_on_error", True)))
        form.addRow("自动重试:", self.chk_auto_retry)

        # VLC 播放器路径（边下边播）
        vlc_row = QHBoxLayout()
        self.vlc_edit = QLineEdit(self.config.get("vlc_path", ""))
        self.vlc_edit.setPlaceholderText("留空则自动探测本机 VLC / PotPlayer")
        btn_vlc = QPushButton("选择")
        btn_vlc.clicked.connect(self._browse_vlc)
        vlc_row.addWidget(self.vlc_edit)
        vlc_row.addWidget(btn_vlc)
        form.addRow("边下边播播放器:", vlc_row)

        # 按单个网盘独立退出登录（不误删别家账号）
        logout_row = QHBoxLayout()
        self.drive_combo = QComboBox()
        for d in CLOUD_DRIVES:
            self.drive_combo.addItem(d["name"], d["id"])
        btn_logout_one = QPushButton("仅清除该网盘登录态")
        btn_logout_one.clicked.connect(self._clear_single_drive)
        logout_row.addWidget(self.drive_combo)
        logout_row.addWidget(btn_logout_one)
        form.addRow("单网盘账号隔离清理:", logout_row)

        layout.addWidget(card)

        # 底部操作按钮
        btn_row = QHBoxLayout()
        btn_save = QPushButton("保存设置")
        btn_save.setObjectName("PrimaryButton")
        btn_save.setFixedHeight(36)
        btn_save.clicked.connect(self._save)
        btn_row.addWidget(btn_save)

        btn_update_js = QPushButton("在线检查更新 LinkSwift 脚本")
        btn_update_js.setFixedHeight(36)
        btn_update_js.clicked.connect(self._update_linkswift)
        btn_row.addWidget(btn_update_js)

        btn_clear = QPushButton("清除网盘缓存 / 退出所有登录")
        btn_clear.setObjectName("DangerButton")
        btn_clear.setFixedHeight(36)
        btn_clear.clicked.connect(self._clear_cache)
        btn_row.addWidget(btn_clear)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        info_lbl = QLabel(
            f"CloudSwift v{APP_VERSION} · 纯免费开源本地客户端 · 无广告、无后台遥测\n"
            f"数据目录：{get_data_dir()}\n"
            f"内置 Aria2 兼容接口：http://127.0.0.1:{self.config.get('rpc_port', 6800)}/jsonrpc"
        )
        info_lbl.setStyleSheet("color: #64748B; font-size: 12px; line-height: 1.6;")
        layout.addWidget(info_lbl)
        layout.addStretch()

        self.script_updated.connect(self._on_script_updated)

    def _browse_dir(self):
        chosen = QFileDialog.getExistingDirectory(self, "选择默认下载目录", self.dir_edit.text())
        if chosen:
            self.dir_edit.setText(chosen)

    def _browse_vlc(self):
        chosen, _ = QFileDialog.getOpenFileName(self, "选择 VLC / 播放器可执行文件", "", "可执行文件 (*.exe)")
        if chosen:
            self.vlc_edit.setText(chosen)

    def _clear_single_drive(self):
        did = self.drive_combo.currentData()
        dname = self.drive_combo.currentText()
        ret = QMessageBox.question(
            self,
            "确认单独退出",
            f"仅清除【{dname}】的登录 Cookie，不会影响其他 9 家网盘的登录状态。确定继续吗？",
        )
        if ret == QMessageBox.StandardButton.Yes:
            self.clear_drive_cookies_requested.emit(did)

    def _save(self):
        dl_dir = self.dir_edit.text().strip()
        if dl_dir:
            Path(dl_dir).mkdir(parents=True, exist_ok=True)
            self.config.set("download_dir", dl_dir)
        self.config.set("performance_mode", self.mode_combo.currentData())
        self.config.set("threads_per_task", self.threads_spin.value())
        self.config.set("smart_drive_concurrency", self.chk_smart_conc.isChecked())
        self.config.set("max_concurrent_tasks", self.conc_spin.value())
        self.config.set("rpc_port", self.rpc_port_spin.value())
        self.config.set("enable_linkswift", self.chk_linkswift.isChecked())
        self.config.set("intercept_browser_downloads", self.chk_intercept.isChecked())
        self.config.set("minimize_to_tray", self.chk_tray.isChecked())
        self.config.set("auto_retry_on_error", self.chk_auto_retry.isChecked())
        self.config.set("vlc_path", self.vlc_edit.text().strip())
        self.settings_saved.emit()
        QMessageBox.information(self, "已保存", "设置已生效（修改 RPC 端口需重启软件）。")

    def _update_linkswift(self):
        def _worker():
            urls = [
                "https://raw.githubusercontent.com/hmjz100/LinkSwift/main/%EF%BC%88%E6%94%B9%EF%BC%89%E7%BD%91%E7%9B%98%E7%9B%B4%E9%93%BE%E4%B8%8B%E8%BD%BD%E5%8A%A9%E6%89%8B.user.js",
                "https://gitee.com/hmjz100/LinkSwift/raw/main/%EF%BC%88%E6%94%B9%EF%BC%89%E7%BD%91%E7%9B%98%E7%9B%B4%E9%93%BE%E4%B8%8B%E8%BD%BD%E5%8A%A9%E6%89%8B.user.js",
            ]
            for u in urls:
                try:
                    resp = requests.get(u, timeout=20)
                    if resp.status_code == 200 and len(resp.text) > 50000:
                        target = get_data_dir() / "linkswift_override.user.js"
                        target.write_text(resp.text, encoding="utf-8")
                        self.script_updated.emit(True, "已成功下载最新版 LinkSwift 脚本，刷新网盘页面即生效！")
                        return
                except Exception:
                    continue
            self.script_updated.emit(False, "在线更新失败，当前继续使用内置离线版本。")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_script_updated(self, ok: bool, msg: str):
        if ok:
            QMessageBox.information(self, "更新成功", msg)
        else:
            QMessageBox.warning(self, "更新提示", msg)

    def _clear_cache(self):
        ret = QMessageBox.question(
            self,
            "确认清除",
            "这将清除所有网盘的 Cookie 与缓存，下次需要重新登录各网盘。确定继续吗？",
        )
        if ret == QMessageBox.StandardButton.Yes:
            self.clear_cache_requested.emit()
