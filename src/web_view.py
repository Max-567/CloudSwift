# -*- coding: utf-8 -*-
"""增强型网盘浏览器视图：持久化登录态、自动按域名注入 LinkSwift、自动拦截直链下载"""

from PySide6.QtCore import QFile, QIODevice, QTimer, QUrl, Signal
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineScript,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from .config import CLOUD_DRIVES, AppConfig, get_data_dir, should_inject_linkswift
from .downloader import DownloadManager
from .gm_bridge import (
    CookieJarCache,
    GMBridge,
    GMStore,
    build_gm_store_preload_js,
    build_linkswift_bundle_js,
)


def _read_qwebchannel_js() -> str:
    """读取 Qt 内置的 qwebchannel.js 源码"""
    f = QFile(":/qtwebchannel/qwebchannel.js")
    if f.open(QIODevice.OpenModeFlag.ReadOnly):
        data = bytes(f.readAll()).decode("utf-8", errors="ignore")
        f.close()
        return data
    return ""


class CloudWebPage(QWebEnginePage):
    """自定义 WebPage：支持新窗口在当前页打开或通知主窗口"""

    new_url_requested = Signal(QUrl)

    def __init__(self, profile: QWebEngineProfile, parent=None):
        super().__init__(profile, parent)

    def createWindow(self, _type):
        # 拦截 target="_blank" 弹窗，转到主视图加载，避免丢失登录上下文
        temp_page = QWebEnginePage(self.profile(), self)

        def _on_url(url: QUrl):
            if url.isValid() and url.scheme() in ("http", "https"):
                self.new_url_requested.emit(url)
            temp_page.deleteLater()

        temp_page.urlChanged.connect(_on_url)
        return temp_page


class CloudWebEngineManager:
    """管理共享的持久化 WebProfile（八大网盘共用，登录一次永久保留）"""

    def __init__(self, config: AppConfig, download_manager: DownloadManager):
        self.config = config
        self.download_manager = download_manager
        self.gm_store = GMStore()
        self.cookie_cache = CookieJarCache()

        storage_dir = get_data_dir() / "web_profile"
        storage_dir.mkdir(parents=True, exist_ok=True)

        self.profile = QWebEngineProfile("CloudSwiftProfile")
        self.profile.setPersistentStoragePath(str(storage_dir))
        self.profile.setCachePath(str(storage_dir / "cache"))
        self.profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        self.profile.setHttpUserAgent(self.config.get("default_user_agent"))

        # 监听 Cookie 变化，实时同步给 GM_xmlhttpRequest 与单网盘独立清理使用
        self._raw_cookies = []
        cookie_store = self.profile.cookieStore()
        cookie_store.cookieAdded.connect(self._on_cookie_added)
        cookie_store.cookieRemoved.connect(self._on_cookie_removed)
        cookie_store.loadAllCookies()

        # 拦截浏览器默认下载请求 -> 转入 CloudSwift 内置多线程高速下载器
        self.profile.downloadRequested.connect(self._on_download_requested)

        self._qwebchannel_js = _read_qwebchannel_js()
        self._cached_linkswift_js = ""

    def _on_cookie_added(self, cookie):
        self.cookie_cache.on_cookie_added(cookie)
        self._raw_cookies.append(cookie)

    def _on_cookie_removed(self, cookie):
        self.cookie_cache.on_cookie_removed(cookie)

    def clear_cookies_for_drive(self, drive_id: str) -> int:
        """按网盘域名精确删除 Cookie，绝不误删其他网盘的登录状态"""
        target_domains = []
        for d in CLOUD_DRIVES:
            if d["id"] == drive_id:
                target_domains = d.get("domains", [])
                break
        if not target_domains:
            return 0
        store = self.profile.cookieStore()
        removed = 0
        kept = []
        for ck in self._raw_cookies:
            dom = ck.domain().lstrip(".").lower()
            if any(dom == td or dom.endswith("." + td) for td in target_domains):
                store.deleteCookie(ck)
                removed += 1
            else:
                kept.append(ck)
        self._raw_cookies = kept
        return removed

    def get_linkswift_js(self, force_rebuild: bool = False) -> str:
        rpc_port = int(self.config.get("rpc_port", 6800))
        if not self._cached_linkswift_js or force_rebuild:
            self._cached_linkswift_js = build_linkswift_bundle_js(self.gm_store, rpc_port=rpc_port)
        # 每次注入前动态拼接最新的 GM_store 快照，确保点亮/改配置刷新页面后立即生效
        return build_gm_store_preload_js(self.gm_store, rpc_port=rpc_port) + self._cached_linkswift_js

    def _on_download_requested(self, download_item):
        url = download_item.url().toString()
        suggested = download_item.downloadFileName()
        if self.config.get("intercept_browser_downloads", True) and url.startswith(("http://", "https://")):
            # 取消 Chromium 单线程下载，无缝转入 CloudSwift 16 线程高速引擎
            download_item.cancel()
            headers = {}
            cookie_hdr = self.cookie_cache.get_cookie_header_for_url(url)
            if cookie_hdr:
                headers["Cookie"] = cookie_hdr
            self.download_manager.add_task(
                url=url,
                filename=suggested,
                headers=headers,
                source="浏览器拦截",
                auto_start=True,
            )
        else:
            download_item.setDownloadDirectory(self.config.get("download_dir"))
            download_item.accept()


class CloudDriveView(QWebEngineView):
    """单个网盘对应的增强浏览器控件"""

    toast_message = Signal(str)
    linkswift_status_changed = Signal(bool)

    def __init__(self, engine_mgr: CloudWebEngineManager, initial_url: str, parent=None):
        super().__init__(parent)
        self.engine_mgr = engine_mgr
        self.initial_url = initial_url
        self._loaded_once = False

        self.cloud_page = CloudWebPage(engine_mgr.profile, self)
        self.setPage(self.cloud_page)

        # 启用现代网页特性
        s = self.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.AllowRunningInsecureContent, True)

        # 绑定 QWebChannel 与油猴桥接器
        self.gm_bridge = GMBridge(
            engine_mgr.config,
            engine_mgr.gm_store,
            engine_mgr.cookie_cache,
            self,
        )
        self.gm_bridge.toast_requested.connect(self.toast_message.emit)
        self.gm_bridge.open_url_requested.connect(lambda u: self.setUrl(QUrl(u)))

        self.channel = QWebChannel(self.cloud_page)
        self.channel.registerObject("gmBridge", self.gm_bridge)
        self.cloud_page.setWebChannel(self.channel)

        # 预注入 qwebchannel.js（DocumentCreation 阶段）
        if engine_mgr._qwebchannel_js:
            qwc_script = QWebEngineScript()
            qwc_script.setName("qwebchannel_core")
            qwc_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            qwc_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            qwc_script.setRunsOnSubFrames(False)
            qwc_script.setSourceCode(engine_mgr._qwebchannel_js)
            self.cloud_page.scripts().insert(qwc_script)

        self.cloud_page.new_url_requested.connect(self.setUrl)
        self.loadFinished.connect(self._on_load_finished)
        self.urlChanged.connect(self._on_url_changed)

        self._spa_timer = QTimer(self)
        self._spa_timer.setSingleShot(True)
        self._spa_timer.setInterval(800)
        self._spa_timer.timeout.connect(self._try_inject_current_page)

    def ensure_loaded(self):
        if not self._loaded_once:
            self._loaded_once = True
            self.setUrl(QUrl(self.initial_url))

    def _on_url_changed(self, _url: QUrl):
        # 兼容现代网盘 SPA 路由跳转（如从登录页跳转到网盘主页）
        self._spa_timer.start()

    def _on_load_finished(self, ok: bool):
        if not ok:
            return
        self._try_inject_current_page()

    def _try_inject_current_page(self):
        host = self.url().host()
        if self.engine_mgr.config.get("enable_linkswift", True) and should_inject_linkswift(host):
            js_code = self.engine_mgr.get_linkswift_js()
            self.cloud_page.runJavaScript(js_code)
            self.linkswift_status_changed.emit(True)
        else:
            self.linkswift_status_changed.emit(False)

    def force_inject_linkswift(self):
        """手动重新注入 LinkSwift 脚本"""
        js_code = self.engine_mgr.get_linkswift_js(force_rebuild=True)
        self.cloud_page.runJavaScript("window.__CLOUDSWIFT_LINKSWIFT_LOADED__ = false;")
        self.cloud_page.runJavaScript(js_code)
        self.linkswift_status_changed.emit(True)
        self.toast_message.emit("已重新加载 LinkSwift 直链助手")
