# -*- coding: utf-8 -*-
"""CloudSwift 主窗口：八大网盘侧边栏 + 增强浏览器 + 下载中心 + 设置 + 系统托盘"""

from typing import Dict

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QGuiApplication, QIcon, QKeySequence, QLinearGradient, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QStatusBar,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .config import APP_TITLE, CLOUD_DRIVES, AppConfig, get_resource_dir, should_inject_linkswift
from .downloader import DownloadManager, format_size
from .rpc_server import Aria2CompatServer
from .share_parser import (
    ParsedShare,
    decode_qr_from_file,
    decode_qr_from_qimage,
    parse_share_text,
)
from .ui_downloads import DownloadsPanel
from .ui_hf import HuggingFacePanel
from .ui_lan_send import LanSendPanel
from .ui_media import MediaSnifferPanel
from .ui_settings import SettingsPanel
from .web_view import CloudDriveView, CloudWebEngineManager


class ShareParseDialog(QDialog):
    """分享链接 / 口令文案 / 二维码截图 智能解析弹窗"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("智能解析：分享链接 / 口令 / 二维码截图")
        self.setMinimumWidth(540)
        self.parsed_share: ParsedShare | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        tip = QLabel(
            "支持三种方式：\n"
            "1. 直接粘贴带提取码/口令的分享文案（自动提取链接、自动识别网盘与提取码）\n"
            "2. 截图二维码后点击「识别剪贴板二维码截图」\n"
            "3. 点击「选择二维码图片」从本地打开二维码"
        )
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #94A3B8; font-size: 12px;")
        layout.addWidget(tip)

        self.text_edit = QTextEdit()
        self.text_edit.setPlaceholderText("在此粘贴网盘分享链接或完整口令文案（如：链接：https://pan.quark.cn/s/xxx 提取码：8888）")
        self.text_edit.setFixedHeight(100)
        layout.addWidget(self.text_edit)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("color: #38BDF8; font-size: 12px;")
        layout.addWidget(self.status_lbl)

        qr_row = QHBoxLayout()
        btn_paste_qr = QPushButton("📷 识别剪贴板二维码截图")
        btn_paste_qr.clicked.connect(self._scan_clipboard_qr)
        qr_row.addWidget(btn_paste_qr)

        btn_file_qr = QPushButton("🖼️ 选择本地二维码图片")
        btn_file_qr.clicked.connect(self._scan_file_qr)
        qr_row.addWidget(btn_file_qr)
        qr_row.addStretch()
        layout.addLayout(qr_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("取消")
        btn_cancel.clicked.connect(self.reject)
        btn_go = QPushButton("解析并直达网盘")
        btn_go.setObjectName("PrimaryButton")
        btn_go.clicked.connect(self._submit)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_go)
        layout.addLayout(btn_row)

        # 打开时自动探测剪贴板里是否有分享链接或二维码截图
        cb = QGuiApplication.clipboard()
        if cb:
            if not cb.image().isNull():
                self.status_lbl.setText("检测到剪贴板中有图片，点击「识别剪贴板二维码截图」即可解析")
            elif cb.text() and "http" in cb.text().lower():
                self.text_edit.setPlainText(cb.text().strip())

    def _scan_clipboard_qr(self):
        cb = QGuiApplication.clipboard()
        img = cb.image() if cb else None
        if img is None or img.isNull():
            QMessageBox.warning(self, "未检测到图片", "剪贴板中没有图片，请先截一张二维码图（Win+Shift+S）再点此按钮。")
            return
        decoded = decode_qr_from_qimage(img)
        if not decoded:
            QMessageBox.warning(self, "未识别到二维码", "未能从剪贴板图片中解析出二维码，请确保二维码清晰完整。")
            return
        self.text_edit.setPlainText(decoded)
        self.status_lbl.setText(f"✓ 二维码识别成功：{decoded[:80]}")

    def _scan_file_qr(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择包含二维码的图片", "", "图片文件 (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if not path:
            return
        decoded = decode_qr_from_file(path)
        if not decoded:
            QMessageBox.warning(self, "未识别到二维码", "未能从该图片中识别出二维码内容。")
            return
        self.text_edit.setPlainText(decoded)
        self.status_lbl.setText(f"✓ 二维码识别成功：{decoded[:80]}")

    def _submit(self):
        parsed = parse_share_text(self.text_edit.toPlainText())
        if not parsed:
            QMessageBox.warning(self, "未识别到链接", "请粘贴包含 http:// 或 https:// 的有效分享链接或先识别二维码。")
            return
        self.parsed_share = parsed
        self.accept()


def make_badge_icon(text: str, color_hex: str, size: int = 24) -> QIcon:
    """动态生成带柔和双色渐变高光的圆角网盘徽章图标"""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    base_c = QColor(color_hex)
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, base_c.lighter(118))
    grad.setColorAt(1.0, base_c.darker(118))
    painter.setBrush(grad)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(0, 0, size, size, 7, 7)
    painter.setPen(QColor("#FFFFFF"))
    font = painter.font()
    font.setBold(True)
    font.setPixelSize(11 if len(text) <= 2 else 9)
    painter.setFont(font)
    painter.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, text)
    painter.end()
    return QIcon(pix)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config = AppConfig()
        self.download_manager = DownloadManager(self.config, self)
        self.rpc_server = Aria2CompatServer(self.config, self.download_manager)
        self.rpc_server.start()

        self.engine_mgr = CloudWebEngineManager(self.config, self.download_manager)

        self.setWindowTitle(APP_TITLE)
        self.resize(1380, 860)
        self.setMinimumSize(1020, 660)

        icon_path = get_resource_dir() / "app_icon.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        else:
            self.setWindowIcon(make_badge_icon("CS", "#3B82F6", 48))

        self.drive_views: Dict[str, CloudDriveView] = {}
        self.nav_buttons: Dict[str, QPushButton] = {}
        self.current_key: str = ""

        self._build_ui()
        self._build_tray()
        self._connect_signals()

        # 默认打开第一个网盘（百度网盘）
        self.switch_to("baidu")

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ==================== 左侧导航栏 ====================
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(226)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(12, 14, 12, 14)
        side_layout.setSpacing(6)

        # 品牌 Logo 玻璃卡片
        brand_card = QFrame()
        brand_card.setObjectName("BrandCard")
        bc_layout = QVBoxLayout(brand_card)
        bc_layout.setContentsMargins(12, 10, 12, 10)
        bc_layout.setSpacing(4)

        bc_top = QHBoxLayout()
        brand = QLabel("⚡ CloudSwift")
        brand.setStyleSheet("font-size: 16px; font-weight: 800; color: #F8FAFC; background: transparent;")
        bc_top.addWidget(brand)
        bc_top.addStretch()
        ver_pill = QLabel("v4.0")
        ver_pill.setObjectName("VersionPill")
        bc_top.addWidget(ver_pill)
        bc_layout.addLayout(bc_top)

        brand_sub = QLabel("全能聚合 · 网盘·视频·AI·快传")
        brand_sub.setStyleSheet("font-size: 11px; color: #94A3B8; background: transparent;")
        bc_layout.addWidget(brand_sub)
        side_layout.addWidget(brand_card)

        sec_lbl = QLabel(f"云盘空间 ({len(CLOUD_DRIVES)})")
        sec_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B; padding: 8px 8px 2px 8px; letter-spacing: 1px;")
        side_layout.addWidget(sec_lbl)

        # 网盘导航列表放入可滚动容器，确保 10+ 网盘在小屏下也完美显示
        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_scroll.setStyleSheet("background: transparent;")

        nav_inner = QWidget()
        nav_inner.setStyleSheet("background: transparent;")
        nav_inner_layout = QVBoxLayout(nav_inner)
        nav_inner_layout.setContentsMargins(0, 0, 2, 0)
        nav_inner_layout.setSpacing(4)

        for drive in CLOUD_DRIVES:
            btn = QPushButton(f"  {drive['name']}")
            btn.setObjectName("NavButton")
            btn.setIcon(make_badge_icon(drive["short"], drive["color"]))
            btn.setCheckable(True)
            btn.setFixedHeight(36)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            did = drive["id"]
            btn.clicked.connect(lambda _checked=False, k=did: self.switch_to(k))
            nav_inner_layout.addWidget(btn)
            self.nav_buttons[did] = btn

        nav_inner_layout.addStretch()
        nav_scroll.setWidget(nav_inner)
        side_layout.addWidget(nav_scroll, 1)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #1E293B;")
        side_layout.addWidget(sep)

        tools_lbl = QLabel("全能工具箱")
        tools_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B; padding: 4px 8px 2px 8px; letter-spacing: 1px;")
        side_layout.addWidget(tools_lbl)

        self.btn_downloads = QPushButton("  下载中心")
        self.btn_downloads.setObjectName("NavButton")
        self.btn_downloads.setIcon(make_badge_icon("↓", "#10B981"))
        self.btn_downloads.setCheckable(True)
        self.btn_downloads.setFixedHeight(36)
        self.btn_downloads.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_downloads.clicked.connect(lambda: self.switch_to("downloads"))
        side_layout.addWidget(self.btn_downloads)
        self.nav_buttons["downloads"] = self.btn_downloads

        self.btn_media = QPushButton("  视频嗅探 (yt-dlp)")
        self.btn_media.setObjectName("NavButton")
        self.btn_media.setIcon(make_badge_icon("▶", "#EC4899"))
        self.btn_media.setCheckable(True)
        self.btn_media.setFixedHeight(36)
        self.btn_media.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_media.clicked.connect(lambda: self.switch_to("media"))
        side_layout.addWidget(self.btn_media)
        self.nav_buttons["media"] = self.btn_media

        self.btn_hf = QPushButton("  AI 模型下载 (HF)")
        self.btn_hf.setObjectName("NavButton")
        self.btn_hf.setIcon(make_badge_icon("AI", "#F59E0B"))
        self.btn_hf.setCheckable(True)
        self.btn_hf.setFixedHeight(36)
        self.btn_hf.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_hf.clicked.connect(lambda: self.switch_to("hf"))
        side_layout.addWidget(self.btn_hf)
        self.nav_buttons["hf"] = self.btn_hf

        self.btn_lan = QPushButton("  局域网扫码快传")
        self.btn_lan.setObjectName("NavButton")
        self.btn_lan.setIcon(make_badge_icon("传", "#06B6D4"))
        self.btn_lan.setCheckable(True)
        self.btn_lan.setFixedHeight(36)
        self.btn_lan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_lan.clicked.connect(lambda: self.switch_to("lan"))
        side_layout.addWidget(self.btn_lan)
        self.nav_buttons["lan"] = self.btn_lan

        self.btn_settings = QPushButton("  偏好设置")
        self.btn_settings.setObjectName("NavButton")
        self.btn_settings.setIcon(make_badge_icon("⚙", "#64748B"))
        self.btn_settings.setCheckable(True)
        self.btn_settings.setFixedHeight(36)
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_settings.clicked.connect(lambda: self.switch_to("settings"))
        side_layout.addWidget(self.btn_settings)
        self.nav_buttons["settings"] = self.btn_settings

        main_layout.addWidget(sidebar)

        # ==================== 右侧内容区 ====================
        right_box = QWidget()
        right_layout = QVBoxLayout(right_box)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        # 顶部浏览器工具栏（仅在网盘视图显示）
        self.toolbar = QFrame()
        self.toolbar.setObjectName("TopToolbar")
        self.toolbar.setFixedHeight(56)
        tb_layout = QHBoxLayout(self.toolbar)
        tb_layout.setContentsMargins(14, 8, 14, 8)
        tb_layout.setSpacing(8)

        self.btn_back = QPushButton("←")
        self.btn_back.setObjectName("IconToolButton")
        self.btn_back.setFixedSize(34, 34)
        self.btn_back.setToolTip("后退")
        self.btn_back.clicked.connect(self._go_back)
        tb_layout.addWidget(self.btn_back)

        self.btn_forward = QPushButton("→")
        self.btn_forward.setObjectName("IconToolButton")
        self.btn_forward.setFixedSize(34, 34)
        self.btn_forward.setToolTip("前进")
        self.btn_forward.clicked.connect(self._go_forward)
        tb_layout.addWidget(self.btn_forward)

        self.btn_reload = QPushButton("↻")
        self.btn_reload.setObjectName("IconToolButton")
        self.btn_reload.setFixedSize(34, 34)
        self.btn_reload.setToolTip("刷新页面 (F5)")
        self.btn_reload.clicked.connect(self._reload_page)
        tb_layout.addWidget(self.btn_reload)

        self.btn_home = QPushButton("⌂")
        self.btn_home.setObjectName("IconToolButton")
        self.btn_home.setFixedSize(34, 34)
        self.btn_home.setToolTip("返回当前网盘首页")
        self.btn_home.clicked.connect(self._go_home)
        tb_layout.addWidget(self.btn_home)

        self.url_bar = QLineEdit()
        self.url_bar.setObjectName("UrlPill")
        self.url_bar.setPlaceholderText("粘贴任意网盘分享链接或带提取码口令（自动识别网盘与密码）回车直达")
        self.url_bar.setFixedHeight(35)
        self.url_bar.returnPressed.connect(self._navigate_url_bar)
        tb_layout.addWidget(self.url_bar, 1)

        self.btn_share_qr = QPushButton("📷 识码/口令")
        self.btn_share_qr.setObjectName("AccentButton")
        self.btn_share_qr.setFixedHeight(34)
        self.btn_share_qr.setToolTip("粘贴二维码截图或带提取码的分享口令，自动跳转对应网盘")
        self.btn_share_qr.clicked.connect(self._open_share_parse_dialog)
        tb_layout.addWidget(self.btn_share_qr)

        self.ls_badge = QLabel("直链助手: 待命")
        self.ls_badge.setObjectName("BadgeIdle")
        tb_layout.addWidget(self.ls_badge)

        self.btn_reinject = QPushButton("重载助手")
        self.btn_reinject.setFixedHeight(32)
        self.btn_reinject.setToolTip("若页面未出现下载助手按钮，点此重新注入 LinkSwift")
        self.btn_reinject.clicked.connect(self._reinject_linkswift)
        tb_layout.addWidget(self.btn_reinject)

        self.btn_quick_dl = QPushButton("+ 新建下载")
        self.btn_quick_dl.setObjectName("PrimaryButton")
        self.btn_quick_dl.setFixedHeight(32)
        self.btn_quick_dl.clicked.connect(self._open_quick_new_task)
        tb_layout.addWidget(self.btn_quick_dl)

        right_layout.addWidget(self.toolbar)

        # 页面堆栈
        self.stack = QStackedWidget()
        self.stack_indices: Dict[str, int] = {}

        for drive in CLOUD_DRIVES:
            view = CloudDriveView(self.engine_mgr, drive["url"], self)
            view.urlChanged.connect(lambda u, k=drive["id"]: self._on_view_url_changed(k, u))
            view.toast_message.connect(self.show_toast)
            view.linkswift_status_changed.connect(lambda ok, k=drive["id"]: self._on_ls_status(k, ok))
            self.drive_views[drive["id"]] = view
            idx = self.stack.addWidget(view)
            self.stack_indices[drive["id"]] = idx

        self.downloads_panel = DownloadsPanel(self.config, self.download_manager, self)
        self.downloads_panel.toast_message.connect(self.show_toast)
        self.stack_indices["downloads"] = self.stack.addWidget(self.downloads_panel)

        self.media_panel = MediaSnifferPanel(self.config, self)
        self.media_panel.toast_message.connect(self.show_toast)
        self.stack_indices["media"] = self.stack.addWidget(self.media_panel)

        self.hf_panel = HuggingFacePanel(self.config, self.download_manager, self)
        self.hf_panel.toast_message.connect(self.show_toast)
        self.hf_panel.jump_to_downloads.connect(lambda: self.switch_to("downloads"))
        self.stack_indices["hf"] = self.stack.addWidget(self.hf_panel)

        self.lan_panel = LanSendPanel(self.config, self)
        self.lan_panel.toast_message.connect(self.show_toast)
        self.stack_indices["lan"] = self.stack.addWidget(self.lan_panel)

        self.settings_panel = SettingsPanel(self.config, self)
        self.settings_panel.clear_cache_requested.connect(self._clear_all_cache)
        self.settings_panel.clear_drive_cookies_requested.connect(self._clear_single_drive_cache)
        self.settings_panel.script_updated.connect(self._on_script_updated_refresh)
        self.stack_indices["settings"] = self.stack.addWidget(self.settings_panel)

        right_layout.addWidget(self.stack, 1)
        main_layout.addWidget(right_box, 1)

        # ==================== 底部状态栏 ====================
        sb = QStatusBar()
        sb.setObjectName("AppStatusBar")
        self.setStatusBar(sb)

        ports_str = " / ".join(str(p) for p in self.rpc_server.active_ports)
        rpc_text = f"Aria2 RPC: {ports_str} (已就绪)" if self.rpc_server.running else "Aria2 RPC: 端口被占用"
        self.rpc_status_lbl = QLabel(rpc_text)
        self.rpc_status_lbl.setStyleSheet("color: #34D399;" if self.rpc_server.running else "color: #F87171;")
        sb.addWidget(self.rpc_status_lbl)

        self.toast_lbl = QLabel("")
        self.toast_lbl.setStyleSheet("color: #38BDF8; padding-left: 16px;")
        sb.addWidget(self.toast_lbl, 1)

        self.global_speed_lbl = QLabel("总速度: 0 B/s  |  活动任务: 0")
        self.global_speed_lbl.setStyleSheet("color: #CBD5E1; font-weight: 600;")
        sb.addPermanentWidget(self.global_speed_lbl)

    def _build_tray(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        menu = QMenu()
        act_show = QAction("显示主窗口", self)
        act_show.triggered.connect(self.showNormal)
        act_quit = QAction("退出 CloudSwift", self)
        act_quit.triggered.connect(self._force_quit)
        menu.addAction(act_show)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _connect_signals(self):
        self.download_manager.global_speed_updated.connect(self._on_global_speed)
        self.download_manager.task_added.connect(self._on_task_added_notify)
        self.download_manager.task_completed.connect(self._on_task_completed_notify)

        # 全局快捷键：Ctrl+N 新建下载，Ctrl+R / F5 刷新当前网盘，Ctrl+D 跳转下载中心
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self._open_quick_new_task)
        QShortcut(QKeySequence("Ctrl+D"), self, activated=lambda: self.switch_to("downloads"))
        QShortcut(QKeySequence("F5"), self, activated=self._reload_page)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self._reload_page)

    def _on_script_updated_refresh(self, ok: bool, _msg: str):
        if ok:
            self.engine_mgr.get_linkswift_js(force_rebuild=True)
            self.show_toast("已刷新内置 LinkSwift 引擎缓存")

    def switch_to(self, key: str):
        if key not in self.stack_indices:
            return
        self.current_key = key
        for k, btn in self.nav_buttons.items():
            btn.setChecked(k == key)

        self.stack.setCurrentIndex(self.stack_indices[key])
        is_drive = key in self.drive_views
        self.toolbar.setVisible(is_drive)

        if is_drive:
            view = self.drive_views[key]
            view.ensure_loaded()
            cur_url = view.url()
            self.url_bar.setText(cur_url.toString() or view.initial_url)
            from .config import should_inject_linkswift
            self._on_ls_status(key, should_inject_linkswift(cur_url.host()))

    def _active_view(self):
        return self.drive_views.get(self.current_key)

    def _go_home(self):
        v = self._active_view()
        if v:
            v.setUrl(QUrl(v.initial_url))

    def _go_back(self):
        v = self._active_view()
        if v:
            v.back()

    def _go_forward(self):
        v = self._active_view()
        if v:
            v.forward()

    def _reload_page(self):
        v = self._active_view()
        if v:
            v.reload()

    def _navigate_url_bar(self):
        raw = self.url_bar.text().strip()
        if not raw:
            return
        parsed = parse_share_text(raw)
        if parsed:
            self._open_parsed_share(parsed)
            return
        if not raw.startswith(("http://", "https://")):
            raw = "https://" + raw
        v = self._active_view()
        if v:
            v.setUrl(QUrl(raw))

    def _open_share_parse_dialog(self):
        dlg = ShareParseDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.parsed_share:
            self._open_parsed_share(dlg.parsed_share)

    def _open_parsed_share(self, parsed: ParsedShare):
        if parsed.drive_id and parsed.drive_id in self.drive_views:
            self.switch_to(parsed.drive_id)
        elif self.current_key not in self.drive_views:
            self.switch_to(CLOUD_DRIVES[0]["id"])

        v = self._active_view()
        if v:
            v.setUrl(QUrl(parsed.url))
        if parsed.passcode:
            QGuiApplication.clipboard().setText(parsed.passcode)
            self.show_toast(f"已跳转到【{parsed.drive_name}】，提取码 {parsed.passcode} 已自动复制到剪贴板")
        else:
            self.show_toast(f"已识别为【{parsed.drive_name}】，正在打开分享页...")

    def _reinject_linkswift(self):
        v = self._active_view()
        if v:
            v.force_inject_linkswift()

    def _open_quick_new_task(self):
        # 如果剪贴板里恰好是下载链接或 cURL 命令，自动预填
        cb = QGuiApplication.clipboard()
        prefill = ""
        if cb and cb.text():
            txt = cb.text().strip()
            if txt.startswith(("http://", "https://", "curl ", "curl\t")):
                prefill = txt
        self.switch_to("downloads")
        self.downloads_panel.open_new_task_dialog(prefill=prefill)

    def _on_view_url_changed(self, key: str, url: QUrl):
        if key == self.current_key:
            self.url_bar.setText(url.toString())

    def _on_ls_status(self, key: str, active: bool):
        if key == self.current_key:
            if active:
                self.ls_badge.setText("✓ LinkSwift 已注入")
                self.ls_badge.setObjectName("BadgeActive")
            else:
                self.ls_badge.setText("直链助手: 待命")
                self.ls_badge.setObjectName("BadgeIdle")
            self.ls_badge.style().unpolish(self.ls_badge)
            self.ls_badge.style().polish(self.ls_badge)

    def _on_global_speed(self, speed: float, active_count: int):
        self.global_speed_lbl.setText(f"总速度: {format_size(speed)}/s  |  活动任务: {active_count}")
        if active_count > 0:
            self.btn_downloads.setText(f"  下载中心 ({active_count})")
        else:
            self.btn_downloads.setText("  下载中心")

    def _on_task_added_notify(self, task_id: str):
        t = self.download_manager.get_task(task_id)
        if t:
            self.show_toast(f"已接管下载任务：{t.filename} ({t.source})")

    def _on_task_completed_notify(self, _task_id: str, filename: str):
        self.show_toast(f"下载完成：{filename}")
        if self.tray.isVisible():
            self.tray.showMessage("CloudSwift 下载完成", filename, QSystemTrayIcon.MessageIcon.Information, 3500)
        # 检查是否开启了“全部下载完成后自动关机”
        if self.config.get("shutdown_on_complete", False):
            tasks = self.download_manager.get_all_tasks()
            still_running = any(t.status in ("downloading", "waiting") for t in tasks)
            if not still_running:
                import subprocess
                subprocess.Popen(["shutdown", "/s", "/t", "60"])
                self.show_toast("全部任务已完成，系统将在 60 秒后自动关机（可运行 shutdown /a 取消）")

    def show_toast(self, msg: str):
        self.toast_lbl.setText(msg)
        QTimer.singleShot(4500, lambda: self.toast_lbl.setText("") if self.toast_lbl.text() == msg else None)

    def _clear_all_cache(self):
        self.engine_mgr.profile.cookieStore().deleteAllCookies()
        self.engine_mgr.profile.clearHttpCache()
        self.show_toast("已清除所有网盘缓存与登录状态")

    def _clear_single_drive_cache(self, drive_id: str):
        removed = self.engine_mgr.clear_cookies_for_drive(drive_id)
        v = self.drive_views.get(drive_id)
        if v:
            v.reload()
        self.show_toast(f"已单独清除该网盘的 {removed} 条登录 Cookie，其他网盘账号未受影响")

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.showNormal()
            self.activateWindow()

    def _force_quit(self):
        self.lan_panel.stop_server()
        self.download_manager.shutdown()
        self.rpc_server.stop()
        self.tray.hide()
        from PySide6.QtWidgets import QApplication
        QApplication.quit()

    def closeEvent(self, event):
        if self.config.get("minimize_to_tray", False) and self.tray.isVisible():
            self.hide()
            self.tray.showMessage("CloudSwift 仍在后台运行", "双击托盘图标可恢复主窗口", QSystemTrayIcon.MessageIcon.Information, 2500)
            event.ignore()
            return
        self.lan_panel.stop_server()
        self.download_manager.shutdown()
        self.rpc_server.stop()
        self.tray.hide()
        event.accept()
