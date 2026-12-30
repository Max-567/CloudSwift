# -*- coding: utf-8 -*-
"""
油猴 (Tampermonkey/ScriptCat) 完整兼容桥接层：
- 提供同步 GM_getValue / GM_setValue / GM_deleteValue / GM_getResourceText
- 提供异步真跨域 GM_xmlhttpRequest（自动融合内置浏览器 Cookie）
- 提供 GM_setClipboard / GM_openInTab / GM_registerMenuCommand
"""

import base64
import json
import threading
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import requests
import urllib3
from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtGui import QGuiApplication

from .config import AppConfig, get_data_dir, get_resource_dir

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class CookieJarCache:
    """实时同步 QWebEngineCookieStore 的内存 Cookie 缓存，供 GM_xmlhttpRequest 使用"""

    def __init__(self):
        self._lock = threading.Lock()
        # key: (domain, path, name) -> value
        self._cookies: Dict[tuple, str] = {}

    def on_cookie_added(self, cookie):
        domain = bytes(cookie.domain().encode("utf-8")).decode("utf-8", errors="ignore").lstrip(".").lower()
        path = cookie.path() or "/"
        name = bytes(cookie.name()).decode("utf-8", errors="ignore")
        val = bytes(cookie.value()).decode("utf-8", errors="ignore")
        with self._lock:
            self._cookies[(domain, path, name)] = val

    def on_cookie_removed(self, cookie):
        domain = bytes(cookie.domain().encode("utf-8")).decode("utf-8", errors="ignore").lstrip(".").lower()
        path = cookie.path() or "/"
        name = bytes(cookie.name()).decode("utf-8", errors="ignore")
        with self._lock:
            self._cookies.pop((domain, path, name), None)

    def get_cookie_header_for_url(self, url: str) -> str:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        req_path = parsed.path or "/"
        if not host:
            return ""
        matched: Dict[str, str] = {}
        with self._lock:
            for (domain, path, name), val in self._cookies.items():
                if (host == domain or host.endswith("." + domain)) and req_path.startswith(path):
                    matched[name] = val
        return "; ".join(f"{k}={v}" for k, v in matched.items())


class GMStore:
    """持久化 GM_getValue / GM_setValue 存储"""

    def __init__(self):
        self.path = get_data_dir() / "gm_store.json"
        self._lock = threading.Lock()
        self.data: Dict[str, Any] = {}
        self.load()

    def load(self):
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.data = loaded
            except Exception:
                self.data = {}

    def save(self):
        with self._lock:
            payload = json.dumps(self.data, ensure_ascii=False, indent=2)
        try:
            self.path.write_text(payload, encoding="utf-8")
        except Exception:
            pass

    def set_value(self, key: str, value: Any):
        with self._lock:
            self.data[key] = value
        self.save()

    def delete_value(self, key: str):
        with self._lock:
            self.data.pop(key, None)
        self.save()

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self.data)


class GMBridge(QObject):
    """通过 QWebChannel 暴露给网页 JS 的油猴桥接对象"""

    xhr_finished = Signal(str, str)  # req_id, json_response
    open_url_requested = Signal(str)
    toast_requested = Signal(str)

    def __init__(self, config: AppConfig, gm_store: GMStore, cookie_cache: CookieJarCache, parent=None):
        super().__init__(parent)
        self.config = config
        self.gm_store = gm_store
        self.cookie_cache = cookie_cache

    @Slot(str, str)
    def setValue(self, key: str, value_json: str):
        try:
            val = json.loads(value_json)
        except Exception:
            val = value_json
        self.gm_store.set_value(key, val)

    @Slot(str)
    def deleteValue(self, key: str):
        self.gm_store.delete_value(key)

    @Slot(str)
    def setClipboard(self, text: str):
        cb = QGuiApplication.clipboard()
        if cb:
            cb.setText(text)
        self.toast_requested.emit("已复制到剪贴板")

    @Slot(str)
    def openInTab(self, url: str):
        if url:
            self.open_url_requested.emit(url)

    @Slot(str, str)
    def xhrRequest(self, req_id: str, details_json: str):
        """在后台线程执行跨域 HTTP 请求并返回结果"""
        threading.Thread(
            target=self._do_xhr,
            args=(req_id, details_json),
            daemon=True,
        ).start()

    def _do_xhr(self, req_id: str, details_json: str):
        try:
            details = json.loads(details_json)
        except Exception as e:
            self._emit_xhr_error(req_id, f"Invalid details JSON: {e}")
            return

        url = details.get("url", "")
        # 避免 Windows 下 localhost 优先解析到 IPv6 ::1 导致连接内置 127.0.0.1 RPC 失败或超时
        if url.startswith("http://localhost:") or url.startswith("http://localhost/"):
            url = url.replace("http://localhost", "http://127.0.0.1", 1)
        method = (details.get("method") or "GET").upper()
        headers = dict(details.get("headers") or {})
        data = details.get("data")
        timeout = float(details.get("timeout") or 30000) / 1000.0
        timeout = max(5.0, min(120.0, timeout))
        anonymous = bool(details.get("anonymous", False))
        response_type = (details.get("responseType") or "").lower()

        if not any(k.lower() == "user-agent" for k in headers):
            headers["User-Agent"] = self.config.get("default_user_agent")

        # 若非匿名请求且未显式覆盖 Cookie，则自动附带浏览器当前域名的 Cookie
        if not anonymous:
            cookie_hdr = self.cookie_cache.get_cookie_header_for_url(url)
            explicit_cookie = details.get("cookie")
            if explicit_cookie:
                cookie_hdr = f"{cookie_hdr}; {explicit_cookie}" if cookie_hdr else explicit_cookie
            if cookie_hdr and not any(k.lower() == "cookie" for k in headers):
                headers["Cookie"] = cookie_hdr

        session = requests.Session()
        session.verify = False
        try:
            req_kwargs: Dict[str, Any] = {
                "method": method,
                "url": url,
                "headers": headers,
                "timeout": timeout,
                "allow_redirects": True,
            }
            if data is not None:
                if isinstance(data, str):
                    req_kwargs["data"] = data.encode("utf-8")
                else:
                    req_kwargs["data"] = data

            resp = session.request(**req_kwargs)
            resp_headers_str = "\r\n".join(f"{k}: {v}" for k, v in resp.headers.items())

            payload: Dict[str, Any] = {
                "ok": True,
                "status": resp.status_code,
                "statusText": resp.reason or "",
                "finalUrl": resp.url,
                "responseHeaders": resp_headers_str,
                "readyState": 4,
            }

            if response_type in ("arraybuffer", "blob"):
                payload["responseBase64"] = base64.b64encode(resp.content).decode("ascii")
                payload["responseText"] = ""
            else:
                # 自动按 UTF-8 / apparent_encoding 解码
                resp.encoding = resp.encoding or "utf-8"
                payload["responseText"] = resp.text

            self.xhr_finished.emit(req_id, json.dumps(payload, ensure_ascii=False))
        except requests.Timeout:
            self._emit_xhr_error(req_id, "Request timed out", is_timeout=True)
        except Exception as e:
            self._emit_xhr_error(req_id, str(e))
        finally:
            session.close()

    def _emit_xhr_error(self, req_id: str, msg: str, is_timeout: bool = False):
        payload = {
            "ok": False,
            "timeout": is_timeout,
            "error": msg,
            "status": 0,
            "statusText": msg,
            "responseText": "",
            "responseHeaders": "",
        }
        self.xhr_finished.emit(req_id, json.dumps(payload, ensure_ascii=False))


def build_gm_store_preload_js(gm_store: GMStore, rpc_port: int = 6800) -> str:
    """每次页面加载实时生成最新 GM 存储快照，确保 GM_setValue 后刷新页面 100% 立即生效"""
    store_snapshot = gm_store.snapshot()
    if "setting_rpc_domain" not in store_snapshot:
        store_snapshot["setting_rpc_domain"] = "http://127.0.0.1"
    if "setting_rpc_port" not in store_snapshot:
        store_snapshot["setting_rpc_port"] = str(rpc_port)
    # LinkSwift 1.1.3 新版 Aria2 配置使用 setting_aria2_rpc 数组，默认端口为 16800，自动对齐到内置服务端口
    if "setting_aria2_rpc" not in store_snapshot:
        store_snapshot["setting_aria2_rpc"] = [
            {
                "domain": "http://127.0.0.1",
                "port": str(rpc_port),
                "path": "/jsonrpc",
                "token": "",
                "dir": "",
                "default": True,
            }
        ]
    init_cfg = store_snapshot.get("setting_init")
    if not isinstance(init_cfg, dict):
        store_snapshot["setting_init"] = {"version": "1.1.3", "init": True}
    elif not init_cfg.get("version"):
        init_cfg = dict(init_cfg)
        init_cfg["version"] = "1.1.3"
        store_snapshot["setting_init"] = init_cfg
    store_json = json.dumps(store_snapshot, ensure_ascii=False)
    return f"window.__CS_GM_STORE__ = {store_json};\n"


def build_linkswift_bundle_js(gm_store: GMStore, rpc_port: int = 6800) -> str:
    """
    组装离线 LinkSwift 注入包：
    1. 加载离线 vendor（jQuery、SweetAlert2、md5、sha256）
    2. 挂载 GM_* 完整兼容 API 与 QWebChannel 通信（动态读取 window.__CS_GM_STORE__）
    3. 注入 LinkSwift 1.1.3 主代码
    """
    res_dir = get_resource_dir()
    vendor_dir = res_dir / "vendor"

    def read_text(p):
        try:
            return p.read_text(encoding="utf-8")
        except Exception:
            return ""

    jquery_js = read_text(vendor_dir / "jquery.min.js")
    swal_js = read_text(vendor_dir / "sweetalert2.min.js")
    md5_js = read_text(vendor_dir / "md5.min.js")
    sha256_js = read_text(vendor_dir / "sha256.js")
    swal_light_css = read_text(vendor_dir / "swal_light.css")
    swal_dark_css = read_text(vendor_dir / "swal_dark.css")
    # 优先使用用户在线更新后的覆盖脚本，否则使用内置离线版
    override_js_path = get_data_dir() / "linkswift_override.user.js"
    if override_js_path.exists() and override_js_path.stat().st_size > 50000:
        linkswift_js = read_text(override_js_path)
    else:
        linkswift_js = read_text(res_dir / "linkswift.user.js")

    resources_json = json.dumps(
        {
            "SwalLigt": swal_light_css,
            "SwalDark": swal_dark_css,
        },
        ensure_ascii=False,
    )

    shim_js = f"""
(function() {{
  if (window.__CLOUDSWIFT_LINKSWIFT_LOADED__) return;
  window.__CLOUDSWIFT_LINKSWIFT_LOADED__ = true;

  const __gmStore = window.__CS_GM_STORE__ || {{}};
  const __gmResources = {resources_json};
  const __pendingXhr = new Map();
  let __xhrSeq = 0;
  let __bridge = null;
  const __bridgeQueue = [];

  function __withBridge(fn) {{
    if (__bridge) {{
      fn(__bridge);
    }} else {{
      __bridgeQueue.push(fn);
    }}
  }}

  function __initChannel() {{
    if (typeof QWebChannel === 'undefined' || typeof qt === 'undefined' || !qt.webChannelTransport) {{
      setTimeout(__initChannel, 50);
      return;
    }}
    new QWebChannel(qt.webChannelTransport, function(channel) {{
      __bridge = channel.objects.gmBridge;
      if (__bridge && __bridge.xhr_finished) {{
        __bridge.xhr_finished.connect(function(reqId, respJson) {{
          const cb = __pendingXhr.get(reqId);
          if (!cb) return;
          __pendingXhr.delete(reqId);
          try {{
            const r = JSON.parse(respJson);
            let finalResp = r.responseText;
            if ((cb.responseType === 'json') && r.responseText) {{
              try {{ finalResp = JSON.parse(r.responseText); }} catch(e) {{}}
            }}
            const evt = {{
              status: r.status || 0,
              statusText: r.statusText || '',
              finalUrl: r.finalUrl || cb.url,
              responseHeaders: r.responseHeaders || '',
              responseText: r.responseText || '',
              response: finalResp,
              readyState: 4,
              context: cb.context
            }};
            if (r.ok) {{
              if (typeof cb.onload === 'function') cb.onload(evt);
              if (typeof cb.onreadystatechange === 'function') cb.onreadystatechange(evt);
            }} else if (r.timeout) {{
              if (typeof cb.ontimeout === 'function') cb.ontimeout(evt);
            }} else {{
              if (typeof cb.onerror === 'function') cb.onerror(evt);
            }}
          }} catch (err) {{
            if (typeof cb.onerror === 'function') cb.onerror({{ status: 0, error: String(err) }});
          }}
        }});
      }}
      while (__bridgeQueue.length > 0) {{
        const task = __bridgeQueue.shift();
        try {{ task(__bridge); }} catch(e) {{}}
      }}
    }});
  }}
  __initChannel();

  // 挂载 GM_* API 到闭包与全局
  window.unsafeWindow = window;
  window.GM_info = {{
    scriptHandler: 'CloudSwift',
    version: '1.0.0',
    script: {{
      name: 'LinkSwift',
      author: 'Hmjz100、油小猴',
      version: '1.1.3',
      icon: ''
    }}
  }};

  window.GM_getValue = function(key, defaultValue) {{
    return Object.prototype.hasOwnProperty.call(__gmStore, key) ? __gmStore[key] : defaultValue;
  }};

  window.GM_setValue = function(key, value) {{
    __gmStore[key] = value;
    __withBridge(function(b) {{
      try {{ b.setValue(String(key), JSON.stringify(value)); }} catch(e) {{}}
    }});
  }};

  window.GM_deleteValue = function(key) {{
    delete __gmStore[key];
    __withBridge(function(b) {{
      try {{ b.deleteValue(String(key)); }} catch(e) {{}}
    }});
  }};

  window.GM_getResourceText = function(name) {{
    return __gmResources[name] || '';
  }};

  window.GM_setClipboard = function(text) {{
    __withBridge(function(b) {{
      try {{ b.setClipboard(String(text)); }} catch(e) {{}}
    }});
  }};

  window.GM_openInTab = function(url) {{
    __withBridge(function(b) {{
      try {{ b.openInTab(String(url)); }} catch(e) {{}}
    }});
    return {{ close: function() {{}} }};
  }};

  window.GM_registerMenuCommand = function(name, fn) {{
    window.__CS_MENU_COMMANDS__ = window.__CS_MENU_COMMANDS__ || [];
    window.__CS_MENU_COMMANDS__.push({{ name: name, fn: fn }});
    return window.__CS_MENU_COMMANDS__.length;
  }};

  window.GM_xmlhttpRequest = function(details) {{
    const reqId = 'xhr_' + (++__xhrSeq) + '_' + Date.now();
    __pendingXhr.set(reqId, {{
      url: details.url,
      responseType: (details.responseType || '').toLowerCase(),
      context: details.context,
      onload: details.onload,
      onerror: details.onerror,
      ontimeout: details.ontimeout,
      onreadystatechange: details.onreadystatechange
    }});
    const payload = {{
      url: details.url,
      method: details.method || 'GET',
      headers: details.headers || {{}},
      data: (typeof details.data === 'string' || details.data == null) ? details.data : String(details.data),
      timeout: details.timeout || 30000,
      anonymous: !!details.anonymous,
      cookie: details.cookie || '',
      responseType: details.responseType || ''
    }};
    __withBridge(function(b) {{
      try {{ b.xhrRequest(reqId, JSON.stringify(payload)); }} catch(e) {{
        if (typeof details.onerror === 'function') details.onerror({{ status: 0, error: String(e) }});
      }}
    }});
    return {{ abort: function() {{ __pendingXhr.delete(reqId); }} }};
  }};

  // 在隔离作用域中加载依赖库并运行 LinkSwift，避免污染宿主网盘页面的 jQuery
  (function() {{
    const __origJQuery = window.jQuery;
    const __origDollar = window.$;
    try {{
      {jquery_js}
    }} catch(e) {{ console.error('[CloudSwift] jQuery load error:', e); }}
    const __csJQuery = window.jQuery;
    if (__origJQuery !== undefined) window.jQuery = __origJQuery;
    if (__origDollar !== undefined) window.$ = __origDollar;

    try {{
      {swal_js}
    }} catch(e) {{ console.error('[CloudSwift] Swal load error:', e); }}
    try {{
      {md5_js}
    }} catch(e) {{ console.error('[CloudSwift] md5 load error:', e); }}
    try {{
      {sha256_js}
    }} catch(e) {{ console.error('[CloudSwift] sha256 load error:', e); }}

    const $ = __csJQuery;
    const jQuery = __csJQuery;
    const GM_info = window.GM_info;
    const GM_getValue = window.GM_getValue;
    const GM_setValue = window.GM_setValue;
    const GM_deleteValue = window.GM_deleteValue;
    const GM_getResourceText = window.GM_getResourceText;
    const GM_setClipboard = window.GM_setClipboard;
    const GM_openInTab = window.GM_openInTab;
    const GM_registerMenuCommand = window.GM_registerMenuCommand;
    const GM_xmlhttpRequest = window.GM_xmlhttpRequest;
    const unsafeWindow = window;

    try {{
      {linkswift_js}
      console.log('[CloudSwift] LinkSwift 1.1.3 注入成功');
    }} catch(e) {{
      console.error('[CloudSwift] LinkSwift 执行异常:', e);
    }}
  }})();
}})();
"""
    return shim_js
