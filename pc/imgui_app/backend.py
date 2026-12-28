"""In-process backend bridge to PocketDesk's desk_server & canvas_games."""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from http.server import ThreadingHTTPServer

# Ensure pc/ is importable
PC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PC_DIR not in sys.path:
    sys.path.insert(0, PC_DIR)

import desk_server  # noqa: E402
from canvas_games import CanvasGameHub  # noqa: E402


class PocketDeskBackend:
    """Owns the embedded PocketDesk telemetry, layouts, macros, canvas hub, and HTTP/UDP server."""

    def __init__(self, start_server: bool = True):
        self.macros = desk_server.MacroManager(desk_server.MACROS_PATH)
        self.layouts = desk_server.LayoutManager(desk_server.DASHBOARDS_DIR, self.macros)
        self.canvas_hub = CanvasGameHub()
        self.telemetry = desk_server.DeskTelemetry(self.macros, self.layouts)

        self.port: int = self.macros.port
        self.local_ip: str = desk_server.get_local_ip()
        self.hostname: str = socket.gethostname()
        self.is_windows: bool = desk_server.IS_WINDOWS
        self.server_running: bool = False
        self.server_error: str = ""
        self._http_server: ThreadingHTTPServer | None = None
        self._http_thread: threading.Thread | None = None

        if start_server:
            self.start_http_server()

    def start_http_server(self) -> None:
        if self.server_running:
            return
        try:
            desk_server.start_udp_discovery(self.port, self.hostname)
            handler = desk_server.make_handler(
                self.telemetry, self.macros, self.layouts, self.canvas_hub
            )
            self._http_server = ThreadingHTTPServer(("0.0.0.0", self.port), handler)
            self._http_thread = threading.Thread(
                target=self._http_server.serve_forever,
                name="PocketDeskHTTP",
                daemon=True,
            )
            self._http_thread.start()
            self.server_running = True
            self.server_error = ""
        except Exception as e:
            self.server_running = False
            self.server_error = str(e)

    def stop_http_server(self) -> None:
        srv = self._http_server
        self._http_server = None
        self.server_running = False
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass

    # --- Telemetry & Live Data ---

    def get_snapshot(self, page: int = 1, full_mode: bool = True) -> dict:
        try:
            snap = self.telemetry.get_snapshot(page=page, full_mode=full_mode)
            return snap or {}
        except Exception:
            return {}

    def get_eq_fast(self) -> dict:
        try:
            return self.telemetry.get_eq_fast()
        except Exception:
            return {"eq": [4] * 20, "peaks": [4] * 20}

    def get_canvas_frame(self, app_name: str) -> list:
        try:
            return self.canvas_hub.get_frame(app_name)
        except Exception:
            return []

    def send_canvas_input(self, app_name: str, action: str) -> bool:
        try:
            return self.canvas_hub.handle_input(app_name, action)
        except Exception:
            return False

    def set_phone_page(self, target) -> tuple[int, int]:
        """Request connected phone client(s) to switch page (1..10, '0'->10, 'next', 'prev')."""
        return self.telemetry.request_phone_page(target)

    # --- Layouts & Dashboard Files ---

    def get_layouts_payload(self) -> dict:
        return self.layouts.get_payload()

    def get_slot_files(self) -> list[str]:
        return self.layouts.slot_files

    def list_dashboard_files(self) -> list[dict]:
        out = []
        d = desk_server.DASHBOARDS_DIR
        if not os.path.isdir(d):
            return out
        for fn in sorted(os.listdir(d)):
            if not fn.lower().endswith(".json") or fn.startswith("_"):
                continue
            fp = os.path.join(d, fn)
            name = fn
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    obj = json.load(f)
                name = obj.get("name", fn)
            except Exception:
                pass
            out.append({"file": fn, "name": name})
        return out

    def read_dashboard_file(self, filename: str) -> tuple[str, dict | None]:
        fn = os.path.basename(filename)
        fp = os.path.join(desk_server.DASHBOARDS_DIR, fn)
        if not os.path.isfile(fp):
            return "", None
        raw = open(fp, "r", encoding="utf-8").read()
        try:
            return raw, json.loads(raw)
        except Exception:
            return raw, None

    def save_dashboard_file(self, filename: str, content_or_obj) -> tuple[bool, str]:
        fn = os.path.basename(str(filename).strip())
        if not fn:
            return False, "Filename cannot be empty"
        if not fn.lower().endswith(".json"):
            fn += ".json"
        try:
            if isinstance(content_or_obj, str):
                obj = json.loads(content_or_obj)
            else:
                obj = content_or_obj
            if not isinstance(obj, dict) or not isinstance(obj.get("widgets"), list):
                return False, "Dashboard JSON must contain a 'widgets' list"
            os.makedirs(desk_server.DASHBOARDS_DIR, exist_ok=True)
            fp = os.path.join(desk_server.DASHBOARDS_DIR, fn)
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(obj, f, indent=2, ensure_ascii=False)
                f.write("\n")
            self.layouts.reload(force=True)
            return True, fn
        except Exception as e:
            return False, str(e)

    # --- Macros & Slots Config ---

    def get_config(self) -> dict:
        self.macros.reload()
        with self.macros._lock:
            return json.loads(json.dumps(self.macros._data))

    def save_config(self, cfg: dict) -> tuple[bool, str]:
        try:
            with open(desk_server.MACROS_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
                f.write("\n")
            self.macros.reload(force=True)
            self.layouts.reload(force=True)
            return True, "OK"
        except Exception as e:
            return False, str(e)

    def save_slots(self, slots: list[str]) -> tuple[bool, str]:
        cfg = self.get_config()
        cfg["slots"] = [os.path.basename(s) for s in slots[:10] if s]
        return self.save_config(cfg)

    def execute_macro(self, key: str) -> tuple[bool, str, str]:
        return self.macros.execute(key)

    # --- Canvas Apps ---

    def list_canvas_apps(self) -> list[dict]:
        return self.canvas_hub.list_apps_detail()

    def get_canvas_source(self, app_name: str) -> str:
        return self.canvas_hub.get_plugin_source(app_name) or ""

    def load_canvas_plugin(
        self, app_name: str, code: str, dash_title: str = "", auto_dash: bool = True
    ) -> tuple[bool, str, str]:
        clean = self.canvas_hub.sanitize_app_name(app_name)
        ok, msg, ncmds = self.canvas_hub.load_plugin_code(clean, code, save_to_disk=True)
        if not ok:
            return False, msg, ""
        dash_file = ""
        if auto_dash:
            title = dash_title.strip() or f"PY {clean}"
            dash_obj = {
                "name": {"zh": title, "ja": title, "en": title},
                "background": "#060910",
                "canvas_stream": clean,
                "widgets": [
                    {"type": "card", "x": 12, "y": 10, "w": 456, "h": 54, "r": 12, "fill": "#101624", "border": "#233352"},
                    {"type": "text", "x": 26, "y": 44, "size": 21, "color": "#00E5FF", "bold": True, "mono": True, "text": title},
                    {"type": "text", "x": 454, "y": 44, "size": 15, "color": "#30D158", "align": "right", "bold": True, "mono": True, "text": "{time_hm}"},
                    {"type": "remote_canvas", "x": 12, "y": 74, "w": 456, "h": 720, "app": clean, "fps": 30},
                ],
            }
            existing = [d["file"] for d in self.list_dashboard_files()]
            target_fn = None
            for fn in existing:
                if fn.lower().endswith(f"_py_{clean}.json") or fn.lower() == f"py_{clean}.json":
                    target_fn = fn
                    break
            if not target_fn:
                next_num = len(existing) + 1
                target_fn = f"{next_num:02d}_py_{clean}.json"
            ok_d, saved_fn = self.save_dashboard_file(target_fn, dash_obj)
            if ok_d:
                dash_file = saved_fn
        return True, f"Loaded '{clean}' ({ncmds} cmds/frame)", dash_file

    def delete_canvas_plugin(self, app_name: str) -> tuple[bool, str]:
        return self.canvas_hub.delete_plugin(app_name)
