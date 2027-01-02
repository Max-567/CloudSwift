# -*- coding: utf-8 -*-
"""下载中心面板与新建直链/cURL任务弹窗"""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .config import PERFORMANCE_MODES, AppConfig
from .downloader import (
    DownloadManager,
    DownloadTask,
    format_eta,
    format_size,
    parse_curl_or_url,
)


class NewTaskDialog(QDialog):
    """新建下载任务弹窗（支持纯直链 URL 或完整 cURL 命令自动解析）"""

    def __init__(self, config: AppConfig, parent=None, prefill: str = ""):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("新建高速下载任务")
        self.setMinimumWidth(560)
        self.setObjectName("ModernDialog")

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        tip = QLabel("支持直接粘贴网盘直链 URL，或从 LinkSwift 复制的完整 cURL 命令（自动提取 UA / Referer / Cookie）")
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #94A3B8; font-size: 12px;")
        layout.addWidget(tip)

        self.url_input = QTextEdit()
        self.url_input.setPlaceholderText("粘贴下载链接 http(s)://... 或 curl -H ... 命令")
        self.url_input.setFixedHeight(96)
        if prefill:
            self.url_input.setPlainText(prefill)
        layout.addWidget(self.url_input)

        # 文件名
        row_fn = QHBoxLayout()
        row_fn.addWidget(QLabel("保存文件名:"))
        self.fn_input = QLineEdit()
        self.fn_input.setPlaceholderText("留空则自动识别")
        row_fn.addWidget(self.fn_input)
        layout.addLayout(row_fn)

        # User-Agent（可选）
        row_ua = QHBoxLayout()
        row_ua.addWidget(QLabel("自定义 UA:"))
        self.ua_input = QLineEdit()
        self.ua_input.setPlaceholderText("留空使用默认 UA（百度/夸克等可按需填写）")
        row_ua.addWidget(self.ua_input)
        layout.addLayout(row_ua)

        # 保存目录 + 线程数
        row_dir = QHBoxLayout()
        row_dir.addWidget(QLabel("保存到:"))
        self.dir_input = QLineEdit(self.config.get("download_dir"))
        btn_browse = QPushButton("浏览")
        btn_browse.setFixedWidth(68)
        btn_browse.clicked.connect(self._browse_dir)
        row_dir.addWidget(self.dir_input)
        row_dir.addWidget(btn_browse)

        row_dir.addSpacing(10)
        row_dir.addWidget(QLabel("并发通道:"))
        self.thread_spin = QSpinBox()
        self.thread_spin.setRange(1, 512)
        self.thread_spin.setValue(int(self.config.get("threads_per_task", 128)))
        self.thread_spin.setFixedWidth(74)
        row_dir.addWidget(self.thread_spin)
        layout.addLayout(row_dir)

        # 按钮行
        btn_row = QHBoxLayout()
        btn_paste = QPushButton("粘贴剪贴板")
        btn_paste.clicked.connect(self._paste_clipboard)
        btn_row.addWidget(btn_paste)
        btn_row.addStretch()
        btn_cancel = QPushButton("取消")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("开始高速下载")
        btn_ok.setObjectName("PrimaryButton")
        btn_ok.clicked.connect(self._on_submit)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

        self.parsed_result = None

    def _browse_dir(self):
        chosen = QFileDialog.getExistingDirectory(self, "选择下载目录", self.dir_input.text())
        if chosen:
            self.dir_input.setText(chosen)

    def _paste_clipboard(self):
        cb = QGuiApplication.clipboard()
        if cb and cb.text():
            self.url_input.setPlainText(cb.text().strip())

    def _on_submit(self):
        raw = self.url_input.toPlainText().strip()
        url, headers, parsed_fn = parse_curl_or_url(raw)
        if not url.startswith(("http://", "https://")):
            QMessageBox.warning(self, "无效链接", "请输入有效的 http:// 或 https:// 下载链接或 cURL 命令。")
            return
        custom_ua = self.ua_input.text().strip()
        if custom_ua:
            headers["User-Agent"] = custom_ua
        fn = self.fn_input.text().strip() or parsed_fn
        self.parsed_result = {
            "url": url,
            "headers": headers,
            "filename": fn,
            "save_dir": self.dir_input.text().strip() or self.config.get("download_dir"),
            "threads": self.thread_spin.value(),
        }
        self.accept()


VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".webm", ".ts", ".m4v"}


def _is_video_file(filename: str) -> bool:
    return Path(filename).suffix.lower() in VIDEO_EXTS


def _find_vlc_executable(custom_path: str = "") -> str:
    if custom_path and Path(custom_path).exists():
        return custom_path
    candidates = [
        shutil.which("vlc") or "",
        r"C:\Program Files\VideoLAN\VLC\vlc.exe",
        r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe",
        r"C:\Program Files\DAUM\PotPlayer\PotPlayerMini64.exe",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return ""


def _file_emoji(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in (".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".webm"):
        return "🎬"
    if ext in (".zip", ".rar", ".7z", ".tar", ".gz", ".xz"):
        return "📦"
    if ext in (".exe", ".msi", ".dmg", ".apk", ".iso"):
        return "💿"
    if ext in (".mp3", ".flac", ".wav", ".aac", ".ogg"):
        return "🎵"
    if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"):
        return "🖼️"
    if ext in (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md"):
        return "📄"
    return "📁"


class TaskCardWidget(QFrame):
    """单个下载任务卡片"""

    def __init__(self, task: DownloadTask, manager: DownloadManager, parent=None):
        super().__init__(parent)
        self.task_id = task.id
        self.manager = manager
        self.setObjectName("TaskCard")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(8)

        # 第一行：文件名 + 来源标签 + 操作按钮
        top = QHBoxLayout()
        self.name_lbl = QLabel(f"{_file_emoji(task.filename)}  {task.filename}")
        self.name_lbl.setStyleSheet("font-size: 14px; font-weight: 600; color: #F8FAFC;")
        self.name_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        top.addWidget(self.name_lbl, 1)

        self.source_lbl = QLabel(task.source)
        self.source_lbl.setObjectName("SourceBadge")
        top.addWidget(self.source_lbl)

        self.btn_toggle = QPushButton("暂停")
        self.btn_toggle.setFixedHeight(28)
        self.btn_toggle.clicked.connect(self._on_toggle)
        top.addWidget(self.btn_toggle)

        self.btn_folder = QPushButton("打开位置")
        self.btn_folder.setFixedHeight(28)
        self.btn_folder.clicked.connect(self._on_open_folder)
        top.addWidget(self.btn_folder)

        self.btn_play = QPushButton("▶ 边下边播")
        self.btn_play.setFixedHeight(28)
        self.btn_play.setToolTip("使用 VLC / 本地播放器直接播放（支持未下完边下边播）")
        self.btn_play.clicked.connect(self._on_play_video)
        self.btn_play.setVisible(_is_video_file(task.filename))
        top.addWidget(self.btn_play)

        self.btn_export = QPushButton("导出命令 ▾")
        self.btn_export.setFixedHeight(28)
        self.btn_export.clicked.connect(self._on_export_menu)
        top.addWidget(self.btn_export)

        self.btn_del = QPushButton("删除")
        self.btn_del.setObjectName("DangerButton")
        self.btn_del.setFixedHeight(28)
        self.btn_del.clicked.connect(self._on_delete)
        top.addWidget(self.btn_del)
        root.addLayout(top)

        # 第二行：进度条
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(8)
        root.addWidget(self.progress_bar)

        # 第三行：状态、大小、速度、剩余时间
        bot = QHBoxLayout()
        self.status_lbl = QLabel()
        self.status_lbl.setStyleSheet("font-size: 12px; color: #94A3B8;")
        bot.addWidget(self.status_lbl, 1)

        self.speed_lbl = QLabel()
        self.speed_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #38BDF8;")
        bot.addWidget(self.speed_lbl)
        root.addLayout(bot)

        self.refresh(task)

    def refresh(self, task: DownloadTask):
        self.name_lbl.setText(f"{_file_emoji(task.filename)}  {task.filename}")
        self.btn_play.setVisible(_is_video_file(task.filename))
        self.progress_bar.setValue(int(task.progress * 10))

        total_str = format_size(task.total_size) if task.total_size > 0 else "未知大小"
        done_str = format_size(task.downloaded)

        if task.status == "downloading":
            self.btn_toggle.setText("暂停")
            self.btn_toggle.setVisible(True)
            eta = ""
            if task.speed > 0 and task.total_size > task.downloaded:
                eta = f" · 剩余 {format_eta((task.total_size - task.downloaded) / task.speed)}"
            chunks_info = (
                f" · ⚡{task.active_conns}/{task.threads}通道"
                if task.supports_range and task.threads > 1
                else " · 单流"
            )
            throttle_info = " · 限速避让中" if task.throttle_level > 0 else ""
            self.status_lbl.setText(
                f"下载中  {done_str} / {total_str}  ({task.progress:.1f}%){chunks_info}{throttle_info}{eta}"
            )
            self.status_lbl.setStyleSheet("font-size: 12px; color: #CBD5E1;")
            self.speed_lbl.setText(f"{format_size(task.speed)}/s")
        elif task.status == "waiting":
            self.btn_toggle.setText("暂停")
            self.btn_toggle.setVisible(True)
            self.status_lbl.setText("排队等待中...")
            self.status_lbl.setStyleSheet("font-size: 12px; color: #FBBF24;")
            self.speed_lbl.setText("")
        elif task.status == "paused":
            self.btn_toggle.setText("继续")
            self.btn_toggle.setVisible(True)
            self.status_lbl.setText(f"已暂停  {done_str} / {total_str}  ({task.progress:.1f}%)")
            self.status_lbl.setStyleSheet("font-size: 12px; color: #94A3B8;")
            self.speed_lbl.setText("")
        elif task.status == "completed":
            self.btn_toggle.setVisible(False)
            self.status_lbl.setText(f"已完成  ·  {total_str}  ·  {task.save_dir}")
            self.status_lbl.setStyleSheet("font-size: 12px; color: #34D399;")
            self.speed_lbl.setText("完成")
            self.speed_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #34D399;")
        elif task.status == "error":
            self.btn_toggle.setText("重试")
            self.btn_toggle.setVisible(True)
            self.status_lbl.setText(f"失败: {task.error_msg or '网络异常'}")
            self.status_lbl.setStyleSheet("font-size: 12px; color: #F87171;")
            self.speed_lbl.setText("")

    def _on_toggle(self):
        t = self.manager.get_task(self.task_id)
        if not t:
            return
        if t.status in ("downloading", "waiting"):
            self.manager.pause_task(self.task_id)
        else:
            self.manager.resume_task(self.task_id)

    def _on_open_folder(self):
        t = self.manager.get_task(self.task_id)
        if not t:
            return
        if t.file_path.exists():
            subprocess.Popen(["explorer", "/select,", str(t.file_path)])
        elif Path(t.save_dir).exists():
            os.startfile(t.save_dir)

    def _on_export_menu(self):
        t = self.manager.get_task(self.task_id)
        if not t:
            return
        menu = QMenu(self)
        act_url = QAction("复制纯直链 URL", self)
        act_url.triggered.connect(lambda: QGuiApplication.clipboard().setText(t.url))
        act_curl = QAction("导出为 cURL 命令", self)
        act_curl.triggered.connect(lambda: QGuiApplication.clipboard().setText(t.export_curl_command()))
        act_aria2 = QAction("导出为 aria2c 命令", self)
        act_aria2.triggered.connect(lambda: QGuiApplication.clipboard().setText(t.export_aria2c_command()))
        menu.addAction(act_url)
        menu.addAction(act_curl)
        menu.addAction(act_aria2)
        menu.exec(self.btn_export.mapToGlobal(self.btn_export.rect().bottomLeft()))

    def _on_play_video(self):
        t = self.manager.get_task(self.task_id)
        if not t:
            return
        target = t.file_path if t.file_path.exists() else t.part_path
        if not target.exists():
            QMessageBox.information(self, "暂不可播放", "文件尚未开始写入缓冲数据，请稍等几秒。")
            return
        vlc = _find_vlc_executable(self.manager.config.get("vlc_path", ""))
        if vlc:
            subprocess.Popen([vlc, str(target)])
        else:
            try:
                os.startfile(str(target))
            except Exception:
                QMessageBox.information(
                    self,
                    "未检测到 VLC",
                    f"未检测到 VLC 播放器，可在设置中指定 VLC 路径。\n当前文件：{target}",
                )

    def _on_delete(self):
        self.manager.remove_task(self.task_id, delete_file=False)


class DownloadsPanel(QWidget):
    """下载中心主面板"""

    toast_message = Signal(str)

    def __init__(self, config: AppConfig, manager: DownloadManager, parent=None):
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self.cards: Dict[str, TaskCardWidget] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(14)

        # 顶部工具栏
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("HyperEngine 极速下载中心")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #F8FAFC;")
        sub = QLabel("异步超高并发协程内核 · IDM 动态分片窃取 · 独立合并落盘 · 自动接管 LinkSwift / Aria2")
        sub.setStyleSheet("font-size: 12px; color: #94A3B8;")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box, 1)

        self.mode_combo = QComboBox()
        self.mode_combo.setFixedHeight(36)
        cur_mode = self.config.get("performance_mode", "turbo")
        for m_key, m_info in PERFORMANCE_MODES.items():
            self.mode_combo.addItem(m_info["label"], m_key)
        idx = self.mode_combo.findData(cur_mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        header.addWidget(self.mode_combo)

        btn_new = QPushButton("+ 新建直链 / cURL")
        btn_new.setObjectName("PrimaryButton")
        btn_new.setFixedHeight(36)
        btn_new.clicked.connect(self.open_new_task_dialog)
        header.addWidget(btn_new)

        btn_dir = QPushButton("打开下载目录")
        btn_dir.setFixedHeight(36)
        btn_dir.clicked.connect(self._open_download_dir)
        header.addWidget(btn_dir)

        btn_resume_all = QPushButton("全部继续")
        btn_resume_all.setFixedHeight(36)
        btn_resume_all.clicked.connect(self.manager.resume_all)
        header.addWidget(btn_resume_all)

        btn_pause_all = QPushButton("全部暂停")
        btn_pause_all.setFixedHeight(36)
        btn_pause_all.clicked.connect(self.manager.pause_all)
        header.addWidget(btn_pause_all)

        btn_clear_done = QPushButton("清理已完成")
        btn_clear_done.setFixedHeight(36)
        btn_clear_done.clicked.connect(self._clear_completed)
        header.addWidget(btn_clear_done)
        layout.addLayout(header)

        # 高阶调度行（限速 / 下完自动关机 / 磁力提示）
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(14)
        ctrl_row.addWidget(QLabel("全局限速 (MB/s, 0=不限):"))
        self.limit_spin = QDoubleSpinBox()
        self.limit_spin.setRange(0.0, 500.0)
        self.limit_spin.setSingleStep(1.0)
        self.limit_spin.setDecimals(1)
        self.limit_spin.setValue(float(self.config.get("speed_limit_mbps", 0) or 0))
        self.limit_spin.setFixedWidth(84)
        self.limit_spin.valueChanged.connect(lambda v: self.config.set("speed_limit_mbps", float(v)))
        ctrl_row.addWidget(self.limit_spin)

        self.chk_shutdown = QCheckBox("全部下载完成后自动关机 (60秒缓冲)")
        self.chk_shutdown.setChecked(bool(self.config.get("shutdown_on_complete", False)))
        self.chk_shutdown.toggled.connect(lambda c: self.config.set("shutdown_on_complete", bool(c)))
        ctrl_row.addWidget(self.chk_shutdown)
        ctrl_row.addStretch()
        layout.addLayout(ctrl_row)

        # 实时状态 KPI 仪表盘（三联玻璃卡片）
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)

        def _make_kpi(label_txt: str, init_val: str, accent: str):
            c = QFrame()
            c.setObjectName("KpiCard")
            cl = QVBoxLayout(c)
            cl.setContentsMargins(16, 11, 16, 11)
            cl.setSpacing(2)
            l1 = QLabel(label_txt)
            l1.setStyleSheet("color: #94A3B8; font-size: 11.5px; background: transparent;")
            l2 = QLabel(init_val)
            l2.setStyleSheet(f"color: {accent}; font-size: 18px; font-weight: 800; background: transparent;")
            cl.addWidget(l1)
            cl.addWidget(l2)
            return c, l2

        c_speed, self.kpi_speed_lbl = _make_kpi("⚡ 当前实时总速度", "0 B/s", "#38BDF8")
        c_active, self.kpi_active_lbl = _make_kpi("🚀 正在下载 / 排队", "0 个任务", "#A78BFA")
        c_done, self.kpi_done_lbl = _make_kpi("✅ 累计已完成", "0 个文件", "#34D399")
        kpi_row.addWidget(c_speed, 1)
        kpi_row.addWidget(c_active, 1)
        kpi_row.addWidget(c_done, 1)
        layout.addLayout(kpi_row)

        # 任务滚动区
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("background: transparent;")

        self.list_container = QWidget()
        self.list_container.setStyleSheet("background: transparent;")
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(0, 0, 6, 0)
        self.list_layout.setSpacing(10)
        self.list_layout.addStretch()

        self.empty_card = QFrame()
        self.empty_card.setObjectName("EmptyCard")
        ec_layout = QVBoxLayout(self.empty_card)
        ec_layout.setContentsMargins(36, 44, 36, 44)
        ec_layout.setSpacing(10)
        e_title = QLabel("⚡ 准备就绪，等待高速下载任务")
        e_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_title.setStyleSheet("font-size: 16px; font-weight: 700; color: #E2E8F0; background: transparent;")
        e_sub = QLabel(
            "1. 在左侧任意网盘登录后，点击页面上的「下载助手」→「发送至 Aria2」或「直链下载」\n"
            "2. 或点击右上角「+ 新建直链 / cURL」粘贴任意下载链接 / cURL 命令即刻满速下载\n"
            "3. 支持顶部「📷 识码/口令」直接粘贴带提取码的分享文案或二维码截图"
        )
        e_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_sub.setStyleSheet("color: #94A3B8; font-size: 12.5px; line-height: 1.7; background: transparent;")
        ec_layout.addWidget(e_title)
        ec_layout.addWidget(e_sub)
        self.list_layout.insertWidget(0, self.empty_card)

        self.scroll.setWidget(self.list_container)
        layout.addWidget(self.scroll, 1)

        # 绑定信号
        self.manager.task_added.connect(self._on_task_added)
        self.manager.task_updated.connect(self._on_task_updated)
        self.manager.task_removed.connect(self._on_task_removed)
        self.manager.global_speed_updated.connect(self._on_kpi_speed)

        # 加载历史任务
        for t in self.manager.get_all_tasks():
            self._insert_card(t)
        self._update_empty_state()
        self._refresh_kpi_counts()

    def _on_mode_changed(self):
        m_key = self.mode_combo.currentData()
        if m_key in PERFORMANCE_MODES:
            self.config.set("performance_mode", m_key)
            self.config.set("threads_per_task", PERFORMANCE_MODES[m_key]["max_conn"])
            self.toast_message.emit(f"已切换下载内核模式：{PERFORMANCE_MODES[m_key]['label']}")

    def open_new_task_dialog(self, prefill: str = ""):
        dlg = NewTaskDialog(self.config, self, prefill=prefill)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.parsed_result:
            r = dlg.parsed_result
            self.manager.add_task(
                url=r["url"],
                filename=r["filename"],
                save_dir=r["save_dir"],
                headers=r["headers"],
                threads=r["threads"],
                source="手动",
                auto_start=True,
            )
            self.toast_message.emit("已添加下载任务并开始高速下载")

    def _open_download_dir(self):
        d = self.config.get("download_dir")
        Path(d).mkdir(parents=True, exist_ok=True)
        os.startfile(d)

    def _clear_completed(self):
        for t in list(self.manager.get_all_tasks()):
            if t.status == "completed":
                self.manager.remove_task(t.id, delete_file=False)

    def _insert_card(self, task: DownloadTask):
        if task.id in self.cards:
            return
        card = TaskCardWidget(task, self.manager, self.list_container)
        self.cards[task.id] = card
        self.list_layout.insertWidget(0, card)

    def _on_task_added(self, task_id: str):
        t = self.manager.get_task(task_id)
        if t:
            self._insert_card(t)
            self._update_empty_state()
            self._refresh_kpi_counts()

    def _on_task_updated(self, task_id: str):
        t = self.manager.get_task(task_id)
        card = self.cards.get(task_id)
        if t and card:
            card.refresh(t)
        self._refresh_kpi_counts()

    def _on_task_removed(self, task_id: str):
        card = self.cards.pop(task_id, None)
        if card:
            self.list_layout.removeWidget(card)
            card.deleteLater()
        self._update_empty_state()
        self._refresh_kpi_counts()

    def _on_kpi_speed(self, total_speed: float, _active: int):
        self.kpi_speed_lbl.setText(f"{format_size(total_speed)}/s")

    def _refresh_kpi_counts(self):
        tasks = self.manager.get_all_tasks()
        running = sum(1 for t in tasks if t.status in ("downloading", "waiting"))
        done = sum(1 for t in tasks if t.status == "completed")
        self.kpi_active_lbl.setText(f"{running} 个任务")
        self.kpi_done_lbl.setText(f"{done} 个文件")

    def _update_empty_state(self):
        self.empty_card.setVisible(len(self.cards) == 0)
