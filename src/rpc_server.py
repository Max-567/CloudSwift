# -*- coding: utf-8 -*-
"""
内置兼容 Aria2 JSON-RPC 2.0 的本地接收服务器。
让 LinkSwift 的「发送至 Aria2」功能零配置直接把网盘直链+UA+Referer+Cookie
推送到 CloudSwift 内置多线程高速下载器中！
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional

from .config import AppConfig
from .downloader import DownloadManager


class Aria2CompatServer:
    """轻量级 Aria2 JSON-RPC 2.0 兼容服务器（同时监听主端口 6800 与 LinkSwift/Motrix 默认端口 16800）"""

    def __init__(self, config: AppConfig, manager: DownloadManager):
        self.config = config
        self.manager = manager
        self.servers: List[ThreadingHTTPServer] = []
        self.threads: List[threading.Thread] = []
        self.port = int(config.get("rpc_port", 6800))
        self.active_ports: List[int] = []
        self.running = False

    def start(self) -> bool:
        self.port = int(self.config.get("rpc_port", 6800))
        manager = self.manager
        config = self.config

        class RpcHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                # 静默控制台日志
                pass

            def _send_cors_headers(self):
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

            def do_OPTIONS(self):
                self.send_response(200)
                self._send_cors_headers()
                self.end_headers()

            def do_GET(self):
                self.send_response(200)
                self._send_cors_headers()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                payload = {"status": "ok", "engine": "CloudSwift-Aria2-Compat", "version": "1.37.0"}
                self.wfile.write(json.dumps(payload).encode("utf-8"))

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    req = json.loads(raw.decode("utf-8"))
                except Exception:
                    self._reply_json({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
                    return

                if isinstance(req, list):
                    results = [self._handle_single(item) for item in req]
                    self._reply_json(results)
                else:
                    self._reply_json(self._handle_single(req))

            def _reply_json(self, obj: Any):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self._send_cors_headers()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _handle_single(self, req: Dict[str, Any]) -> Dict[str, Any]:
                req_id = req.get("id", "cloudswift")
                method = req.get("method", "")
                params: List[Any] = req.get("params", []) or []

                # 兼容 token:xxx 参数前缀
                if params and isinstance(params[0], str) and params[0].startswith("token:"):
                    secret = config.get("rpc_secret", "")
                    token = params[0][6:]
                    if secret and token != secret:
                        return {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": 1, "message": "Unauthorized"},
                        }
                    params = params[1:]

                if method == "aria2.getVersion":
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"version": "1.37.0", "enabledFeatures": ["HTTPS", "Async DNS"]},
                    }

                if method == "aria2.addUri":
                    uris = params[0] if len(params) >= 1 and isinstance(params[0], list) else []
                    options = params[1] if len(params) >= 2 and isinstance(params[1], dict) else {}
                    if not uris:
                        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Missing URI"}}

                    url = uris[0]
                    filename = options.get("out")
                    save_dir = options.get("dir") or config.get("download_dir")
                    headers: Dict[str, str] = {}

                    if options.get("user-agent"):
                        headers["User-Agent"] = str(options["user-agent"])
                    if options.get("referer"):
                        headers["Referer"] = str(options["referer"])

                    raw_headers = options.get("header", [])
                    if isinstance(raw_headers, str):
                        raw_headers = [raw_headers]
                    for h in raw_headers:
                        if isinstance(h, str) and ":" in h:
                            k, v = h.split(":", 1)
                            headers[k.strip()] = v.strip()

                    split_n = options.get("split") or options.get("max-connection-per-server")
                    try:
                        threads = int(split_n) if split_n else None
                    except Exception:
                        threads = None

                    gid = manager.add_task(
                        url=url,
                        filename=filename,
                        save_dir=save_dir,
                        headers=headers,
                        threads=threads,
                        source="LinkSwift",
                        auto_start=True,
                    )
                    return {"jsonrpc": "2.0", "id": req_id, "result": gid}

                if method == "aria2.getGlobalStat":
                    tasks = manager.get_all_tasks()
                    active = sum(1 for t in tasks if t.status == "downloading")
                    waiting = sum(1 for t in tasks if t.status == "waiting")
                    stopped = sum(1 for t in tasks if t.status in ("completed", "paused", "error"))
                    speed = int(sum(t.speed for t in tasks if t.status == "downloading"))
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "downloadSpeed": str(speed),
                            "uploadSpeed": "0",
                            "numActive": str(active),
                            "numWaiting": str(waiting),
                            "numStopped": str(stopped),
                        },
                    }

                if method == "system.multicall":
                    calls = params[0] if params and isinstance(params[0], list) else []
                    res_list = []
                    for c in calls:
                        sub = self._handle_single(
                            {"id": req_id, "method": c.get("methodName", ""), "params": c.get("params", [])}
                        )
                        res_list.append([sub.get("result")])
                    return {"jsonrpc": "2.0", "id": req_id, "result": res_list}

                return {"jsonrpc": "2.0", "id": req_id, "result": "OK"}

        # 同时监听配置主端口 (6800) 和 LinkSwift 默认端口 (16800)，确保 100% 零配置直连
        ports_to_try = [self.port]
        if 16800 not in ports_to_try:
            ports_to_try.append(16800)

        self.servers = []
        self.threads = []
        self.active_ports = []

        for p in ports_to_try:
            try:
                srv = ThreadingHTTPServer(("127.0.0.1", p), RpcHandler)
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                self.servers.append(srv)
                self.threads.append(th)
                self.active_ports.append(p)
            except Exception:
                continue

        self.running = len(self.servers) > 0
        return self.running

    def stop(self):
        for srv in self.servers:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        self.servers = []
        self.threads = []
        self.active_ports = []
        self.running = False
