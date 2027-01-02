# -*- coding: utf-8 -*-
"""🤖 Hugging Face AI 模型专下模块（支持国内 hf-mirror.com 镜像 + GGUF 筛选 + HyperEngine 多通道拉取）"""

import re
import threading
from pathlib import Path
from typing import Dict, List

import requests
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .config import AppConfig
from .downloader import DownloadManager, format_size


class HuggingFacePanel(QWidget):
    """Hugging Face AI 模型高速下载面板"""

    toast_message = Signal(str)
    jump_to_downloads = Signal()
    _files_loaded = Signal(str, list)
    _load_error = Signal(str)

    def __init__(self, config: AppConfig, download_manager: DownloadManager, parent=None):
        super().__init__(parent)
        self.config = config
        self.manager = download_manager
        self._current_repo = ""
        self._current_files: List[Dict] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 20)
        layout.setSpacing(14)

        title = QLabel("🤖 Hugging Face AI 模型高速下载")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #F8FAFC;")
        sub = QLabel("支持国内 hf-mirror.com 满速镜像 · 自动筛选 GGUF / Safetensors 权重 · 推送至 HyperEngine 多通道并发下载")
        sub.setStyleSheet("font-size: 12px; color: #94A3B8;")
        layout.addWidget(title)
        layout.addWidget(sub)

        # 查询卡片
        card = QFrame()
        card.setObjectName("TaskCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(10)

        row1 = QHBoxLayout()
        self.repo_edit = QLineEdit()
        self.repo_edit.setPlaceholderText("输入模型仓库名或完整链接，如：Qwen/Qwen2.5-7B-Instruct-GGUF 或 deepseek-ai/DeepSeek-R1")
        self.repo_edit.setFixedHeight(36)
        self.repo_edit.returnPressed.connect(self._fetch_repo_files)
        self.btn_fetch = QPushButton("🔍 获取模型文件列表")
        self.btn_fetch.setObjectName("PrimaryButton")
        self.btn_fetch.setFixedHeight(36)
        self.btn_fetch.clicked.connect(self._fetch_repo_files)
        row1.addWidget(self.repo_edit, 1)
        row1.addWidget(self.btn_fetch)
        cl.addLayout(row1)

        row2 = QHBoxLayout()
        self.chk_mirror = QCheckBox("使用国内高速镜像 (hf-mirror.com)")
        self.chk_mirror.setChecked(True)
        row2.addWidget(self.chk_mirror)

        self.chk_weights_only = QCheckBox("仅显示权重文件 (.gguf / .safetensors / .bin)")
        self.chk_weights_only.toggled.connect(self._render_file_list)
        row2.addWidget(self.chk_weights_only)

        row2.addSpacing(12)
        row2.addWidget(QLabel("HF Token (可选):"))
        self.token_edit = QLineEdit()
        self.token_edit.setPlaceholderText("下载受限 Gated 模型时填写 hf_xxx")
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setFixedWidth(220)
        row2.addWidget(self.token_edit)
        row2.addStretch()
        cl.addLayout(row2)
        layout.addWidget(card)

        # 文件列表卡片
        list_card = QFrame()
        list_card.setObjectName("TaskCard")
        ll = QVBoxLayout(list_card)
        ll.setContentsMargins(18, 14, 18, 14)
        ll.setSpacing(10)

        bar = QHBoxLayout()
        self.status_lbl = QLabel("输入模型名称并点击获取列表（例如 Qwen/Qwen2.5-3B-Instruct-GGUF）")
        self.status_lbl.setStyleSheet("color: #94A3B8; font-size: 12.5px;")
        bar.addWidget(self.status_lbl, 1)

        btn_sel_all = QPushButton("全选")
        btn_sel_all.clicked.connect(lambda: self._toggle_all(True))
        btn_sel_none = QPushButton("取消全选")
        btn_sel_none.clicked.connect(lambda: self._toggle_all(False))
        btn_dl = QPushButton("⚡ 推送选中文件到 HyperEngine 下载")
        btn_dl.setObjectName("PrimaryButton")
        btn_dl.setFixedHeight(34)
        btn_dl.clicked.connect(self._download_selected)
        bar.addWidget(btn_sel_all)
        bar.addWidget(btn_sel_none)
        bar.addWidget(btn_dl)
        ll.addLayout(bar)

        self.file_list = QListWidget()
        self.file_list.setStyleSheet(
            "QListWidget { background: #0B1120; border: 1px solid rgba(148,163,184,0.16); border-radius: 8px; padding: 6px; }"
            "QListWidget::item { padding: 6px 8px; border-radius: 6px; }"
            "QListWidget::item:hover { background: rgba(37,99,235,0.18); }"
        )
        ll.addWidget(self.file_list, 1)
        layout.addWidget(list_card, 1)

        self._files_loaded.connect(self._on_files_loaded)
        self._load_error.connect(self._on_load_error)

    def _normalize_repo_id(self, raw: str) -> str:
        raw = raw.strip()
        m = re.search(r"(?:huggingface\.co|hf-mirror\.com)/([^/\s]+/[^/\s?#]+)", raw)
        if m:
            return m.group(1)
        return raw.strip("/")

    def _base_host(self) -> str:
        return "https://hf-mirror.com" if self.chk_mirror.isChecked() else "https://huggingface.co"

    def _fetch_repo_files(self):
        repo_id = self._normalize_repo_id(self.repo_edit.text())
        if "/" not in repo_id:
            QMessageBox.warning(self, "格式提示", "请输入标准的模型仓库名，例如：Qwen/Qwen2.5-7B-Instruct-GGUF")
            return
        self.btn_fetch.setEnabled(False)
        self.status_lbl.setText(f"正在拉取 {repo_id} 文件清单...")
        host = self._base_host()
        token = self.token_edit.text().strip()

        def _worker():
            try:
                headers = {"User-Agent": "CloudSwift/4.0"}
                if token:
                    headers["Authorization"] = f"Bearer {token}"
                api_url = f"{host}/api/models/{repo_id}/tree/main"
                resp = requests.get(api_url, headers=headers, timeout=20)
                resp.raise_for_status()
                items = resp.json()
                files = []
                for it in items:
                    if it.get("type") == "file":
                        path = it.get("path", "")
                        size = int(it.get("size") or (it.get("lfs") or {}).get("size") or 0)
                        sha256 = (it.get("lfs") or {}).get("oid", "")
                        files.append({"path": path, "size": size, "sha256": sha256})
                files.sort(key=lambda x: x["size"], reverse=True)
                self._files_loaded.emit(repo_id, files)
            except Exception as e:
                self._load_error.emit(str(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_files_loaded(self, repo_id: str, files: list):
        self.btn_fetch.setEnabled(True)
        self._current_repo = repo_id
        self._current_files = files
        self._render_file_list()
        self.status_lbl.setText(f"已加载 {repo_id} · 共 {len(files)} 个文件（勾选后点击右侧按钮高速下载）")

    def _on_load_error(self, err: str):
        self.btn_fetch.setEnabled(True)
        self.status_lbl.setText(f"拉取失败: {err[:120]}")

    def _render_file_list(self):
        self.file_list.clear()
        weights_only = self.chk_weights_only.isChecked()
        for f in self._current_files:
            p = f["path"]
            if weights_only and not p.lower().endswith((".gguf", ".safetensors", ".bin", ".onnx", ".pt")):
                continue
            sha_hint = f"  |  SHA256: {f['sha256'][:12]}..." if f["sha256"] else ""
            item = QListWidgetItem(f"{p}    [{format_size(f['size'])}]{sha_hint}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, f)
            self.file_list.addItem(item)

    def _toggle_all(self, checked: bool):
        st = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.file_list.count()):
            self.file_list.item(i).setCheckState(st)

    def _download_selected(self):
        selected = []
        for i in range(self.file_list.count()):
            it = self.file_list.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                selected.append(it.data(Qt.ItemDataRole.UserRole))
        if not selected:
            QMessageBox.information(self, "提示", "请先勾选至少一个模型文件。")
            return

        host = self._base_host()
        token = self.token_edit.text().strip()
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        safe_repo = self._current_repo.replace("/", "_")
        save_dir = str(Path(self.config.get("download_dir")) / "AI_Models" / safe_repo)
        Path(save_dir).mkdir(parents=True, exist_ok=True)

        for f in selected:
            dl_url = f"{host}/{self._current_repo}/resolve/main/{f['path']}?download=true"
            self.manager.add_task(
                url=dl_url,
                filename=Path(f["path"]).name,
                save_dir=save_dir,
                headers=headers,
                source="HF模型",
                auto_start=True,
            )

        self.toast_message.emit(f"已将 {len(selected)} 个模型文件推送至 HyperEngine 下载中心")
        self.jump_to_downloads.emit()
