# -*- coding: utf-8 -*-
"""应用设置面板（现代分组卡片布局）"""

import threading
from pathlib import Path

import requests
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
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .config import APP_VERSION, CLOUD_DRIVES, PERFORMANCE_MODES, AppConfig, get_data_dir


class SettingsPanel(QWidget):
    """分组卡片式设置页面"""

    settings_saved = Signal()
    script_updated = Signal(bool, str)
    clear_cache_requested = Signal()
    clear_drive_cookies_requested = Signal(str)

    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self.config = config

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: transparent;")

        body = QWidget()
        body.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(28, 22, 28, 24)
        layout.setSpacing(16)

        title = QLabel("偏好设置")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #F8FAFC;")
        sub = QLabel("自定义 HyperEngine 下载性能、网盘账号隔离与播放器行为")
        sub.setStyleSheet("font-size: 12px; color: #94A3B8;")
        layout.addWidget(title)
        layout.addWidget(sub)

        # ==================== 卡片 1：下载引擎与性能 ====================
        c1, f1 = self._make_section("🚀 HyperEngine 下载内核与性能")

        dir_row = QHBoxLayout()
        self.dir_edit = QLineEdit(self.config.get("download_dir"))
        btn_dir = QPushButton("浏览目录")
        btn_dir.clicked.connect(self._browse_dir)
        dir_row.addWidget(self.dir_edit)
        dir_row.addWidget(btn_dir)
        f1.addRow("默认下载目录:", dir_row)

        self.mode_combo = QComboBox()
        cur_mode = self.config.get("performance_mode", "turbo")
        for m_key, m_info in PERFORMANCE_MODES.items():
            self.mode_combo.addItem(m_info["label"], m_key)
        idx = self.mode_combo.findData(cur_mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        f1.addRow("性能档位:", self.mode_combo)

        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, 512)
        self.threads_spin.setValue(int(self.config.get("threads_per_task", 128)))
        self.threads_spin.setFixedWidth(110)
        f1.addRow("单任务最大通道 (1-512):", self.threads_spin)

        self.conc_spin = QSpinBox()
        self.conc_spin.setRange(1, 10)
        self.conc_spin.setValue(int(self.config.get("max_concurrent_tasks", 3)))
        self.conc_spin.setFixedWidth(110)
        f1.addRow("最大同时下载任务数:", self.conc_spin)

        self.chk_smart_conc = QCheckBox("按网盘特征智能分配最佳通道数（夸克/UC高并发，百度/迅雷防 429 风控）")
        self.chk_smart_conc.setChecked(bool(self.config.get("smart_drive_concurrency", True)))
        f1.addRow("智能调度:", self.chk_smart_conc)

        self.chk_auto_retry = QCheckBox("连接失败时自动延迟 3 分钟重试（最多 2 轮，无需守候）")
        self.chk_auto_retry.setChecked(bool(self.config.get("auto_retry_on_error", True)))
        f1.addRow("自动重试:", self.chk_auto_retry)
        layout.addWidget(c1)

        # ==================== 卡片 2：直链助手与本地服务 ====================
        c2, f2 = self._make_section("🌐 直链助手、Aria2 RPC 与播放器")

        self.rpc_port_spin = QSpinBox()
        self.rpc_port_spin.setRange(1024, 65535)
        self.rpc_port_spin.setValue(int(self.config.get("rpc_port", 6800)))
        self.rpc_port_spin.setFixedWidth(110)
        f2.addRow("内置 Aria2 RPC 端口:", self.rpc_port_spin)

        self.chk_linkswift = QCheckBox("自动为支持网盘注入离线 LinkSwift 直链助手")
        self.chk_linkswift.setChecked(bool(self.config.get("enable_linkswift", True)))
        f2.addRow("直链增强:", self.chk_linkswift)

        self.chk_intercept = QCheckBox("自动拦截网页下载并转入 HyperEngine 多通道引擎")
        self.chk_intercept.setChecked(bool(self.config.get("intercept_browser_downloads", True)))
        f2.addRow("下载接管:", self.chk_intercept)

        self.chk_tray = QCheckBox("点击关闭按钮时最小化到系统托盘继续后台下载")
        self.chk_tray.setChecked(bool(self.config.get("minimize_to_tray", True)))
        f2.addRow("后台常驻:", self.chk_tray)

        vlc_row = QHBoxLayout()
        self.vlc_edit = QLineEdit(self.config.get("vlc_path", ""))
        self.vlc_edit.setPlaceholderText("留空则自动探测本机 VLC / PotPlayer")
        btn_vlc = QPushButton("选择程序")
        btn_vlc.clicked.connect(self._browse_vlc)
        vlc_row.addWidget(self.vlc_edit)
        vlc_row.addWidget(btn_vlc)
        f2.addRow("边下边播播放器:", vlc_row)
        layout.addWidget(c2)

        # ==================== 卡片 3：多网盘账号安全隔离 ====================
        c3, f3 = self._make_section("🛡️ 网盘账号独立管理与维护")

        logout_row = QHBoxLayout()
        self.drive_combo = QComboBox()
        for d in CLOUD_DRIVES:
            self.drive_combo.addItem(d["name"], d["id"])
        btn_logout_one = QPushButton("仅清除该网盘登录态")
        btn_logout_one.clicked.connect(self._clear_single_drive)
        logout_row.addWidget(self.drive_combo)
        logout_row.addWidget(btn_logout_one)
        logout_row.addStretch()
        f3.addRow("单网盘精确退出:", logout_row)

        maint_row = QHBoxLayout()
        btn_update_js = QPushButton("在线更新 LinkSwift 脚本")
        btn_update_js.setObjectName("AccentButton")
        btn_update_js.clicked.connect(self._update_linkswift)
        btn_clear = QPushButton("清空全部网盘缓存")
        btn_clear.setObjectName("DangerButton")
        btn_clear.clicked.connect(self._clear_cache)
        maint_row.addWidget(btn_update_js)
        maint_row.addWidget(btn_clear)
        maint_row.addStretch()
        f3.addRow("维护工具:", maint_row)
        layout.addWidget(c3)

        # 底部保存栏
        btn_row = QHBoxLayout()
        btn_save = QPushButton("💾 保存全部设置")
        btn_save.setObjectName("PrimaryButton")
        btn_save.setFixedHeight(38)
        btn_save.setMinimumWidth(160)
        btn_save.clicked.connect(self._save)
        btn_row.addWidget(btn_save)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        info_lbl = QLabel(
            f"CloudSwift v{APP_VERSION} HyperEngine · 纯免费开源本地客户端 · 无广告、无后台遥测\n"
            f"数据目录：{get_data_dir()}  |  内置 RPC：http://127.0.0.1:{self.config.get('rpc_port', 6800)}/jsonrpc"
        )
        info_lbl.setStyleSheet("color: #64748B; font-size: 11.5px;")
        layout.addWidget(info_lbl)
        layout.addStretch()

        scroll.setWidget(body)
        outer.addWidget(scroll)

        self.script_updated.connect(self._on_script_updated)

    def _make_section(self, title_text: str):
        card = QFrame()
        card.setObjectName("TaskCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(20, 16, 20, 16)
        v.setSpacing(12)
        h = QLabel(title_text)
        h.setStyleSheet("font-size: 14px; font-weight: 700; color: #F1F5F9; background: transparent;")
        v.addWidget(h)
        form = QFormLayout()
        form.setSpacing(12)
        v.addLayout(form)
        return card, form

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
