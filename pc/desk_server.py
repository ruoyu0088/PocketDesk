"""
KY-42C Desk — PC Telemetry Server & Macro Deck Runner
Inspired by GeekMagic (dashboard_engine.py), expanded for KY-42C's 480x854 native Android screen.

Endpoints:
  GET  /api/state?page=1  -> Full JSON telemetry + macro labels + art version
  GET  /api/art           -> Current media album cover JPEG (240x240)
  POST /api/macro         -> Execute configured PC macro {"key": "F1"}
  UDP  :5789              -> Auto-discovery responder ("KY42C_DESK_DISCOVER")
"""

import asyncio
import atexit
import collections
import ctypes
import io
import json
import math
import mmap
import os
import random
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import warnings
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

IS_WINDOWS = (sys.platform == "win32")
_PC_DIR = os.path.dirname(os.path.abspath(__file__))
if _PC_DIR not in sys.path:
    sys.path.insert(0, _PC_DIR)
from canvas_games import CanvasGameHub

try:
    import numpy as np
except Exception:
    np = None
import psutil
from PIL import Image, ImageOps

try:
    import soundcard as _soundcard
    HAS_AUDIO_FFT = (np is not None)
except Exception:
    _soundcard = None
    HAS_AUDIO_FFT = False

try:
    from local_lyrics import find_open_audio_file, load_local_lyrics, lookup_lyric_pair
    HAS_LOCAL_LYRICS = True
except Exception:
    HAS_LOCAL_LYRICS = False

try:
    if IS_WINDOWS:
        from etw_fps import EtwFpsTracker as _EtwFpsTracker
        HAS_ETW_FPS = True
    else:
        _EtwFpsTracker = None
        HAS_ETW_FPS = False
except Exception:
    _EtwFpsTracker = None
    HAS_ETW_FPS = False

try:
    from astur_client import AsturClient as _AsturClient
    HAS_ASTUR = True
except Exception:
    _AsturClient = None
    HAS_ASTUR = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MACROS_PATH = os.path.join(BASE_DIR, "macros.json")
DASHBOARDS_DIR = os.path.join(BASE_DIR, "dashboards")
WEB_UI_PATH = os.path.join(BASE_DIR, "web_ui.html")
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

DEFAULT_PORT = 5789
DISCOVER_MAGIC = b"KY42C_DESK_DISCOVER"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def format_rate(kb_per_s: float) -> str:
    if kb_per_s >= 1024.0:
        mb = kb_per_s / 1024.0
        return f"{mb:.1f} MB/s" if mb < 100 else f"{mb:.0f} MB/s"
    if kb_per_s >= 10.0:
        return f"{kb_per_s:.0f} KB/s"
    return f"{kb_per_s:.1f} KB/s"


def format_rate_short(kb_per_s: float) -> str:
    if kb_per_s >= 1024.0:
        mb = kb_per_s / 1024.0
        return f"{mb:.1f}M" if mb < 100 else f"{mb:.0f}M"
    if kb_per_s >= 10.0:
        return f"{kb_per_s:.0f}K"
    return f"{kb_per_s:.1f}K"


def fmt_mmss(sec: float) -> str:
    s = max(0, int(sec))
    return f"{s // 60:02d}:{s % 60:02d}"


def fmt_uptime(sec: float) -> str:
    s = max(0, int(sec))
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    if d > 0:
        return f"{d}d {h}h {m}m"
    return f"{h}h {m}m"


def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


# ---------------------------------------------------------------------------
# Direct NVML GPU Reader & RTSS FPS Reader (zero-subprocess, ~0% CPU)
# ---------------------------------------------------------------------------

class _NvmlUtil(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("mem", ctypes.c_uint)]


class _NvmlMem(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class _NvmlReader:
    def __init__(self):
        self._nv = None
        self._handle = ctypes.c_void_p()
        self.gpu_name = "GPU"
        self.available = False
        try:
            nv = ctypes.WinDLL("nvml.dll") if IS_WINDOWS else ctypes.CDLL("libnvidia-ml.so.1")
            if nv.nvmlInit_v2() == 0 and nv.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self._handle)) == 0:
                buf = ctypes.create_string_buffer(64)
                if nv.nvmlDeviceGetName(self._handle, buf, 64) == 0:
                    self.gpu_name = (
                        buf.value.decode("utf-8", errors="ignore")
                        .replace("NVIDIA GeForce ", "")
                        .replace(" Laptop GPU", "")[:22]
                    )
                self._nv = nv
                self.available = True
        except Exception:
            self._nv = None

    def read(self) -> dict:
        if not self._nv:
            return {
                "gpu_ok": False, "gpu_name": self.gpu_name, "gpu_pct": 0.0,
                "gpu_temp": 0.0, "vram_used": 0.0, "vram_total": 8.0,
                "vram_pct": 0.0, "gpu_clock": 0, "gpu_power": 0.0,
            }
        u = _NvmlUtil()
        m = _NvmlMem()
        t = ctypes.c_uint(0)
        clk = ctypes.c_uint(0)
        pwr = ctypes.c_uint(0)
        try:
            self._nv.nvmlDeviceGetUtilizationRates(self._handle, ctypes.byref(u))
            self._nv.nvmlDeviceGetTemperature(self._handle, 0, ctypes.byref(t))
            self._nv.nvmlDeviceGetMemoryInfo(self._handle, ctypes.byref(m))
            try:
                self._nv.nvmlDeviceGetClockInfo(self._handle, 0, ctypes.byref(clk))
            except Exception:
                clk.value = 0
            try:
                self._nv.nvmlDeviceGetPowerUsage(self._handle, ctypes.byref(pwr))
            except Exception:
                pwr.value = 0
            v_u = m.used / (1024.0 ** 3)
            v_t = max(0.1, m.total / (1024.0 ** 3))
            return {
                "gpu_ok": True,
                "gpu_name": self.gpu_name,
                "gpu_pct": float(u.gpu),
                "gpu_temp": float(t.value),
                "vram_used": round(v_u, 2),
                "vram_total": round(v_t, 1),
                "vram_pct": round(min(100.0, (v_u / v_t) * 100.0), 1),
                "gpu_clock": int(clk.value),
                "gpu_power": round(pwr.value / 1000.0, 1),
            }
        except Exception:
            return {
                "gpu_ok": False, "gpu_name": self.gpu_name, "gpu_pct": 0.0,
                "gpu_temp": 0.0, "vram_used": 0.0, "vram_total": 8.0,
                "vram_pct": 0.0, "gpu_clock": 0, "gpu_power": 0.0,
            }


def read_rtss_fps() -> float | None:
    if not IS_WINDOWS:
        return None
    try:
        mm = mmap.mmap(-1, 4096, tagname="RTSSSharedMemoryV2", access=mmap.ACCESS_READ)
        try:
            sig, ver, app_sz, app_off, app_cnt = struct.unpack_from("<4sIIII", mm, 0)
            if sig != b"SSRT" or app_cnt == 0 or app_sz < 280:
                return None
            for i in range(min(app_cnt, 12)):
                off = app_off + i * app_sz
                if off + 280 > 4096:
                    break
                pid = struct.unpack_from("<I", mm, off)[0]
                if pid == 0:
                    continue
                t0, t1, frames, frame_time = struct.unpack_from("<IIII", mm, off + 268)
                if frame_time > 0:
                    fps = 1000000.0 / frame_time
                    if 1.0 <= fps <= 999.0:
                        return fps
                elif t1 > t0 and frames > 0:
                    fps = frames * 1000.0 / (t1 - t0)
                    if 1.0 <= fps <= 999.0:
                        return fps
            return None
        finally:
            mm.close()
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Windows GSMTC Media Session + 20-Band WASAPI Loopback FFT Spectrum
# ---------------------------------------------------------------------------

async def query_gsmtc_async(last_track_key: tuple[str, str] | None = None) -> dict | None:
    try:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as SM,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as PS,
        )
        mgr = await SM.request_async()
        sess = mgr.get_current_session()
        if sess is None:
            return None
        info = await sess.try_get_media_properties_async()
        pb = sess.get_playback_info()
        tl = sess.get_timeline_properties()
        status = pb.playback_status if pb else None
        if status == PS.PLAYING:
            st_str = "PLAYING"
        elif status == PS.PAUSED:
            st_str = "PAUSED"
        else:
            st_str = "IDLE"
        pos_s = tl.position.total_seconds() if (tl and tl.position) else 0.0
        dur_s = tl.end_time.total_seconds() if (tl and tl.end_time) else 0.0
        title = (info.title or "").strip() if info else ""
        artist = (info.artist or "").strip() if info else ""
        album = (info.album_title or "").strip() if info else ""

        art_changed = (title, artist) != last_track_key
        art_jpg = None
        if art_changed and info and info.thumbnail:
            try:
                from winrt.windows.storage.streams import DataReader
                stream = await info.thumbnail.open_read_async()
                sz = int(stream.size)
                if 0 < sz <= 8 * 1024 * 1024:
                    reader = DataReader(stream.get_input_stream_at(0))
                    await reader.load_async(sz)
                    buf = bytearray(sz)
                    reader.read_bytes(buf)
                    im = Image.open(io.BytesIO(buf)).convert("RGB")
                    im = ImageOps.fit(im, (240, 240), method=Image.Resampling.BILINEAR)
                    out = io.BytesIO()
                    im.save(out, format="JPEG", quality=84)
                    art_jpg = out.getvalue()
            except Exception:
                art_jpg = None

        return {
            "title": title,
            "artist": artist,
            "album": album,
            "app_id": (sess.source_app_user_model_id or ""),
            "state": st_str,
            "pos_s": pos_s,
            "dur_s": dur_s,
            "art_changed": art_changed,
            "art_jpg": art_jpg,
        }
    except Exception:
        return None


class _AudioFFTAnalyzer:
    def __init__(self, n_bands: int = 20, sr: int = 44100, block: int = 1024):
        self.n_bands = n_bands
        self.sr = sr
        self.block = block
        self._lock = threading.Lock()
        self._active = False
        self._bars = [0] * n_bands
        self._peaks = [0] * n_bands
        self._peak_ema = 8.0
        self._win = None
        self._bins = []
        self._tilt = None
        if np is not None:
            self._win = np.hanning(block).astype(np.float32)
            freqs = np.fft.rfftfreq(block, d=1.0 / sr)
            edges = np.geomspace(45.0, 14000.0, n_bands + 1)
            for i in range(n_bands):
                lo = int(np.searchsorted(freqs, edges[i]))
                hi = int(np.searchsorted(freqs, edges[i + 1]))
                if hi <= lo:
                    hi = lo + 1
                self._bins.append((lo, min(hi, len(freqs))))
            self._tilt = np.linspace(0.85, 2.2, n_bands, dtype=np.float32)
        self._started = False

    def set_active(self, active: bool):
        self._active = active
        if active and not self._started and HAS_AUDIO_FFT:
            self._started = True
            threading.Thread(target=self._loop, daemon=True).start()

    def get_bars_and_peaks(self) -> tuple[list[int], list[int]]:
        with self._lock:
            return list(self._bars), list(self._peaks)

    def _loop(self):
        warnings.filterwarnings("ignore")
        smooth = np.zeros(self.n_bands, dtype=np.float32)
        peaks = np.zeros(self.n_bands, dtype=np.float32)
        hold = np.zeros(self.n_bands, dtype=np.int32)
        while True:
            if not self._active:
                smooth.fill(0.0)
                peaks.fill(0.0)
                hold.fill(0)
                with self._lock:
                    self._bars = [0] * self.n_bands
                    self._peaks = [0] * self.n_bands
                time.sleep(0.3)
                continue
            try:
                spk = _soundcard.default_speaker()
                mic = _soundcard.get_microphone(id=str(spk.name), include_loopback=True)
                with mic.recorder(samplerate=self.sr, channels=1, blocksize=self.block) as rec:
                    while self._active:
                        data = rec.record(numframes=self.block)
                        if data.size < self.block:
                            continue
                        mono = data[:, 0].astype(np.float32, copy=False)
                        rms = float(np.sqrt(np.mean(mono * mono)))
                        if rms < 0.0015:
                            smooth *= 0.65
                            peaks = np.maximum(0.0, peaks - 3.0)
                            with self._lock:
                                self._bars = [int(v) for v in smooth]
                                self._peaks = [int(v) for v in peaks]
                            continue
                        spec = np.abs(np.fft.rfft(mono * self._win))
                        raw = np.empty(self.n_bands, dtype=np.float32)
                        for i, (lo, hi) in enumerate(self._bins):
                            raw[i] = float(np.max(spec[lo:hi])) * self._tilt[i]
                        log_v = np.log1p(raw * 1.8)
                        cur_max = float(np.max(log_v))
                        self._peak_ema = max(1.5, 0.96 * self._peak_ema + 0.04 * max(cur_max, 1.5))
                        norm = np.clip((log_v / self._peak_ema) * 96.0, 0.0, 100.0)
                        smooth = np.where(norm > smooth, 0.68 * norm + 0.32 * smooth, 0.35 * norm + 0.65 * smooth)
                        # Gravity peak-hold (smooth Hi-Fi VU meter feel at 43Hz)
                        for i in range(self.n_bands):
                            if smooth[i] >= peaks[i]:
                                peaks[i] = smooth[i]
                                hold[i] = 10
                            elif hold[i] > 0:
                                hold[i] -= 1
                            else:
                                peaks[i] = max(smooth[i], peaks[i] - 1.1)
                        with self._lock:
                            self._bars = [int(v) for v in smooth]
                            self._peaks = [int(v) for v in peaks]
            except Exception:
                time.sleep(1.0)


# ---------------------------------------------------------------------------
# Macro Manager (Hot-reloading macros.json + Windows Action Executor)
# ---------------------------------------------------------------------------

VK_MAP = {
    "win": 0x5B, "lwin": 0x5B, "ctrl": 0x11, "shift": 0x10, "alt": 0x12,
    "esc": 0x1B, "tab": 0x09, "enter": 0x0D, "space": 0x20,
    "play_pause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2,
    "vol_up": 0xAF, "vol_down": 0xAE, "mute": 0xAD,
    "prtsc": 0x2C, "del": 0x2E, "f1": 0x70, "f2": 0x71, "f3": 0x72,
    "f4": 0x73, "f5": 0x74, "f11": 0x7A, "f12": 0x7B,
}
for _c in "abcdefghijklmnopqrstuvwxyz0123456789":
    VK_MAP[_c] = ord(_c.upper())

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002


def _send_vk_tap(vk: int, extended: bool = False):
    user32 = ctypes.windll.user32
    flags = KEYEVENTF_EXTENDEDKEY if extended else 0
    user32.keybd_event(vk, 0, flags, 0)
    time.sleep(0.025)
    user32.keybd_event(vk, 0, flags | KEYEVENTF_KEYUP, 0)


async def _gsmtc_media_cmd_async(action: str) -> bool:
    try:
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as SM
        mgr = await SM.request_async()
        sess = mgr.get_current_session()
        if sess is None:
            return False
        if action == "play_pause":
            return bool(await sess.try_toggle_play_pause_async())
        if action == "next":
            return bool(await sess.try_skip_next_async())
        if action == "prev":
            return bool(await sess.try_skip_previous_async())
        if action == "stop":
            return bool(await sess.try_stop_async())
        return False
    except Exception:
        return False


def _send_media_action(action: str) -> bool:
    act = action.lower().strip()
    if not IS_WINDOWS:
        if act == "vol_up":
            subprocess.Popen(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+5%"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        if act == "vol_down":
            subprocess.Popen(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        if act == "mute":
            subprocess.Popen(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        xkey = {"play_pause": "XF86AudioPlay", "next": "XF86AudioNext", "prev": "XF86AudioPrev", "stop": "XF86AudioStop"}.get(act)
        if xkey:
            subprocess.Popen(["xdotool", "key", xkey], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        return False
    if act in ("play_pause", "next", "prev", "stop"):
        try:
            ok = asyncio.run(_gsmtc_media_cmd_async(act))
            if ok:
                return True
        except Exception:
            pass
    vk = VK_MAP.get(act)
    if not vk:
        return False
    _send_vk_tap(vk, extended=True)
    return True


def _send_hotkey(combo: str):
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not IS_WINDOWS:
        if combo.strip().lower() == "win+l":
            subprocess.Popen(["loginctl", "lock-session"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        xmap = {"win": "Super_L", "ctrl": "Control_L", "shift": "Shift_L", "alt": "Alt_L", "esc": "Escape", "enter": "Return", "tab": "Tab", "space": "space"}
        xparts = [xmap.get(p, p) for p in parts]
        if xparts:
            subprocess.Popen(["xdotool", "key", "+".join(xparts)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    if combo.strip().lower() == "win+l":
        ctypes.windll.user32.LockWorkStation()
        return
    vks = [VK_MAP[p] for p in parts if p in VK_MAP]
    if not vks:
        raise ValueError(f"Unknown hotkey: {combo}")
    user32 = ctypes.windll.user32
    for vk in vks:
        user32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.015)
    for vk in reversed(vks):
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.015)


class MacroManager:
    def __init__(self, path: str):
        self.path = path
        self._mtime = 0.0
        self._data: dict = {"weather_city": "", "port": DEFAULT_PORT, "keys": {}}
        self._lock = threading.Lock()
        if not os.path.isfile(self.path):
            example = os.path.join(os.path.dirname(self.path), "macros.example.json")
            if os.path.isfile(example):
                try:
                    with open(example, "r", encoding="utf-8") as sf, open(self.path, "w", encoding="utf-8") as df:
                        df.write(sf.read())
                except Exception:
                    pass
        self.reload(force=True)

    def reload(self, force: bool = False):
        try:
            mt = os.path.getmtime(self.path)
            if not force and mt == self._mtime:
                return
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            with self._lock:
                self._data = raw
                self._mtime = mt
        except Exception:
            pass

    @property
    def weather_city(self) -> str:
        self.reload()
        with self._lock:
            return str(self._data.get("weather_city", "")).strip()

    @property
    def port(self) -> int:
        self.reload()
        with self._lock:
            return int(self._data.get("port", DEFAULT_PORT))

    @property
    def slots(self) -> list[str]:
        self.reload()
        with self._lock:
            raw = self._data.get("slots", [])
            if isinstance(raw, list):
                return [os.path.basename(str(x).strip()) for x in raw[:10] if str(x).strip()]
            return []

    def get_key_summary(self) -> dict:
        self.reload()
        with self._lock:
            keys = self._data.get("keys", {})
            out = {}
            for k, v in keys.items():
                out[k] = {
                    "label": str(v.get("label", k)),
                    "desc": str(v.get("desc", "")),
                    "color": str(v.get("color", "#00E5FF")),
                    "type": str(v.get("type", "app")),
                }
            return out

    def execute(self, key_name: str) -> tuple[bool, str, str]:
        self.reload()
        with self._lock:
            cfg = self._data.get("keys", {}).get(key_name)
        if not cfg:
            return False, key_name, f"未配置按键 {key_name}"

        label = str(cfg.get("label", key_name))
        mtype = str(cfg.get("linux_type" if not IS_WINDOWS else "type", cfg.get("type", "app"))).lower()
        target = str(cfg.get("linux_target" if not IS_WINDOWS else "target", cfg.get("target", ""))).strip()
        args = cfg.get("linux_args" if not IS_WINDOWS else "args", cfg.get("args", []))

        # Auto-translate common Windows targets when running on Linux
        if not IS_WINDOWS:
            low_t = target.lower()
            if low_t in ("wt.exe", "cmd.exe", "powershell.exe"):
                mtype, target, args = "app", "gnome-terminal", []
            elif low_t == "explorer.exe":
                mtype, target, args = "cmd", "nemo ~ || xdg-open ~", []
            elif low_t == "taskmgr.exe":
                mtype, target, args = "app", "gnome-system-monitor", []
            elif mtype == "hotkey" and low_t == "win+shift+s":
                mtype, target, args = "cmd", "gnome-screenshot -i", []

        try:
            if mtype == "media":
                if not _send_media_action(target):
                    return False, label, f"未知媒体键: {target}"
                return True, label, f"{label}"
            elif mtype == "hotkey":
                _send_hotkey(target)
                return True, label, f"{label}"
            elif mtype == "url":
                if IS_WINDOWS:
                    rc = ctypes.windll.shell32.ShellExecuteW(None, "open", target, None, None, 1)
                    if rc <= 32:
                        webbrowser.open(target)
                else:
                    try:
                        subprocess.Popen(["xdg-open", target], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    except Exception:
                        webbrowser.open(target)
                return True, label, f"已打开 {label}"
            elif mtype == "cmd":
                if IS_WINDOWS:
                    si = subprocess.STARTUPINFO()
                    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    si.wShowWindow = 1  # SW_SHOWNORMAL
                    subprocess.Popen(
                        target,
                        shell=True,
                        startupinfo=si,
                        creationflags=subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP,
                    )
                else:
                    subprocess.Popen(target, shell=True, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True, label, f"已执行 {label}"
            elif mtype == "app":
                params = " ".join(str(a) for a in args) if (args and isinstance(args, list)) else None
                if IS_WINDOWS:
                    rc = ctypes.windll.shell32.ShellExecuteW(None, "open", target, params, None, 1)
                    if rc <= 32:
                        si = subprocess.STARTUPINFO()
                        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                        si.wShowWindow = 1
                        cmd_arg = ([target] + [str(a) for a in args]) if params else target
                        subprocess.Popen(cmd_arg, shell=(params is None), startupinfo=si)
                else:
                    cmd_arg = ([target] + [str(a) for a in args]) if params else target
                    subprocess.Popen(cmd_arg, shell=(params is None), start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True, label, f"已启动 {label}"
            else:
                return False, label, f"不支持的类型: {mtype}"
        except Exception as e:
            return False, label, f"执行失败: {e}"


# ---------------------------------------------------------------------------
# Expanded PC Telemetry Collector (for 480x854 KY-42C Screen)
# ---------------------------------------------------------------------------

class LayoutManager:
    """Hot-reloading loader for declarative JSON dashboards in pc/dashboards/*.json."""

    def __init__(self, directory: str, macros: MacroManager | None = None):
        self.directory = directory
        self.macros = macros
        self._lock = threading.Lock()
        self._version = ""
        self._pages: list[dict] = []
        self._slot_files: list[str] = []
        self.reload(force=True)

    def _resolve_slot_files(self) -> list[str]:
        if not os.path.isdir(self.directory):
            return []
        all_files = sorted(
            f for f in os.listdir(self.directory)
            if f.lower().endswith(".json") and not f.startswith("_")
        )
        all_set = set(all_files)
        configured = self.macros.slots if self.macros else []
        chosen = []
        for fn in configured:
            if fn in all_set:
                chosen.append(fn)
        if not chosen:
            return all_files[:10]
        # Pad up to 10 slots if fewer than 10 were configured
        for fn in all_files:
            if len(chosen) >= 10:
                break
            if fn not in chosen:
                chosen.append(fn)
        return chosen[:10]

    def _scan_sig(self) -> tuple[str, list[str], list[str]]:
        chosen = self._resolve_slot_files()
        if not chosen:
            return ("empty", [], [])
        parts = []
        paths = []
        for fn in chosen:
            fp = os.path.join(self.directory, fn)
            try:
                mt = int(os.path.getmtime(fp) * 1000)
                parts.append(f"{fn}:{mt}")
                paths.append(fp)
            except Exception:
                pass
        return ("|".join(parts), paths, chosen)

    def reload(self, force: bool = False):
        sig, paths, chosen = self._scan_sig()
        with self._lock:
            if not force and sig == self._version:
                return
        pages = []
        for fp in paths:
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    pages.append(json.load(f))
            except Exception as e:
                print(f"[LAYOUT] Error loading {os.path.basename(fp)}: {e}", flush=True)
        with self._lock:
            self._version = sig
            self._pages = pages
            self._slot_files = chosen

    @property
    def slot_files(self) -> list[str]:
        self.reload()
        with self._lock:
            return list(self._slot_files)

    def page_widget_types(self, page_1based: int) -> set[str]:
        self.reload()
        with self._lock:
            if 1 <= page_1based <= len(self._pages):
                ws = self._pages[page_1based - 1].get("widgets", [])
                return {str(w.get("type", "")) for w in ws if isinstance(w, dict)}
            return set()

    @property
    def version(self) -> str:
        self.reload()
        with self._lock:
            return self._version

    def get_payload(self) -> dict:
        self.reload()
        with self._lock:
            return {"version": self._version, "pages": list(self._pages)}

    def page_needs_eq(self, page_1based: int) -> bool:
        self.reload()
        with self._lock:
            idx = page_1based - 1
            if 0 <= idx < len(self._pages):
                return bool(self._pages[idx].get("eq_stream", False))
            return False

    def page_needs_fps(self, page_1based: int) -> bool:
        self.reload()
        with self._lock:
            idx = page_1based - 1
            if 0 <= idx < len(self._pages):
                return bool(self._pages[idx].get("fps_track", False))
            return False

    def page_needs_astur(self, page_1based: int) -> bool:
        self.reload()
        with self._lock:
            idx = page_1based - 1
            if 0 <= idx < len(self._pages):
                return bool(self._pages[idx].get("astur_track", False))
            return False


class DeskTelemetry:
    def __init__(self, macros: MacroManager, layouts: LayoutManager, hist_len: int = 60):
        self.macros = macros
        self.layouts = layouts
        self.hist_len = hist_len
        self.cpu_hist = collections.deque([0] * hist_len, maxlen=hist_len)
        self.ram_hist = collections.deque([0] * hist_len, maxlen=hist_len)
        self.gpu_hist = collections.deque([0] * hist_len, maxlen=hist_len)
        self.net_dn_hist = collections.deque([0] * hist_len, maxlen=hist_len)
        self.net_up_hist = collections.deque([0] * hist_len, maxlen=hist_len)

        self._lock = threading.Lock()
        self._host = socket.gethostname()[:16].upper()
        self._ip = get_local_ip()
        self._ncpu = max(1, psutil.cpu_count(logical=True) or 1)
        self._pcpu = max(1, psutil.cpu_count(logical=False) or self._ncpu)
        self._boot_time = psutil.boot_time()

        self._last_net = psutil.net_io_counters()
        self._init_net_rx = self._last_net.bytes_recv
        self._init_net_tx = self._last_net.bytes_sent
        self._last_disk_io = psutil.disk_io_counters()
        self._last_t = time.perf_counter()

        psutil.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None, percpu=True)

        self._nvml = _NvmlReader()
        self._audio_fft = _AudioFFTAnalyzer(n_bands=20)
        self._etw_fps = _EtwFpsTracker() if HAS_ETW_FPS else None
        if self._etw_fps:
            atexit.register(self._etw_fps.stop)
        self._astur = _AsturClient() if HAS_ASTUR else None
        self._astur_state: dict = {
            "connected": False, "workspaces": [], "layout": "ASTUR", "windows": [],
            "has_left": False, "has_right": False, "focused_app": "Desktop",
            "focused_icon": "", "focused_title": "Waiting for Astur...", "win_count": 0,
        }
        self._active_page = 1
        self._last_client_ts = 0.0
        self._remote_page = 0
        self._remote_page_seq = 0
        self._last_full_req = 0.0

        self._gpu = self._nvml.read()
        self._fps_str = "--"
        self._top_cpu: list[dict] = []
        self._top_mem: list[dict] = []
        self._disks: list[dict] = self._collect_disks()

        self._weather_last_t = 0.0
        self._weather = {
            "city": "Locating...", "temp": "--", "feels": "--",
            "hum": "--", "wind": "--", "uv": "--", "desc": "Fetching...",
            "hi": "--", "lo": "--", "icon": "sun", "forecast": [],
        }

        self._media = {
            "title": "No Media Playing",
            "artist": "Play music on PC",
            "album": "",
            "state": "IDLE",
            "pos_str": "00:00",
            "dur_str": "00:00",
            "pct": 0.0,
            "art_ver": 0,
            "has_art": False,
            "lyric": "",
            "lyric_next": "",
        }
        self._art_jpg: bytes | None = None
        self._last_track_key: tuple[str, str] | None = None
        self._media_pos_base = 0.0
        self._media_pos_ts = 0.0
        self._media_dur_s = 0.0
        self._synced_lyrics: list[tuple[float, str]] = []

        self._snapshot: dict = {}
        threading.Thread(target=self._fast_loop, daemon=True).start()
        threading.Thread(target=self._slow_loop, daemon=True).start()

    def notify_page(self, page: int):
        with self._lock:
            self._active_page = page
            self._last_client_ts = time.time()
        self._audio_fft.set_active(self.layouts.page_needs_eq(page))
        if self._etw_fps:
            if self.layouts.page_needs_fps(page):
                self._etw_fps.start()
            else:
                self._etw_fps.stop()

    def get_art_jpg(self) -> bytes | None:
        with self._lock:
            return self._art_jpg

    def get_app_icon_png(self, key: str) -> bytes | None:
        if self._astur:
            return self._astur.get_icon_png(key)
        return None

    def _fetch_weather_once(self):
        try:
            city = self.macros.weather_city
            city_q = urllib.parse.quote(city) if city else ""
            url = f"http://wttr.in/{city_q}?format=j1"
            with _NO_PROXY_OPENER.open(url, timeout=8.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            cc = data["current_condition"][0]
            area = data.get("nearest_area", [{}])[0]
            city_name = city or (area.get("areaName", [{}])[0].get("value", "City"))
            desc = cc.get("weatherDesc", [{}])[0].get("value", "Clear").strip()
            days = data.get("weather", [])
            wday0 = days[0] if days else {}
            hi = wday0.get("maxtempC", cc.get("temp_C", "--"))
            lo = wday0.get("mintempC", cc.get("temp_C", "--"))
            dl = desc.lower()
            hr = time.localtime().tm_hour
            if any(k in dl for k in ("rain", "drizzle", "shower", "storm", "thunder", "snow")):
                icon = "rain"
            elif any(k in dl for k in ("cloud", "overcast", "mist", "fog", "haze")):
                icon = "cloud"
            elif hr < 6 or hr >= 19:
                icon = "moon"
            else:
                icon = "sun"

            forecast = []
            for idx, d in enumerate(days[:3]):
                d_date = str(d.get("date", ""))[-5:]
                d_hi = str(d.get("maxtempC", "--"))
                d_lo = str(d.get("mintempC", "--"))
                h_list = d.get("hourly", [])
                d_desc = ""
                if h_list:
                    mid = h_list[len(h_list) // 2]
                    d_desc = mid.get("weatherDesc", [{}])[0].get("value", "").strip()[:14]
                forecast.append({
                    "label": ("今天", "明天", "后天")[idx] if idx < 3 else d_date,
                    "date": d_date, "hi": d_hi, "lo": d_lo, "desc": d_desc,
                })

            with self._lock:
                self._weather = {
                    "city": city_name,
                    "temp": str(cc.get("temp_C", "--")),
                    "feels": str(cc.get("FeelsLikeC", "--")),
                    "hum": str(cc.get("humidity", "--")),
                    "wind": str(cc.get("windspeedKmph", "--")),
                    "uv": str(cc.get("uvIndex", "--")),
                    "desc": desc[:22],
                    "hi": str(hi),
                    "lo": str(lo),
                    "icon": icon,
                    "forecast": forecast,
                }
        except Exception:
            pass

    def _collect_disks(self) -> list[dict]:
        disks = []
        seen = set()
        for part in psutil.disk_partitions(all=False):
            mp = part.mountpoint
            if not mp or mp in seen or "cdrom" in part.opts.lower():
                continue
            if not IS_WINDOWS and (part.fstype in ("squashfs", "tmpfs", "devtmpfs", "overlay") or mp.startswith("/snap") or mp.startswith("/boot")):
                continue
            seen.add(mp)
            try:
                du = psutil.disk_usage(mp)
                drive_lbl = mp.rstrip("\\") if IS_WINDOWS else (mp if mp == "/" else os.path.basename(mp) or mp)
                disks.append({
                    "drive": drive_lbl,
                    "pct": round(float(du.percent), 1),
                    "used": round(du.used / (1024.0 ** 3), 1),
                    "free": round(du.free / (1024.0 ** 3), 1),
                    "total": round(du.total / (1024.0 ** 3), 0),
                })
            except Exception:
                pass
            if len(disks) >= 4:
                break
        return disks

    def _slow_loop(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        last_proc = 0.0
        last_disk = 0.0
        while True:
            t_now = time.time()

            # Turn off audio FFT & ETW FPS if no client has polled for 8 seconds
            with self._lock:
                idle_s = t_now - self._last_client_ts
            if idle_s > 8.0:
                self._audio_fft.set_active(False)
                if self._etw_fps:
                    self._etw_fps.stop()

            # Weather every 10 minutes
            if t_now - self._weather_last_t >= 600.0:
                self._weather_last_t = t_now
                threading.Thread(target=self._fetch_weather_once, daemon=True).start()

            # Disks every 10 seconds
            if t_now - last_disk >= 10.0:
                last_disk = t_now
                disks = self._collect_disks()
                with self._lock:
                    self._disks = disks

            # Real-time ETW FPS (fallback RTSS) every 1 second
            fps = self._etw_fps.read_fps() if self._etw_fps else None
            if fps is None:
                fps = read_rtss_fps()
            fps_s = f"{fps:.0f}" if fps is not None else "--"
            with self._lock:
                self._fps_str = fps_s

            # Windows Media GSMTC + Local Synced Lyrics (only when Media page is active!)
            if self.layouts.page_needs_eq(self._active_page):
                try:
                    res = loop.run_until_complete(query_gsmtc_async(self._last_track_key))
                    if res and res["title"]:
                        new_lyrics = None
                        if res["art_changed"] and HAS_LOCAL_LYRICS:
                            af = find_open_audio_file(res.get("app_id"))
                            new_lyrics = load_local_lyrics(af) if af else []
                        now_m = time.perf_counter()
                        with self._lock:
                            self._media["title"] = res["title"]
                            self._media["artist"] = res["artist"] or "Unknown Artist"
                            self._media["album"] = res["album"]
                            self._media["state"] = res["state"]
                            self._media["dur_str"] = fmt_mmss(res["dur_s"])
                            self._media_dur_s = res["dur_s"]
                            if (
                                res["art_changed"]
                                or res["state"] != "PLAYING"
                                or abs(res["pos_s"] - (self._media_pos_base + (now_m - self._media_pos_ts))) > 1.5
                                or res["pos_s"] != self._media_pos_base
                            ):
                                self._media_pos_base = res["pos_s"]
                                self._media_pos_ts = now_m
                            if res["art_changed"]:
                                self._last_track_key = (res["title"], res["artist"])
                                self._art_jpg = res["art_jpg"]
                                self._media["has_art"] = res["art_jpg"] is not None
                                self._media["art_ver"] += 1
                                if new_lyrics is not None:
                                    self._synced_lyrics = new_lyrics
                    else:
                        with self._lock:
                            self._media["state"] = "IDLE"
                            if self._last_track_key is not None:
                                self._last_track_key = None
                                self._art_jpg = None
                                self._media["has_art"] = False
                                self._media["art_ver"] += 1
                                self._synced_lyrics = []
                except Exception:
                    pass

            # Top CPU & RAM processes (up to 30, whenever active page uses proc_list or Web Studio is open)
            need_procs = (
                self._active_page == 5
                or "proc_list" in self.layouts.page_widget_types(self._active_page)
                or (time.monotonic() - self._last_full_req < 10.0)
            )
            if need_procs and (t_now - last_proc >= 2.0):
                last_proc = t_now
                try:
                    cpu_list = []
                    mem_list = []
                    for p in psutil.process_iter(["name", "cpu_percent", "memory_percent", "memory_info"]):
                        try:
                            info = p.info
                            nm = (info.get("name") or "").removesuffix(".exe").removesuffix(".EXE")
                            if not nm or nm.lower() in ("system idle process", "system", "idle"):
                                continue
                            cp = float(info.get("cpu_percent") or 0.0) / self._ncpu
                            mp = float(info.get("memory_percent") or 0.0)
                            mi = info.get("memory_info")
                            mb = (mi.rss / (1024.0 * 1024.0)) if mi else 0.0
                            item = {"name": nm[:18], "cpu": round(cp, 1), "mem_pct": round(mp, 1), "mem_mb": int(mb)}
                            cpu_list.append(item)
                            mem_list.append(item)
                        except Exception:
                            pass
                    cpu_list.sort(key=lambda x: x["cpu"], reverse=True)
                    mem_list.sort(key=lambda x: x["mem_mb"], reverse=True)
                    with self._lock:
                        self._top_cpu = cpu_list[:30]
                        self._top_mem = mem_list[:30]
                except Exception:
                    pass

            time.sleep(1.0)

    def _fast_loop(self):
        while True:
            now = time.perf_counter()
            dt = max(0.1, now - self._last_t)
            self._last_t = now

            cpu_pct = float(psutil.cpu_percent(interval=None))
            cpu_cores = [int(round(c)) for c in psutil.cpu_percent(interval=None, percpu=True)]
            try:
                freq = psutil.cpu_freq()
                cpu_ghz = round((freq.current / 1000.0) if freq and freq.current else 0.0, 2)
            except Exception:
                cpu_ghz = 0.0

            vm = psutil.virtual_memory()
            ram_pct = round(float(vm.percent), 1)
            ram_used = round(vm.used / (1024.0 ** 3), 1)
            ram_total = round(vm.total / (1024.0 ** 3), 0)

            nio = psutil.net_io_counters()
            up_kb = max(0.0, (nio.bytes_sent - self._last_net.bytes_sent) / 1024.0 / dt)
            dn_kb = max(0.0, (nio.bytes_recv - self._last_net.bytes_recv) / 1024.0 / dt)
            tot_rx_mb = round(max(0.0, (nio.bytes_recv - self._init_net_rx) / (1024.0 * 1024.0)), 1)
            tot_tx_mb = round(max(0.0, (nio.bytes_sent - self._init_net_tx) / (1024.0 * 1024.0)), 1)
            self._last_net = nio

            dio = psutil.disk_io_counters()
            if dio and self._last_disk_io:
                disk_r_mb = round(max(0.0, (dio.read_bytes - self._last_disk_io.read_bytes) / (1024.0 * 1024.0) / dt), 1)
                disk_w_mb = round(max(0.0, (dio.write_bytes - self._last_disk_io.write_bytes) / (1024.0 * 1024.0) / dt), 1)
            else:
                disk_r_mb, disk_w_mb = 0.0, 0.0
            self._last_disk_io = dio

            try:
                bat = psutil.sensors_battery()
                bat_pct = int(round(bat.percent)) if bat else -1
                bat_plug = bool(bat.power_plugged) if bat else True
            except Exception:
                bat_pct, bat_plug = -1, True

            gpu = self._nvml.read()
            self.cpu_hist.append(int(min(100, max(0, round(cpu_pct)))))
            self.ram_hist.append(int(min(100, max(0, round(ram_pct)))))
            self.gpu_hist.append(int(min(100, max(0, round(gpu["gpu_pct"])))))
            dn_norm = int(min(100, max(0, (math.log10(1.0 + dn_kb) / 4.2) * 100.0)))
            up_norm = int(min(100, max(0, (math.log10(1.0 + up_kb) / 4.2) * 100.0)))
            self.net_dn_hist.append(dn_norm)
            self.net_up_hist.append(up_norm)

            lt = time.localtime()
            wdays_en = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
            wdays_cn = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

            with self._lock:
                self._gpu = gpu
                fps_str = self._fps_str
                disks = list(self._disks)
                weather = dict(self._weather)
                media = dict(self._media)
                m_pos_base = self._media_pos_base
                m_pos_ts = self._media_pos_ts
                m_dur = self._media_dur_s
                synced_lyr = self._synced_lyrics
                top_cpu = list(self._top_cpu)
                top_mem = list(self._top_mem)
                gpu_h = list(self.gpu_hist)

            if media["state"] == "PLAYING" and m_pos_ts > 0.0:
                cur_pos = m_pos_base + max(0.0, time.perf_counter() - m_pos_ts)
                if m_dur > 0.5:
                    cur_pos = min(cur_pos, m_dur)
            else:
                cur_pos = m_pos_base
            media["pos_str"] = fmt_mmss(cur_pos)
            media["pct"] = round(min(100.0, max(0.0, (cur_pos / m_dur * 100.0) if m_dur > 0.5 else 0.0)), 1)
            if synced_lyr and HAS_LOCAL_LYRICS:
                cur_l, nxt_l = lookup_lyric_pair(synced_lyr, cur_pos)
                media["lyric"] = cur_l
                media["lyric_next"] = nxt_l
            else:
                media["lyric"] = "♪ 播放中（未检测到本地同步歌词）" if media["state"] == "PLAYING" else ""
                media["lyric_next"] = ""

            if HAS_AUDIO_FFT and self._active_page == 6:
                eq, eq_peaks = self._audio_fft.get_bars_and_peaks()
            elif media["state"] == "PLAYING":
                t_eq = time.time() * 4.5
                eq = [int(min(100, max(10, 45 + 36 * math.sin(t_eq + i * 0.65) + random.randint(-10, 10)))) for i in range(20)]
                eq_peaks = [min(100, v + 8) for v in eq]
            else:
                eq = [4] * 20
                eq_peaks = [4] * 20

            d0 = disks[0] if disks else {"drive": "C:", "pct": 0.0, "free": 0.0}
            m_st = media["state"]
            m_badge = "▶ NOW PLAYING" if m_st == "PLAYING" else ("❚❚ PAUSED" if m_st == "PAUSED" else "♪ MEDIA IDLE")
            m_accent = "#BF5AF2" if m_st == "PLAYING" else ("#FFD60A" if m_st == "PAUSED" else "#00E5FF")
            bat_s = f"BAT {bat_pct}%" + (" ⚡" if bat_plug else "") if bat_pct >= 0 else ""

            # Live Astur workspace & desktop minimap (when Astur page is active)
            if self._astur and self.layouts.page_needs_astur(self._active_page):
                try:
                    self._astur_state = self._astur.snapshot()
                except Exception:
                    pass
            ast = self._astur_state

            vars_map = {
                "host": self._host,
                "ip": self._ip,
                "uptime": fmt_uptime(time.time() - self._boot_time),
                "time_hm": time.strftime("%H:%M", lt),
                "time_s": time.strftime("%S", lt),
                "time_hms": time.strftime("%H:%M:%S", lt),
                "date_str": time.strftime("%Y-%m-%d", lt),
                "wday_en": wdays_en[lt.tm_wday],
                "wday_cn": wdays_cn[lt.tm_wday],
                "cpu_pct_s": f"{cpu_pct:.0f}%",
                "cpu_ghz_s": f"{cpu_ghz:.2f}GHz",
                "cpu_topo": f"{self._pcpu}C/{self._ncpu}T",
                "cpu_ncpu": str(self._ncpu),
                "ram_pct_s": f"{ram_pct:.0f}%",
                "ram_gb_s": f"{ram_used:.1f} / {ram_total:.0f} GB",
                "gpu_name": gpu["gpu_name"],
                "gpu_pct_s": f"{gpu['gpu_pct']:.0f}%",
                "gpu_temp_s": f"{gpu['gpu_temp']:.0f}°C",
                "vram_s": f"{gpu['vram_used']:.1f}/{gpu['vram_total']:.0f}G",
                "vram_pct_s": f"{gpu['vram_pct']:.0f}%",
                "gpu_clock": str(gpu["gpu_clock"]),
                "gpu_power_s": f"{gpu['gpu_power']:.0f}W",
                "fps_str": fps_str,
                "disk0_pct_s": f"{d0['pct']:.0f}%",
                "disk0_sub": f"{d0['drive']} {d0['free']:.0f}G空",
                "disk_io_s": f"R{disk_r_mb:.0f} W{disk_w_mb:.0f}M",
                "disk_r_mb": f"{disk_r_mb:.1f}",
                "disk_w_mb": f"{disk_w_mb:.1f}",
                "net_dn": format_rate(dn_kb),
                "net_up": format_rate(up_kb),
                "net_dn_s": format_rate_short(dn_kb),
                "net_up_s": format_rate_short(up_kb),
                "net_rx_mb": f"{tot_rx_mb:.1f}",
                "net_tx_mb": f"{tot_tx_mb:.1f}",
                "bat_s": bat_s,
                "w_city": weather["city"],
                "w_temp": weather["temp"],
                "w_feels": weather["feels"],
                "w_hum": weather["hum"],
                "w_wind": weather["wind"],
                "w_uv": weather["uv"],
                "w_desc": weather["desc"],
                "w_hi": weather["hi"],
                "w_lo": weather["lo"],
                "w_icon": weather["icon"],
                "media_title": media["title"],
                "media_artist": media["artist"],
                "media_pos": media["pos_str"],
                "media_dur": media["dur_str"],
                "media_badge": m_badge,
                "media_accent": m_accent,
                "media_lyric": media["lyric"] or ("♪ ..." if m_st == "PLAYING" else "等待播放音乐..."),
                "media_lyric_next": media["lyric_next"],
                "astur_layout": ast.get("layout", "ASTUR"),
                "astur_app": ast.get("focused_app", "Desktop"),
                "astur_icon": ast.get("focused_icon", ""),
                "astur_title": ast.get("focused_title", ""),
                "astur_wins": f"{ast.get('win_count', 0)} 窗口",
            }
            nums_map = {
                "cpu_pct": round(cpu_pct, 1),
                "gpu_pct": round(gpu["gpu_pct"], 1),
                "gpu_temp": round(gpu["gpu_temp"], 1),
                "ram_pct": ram_pct,
                "vram_pct": round(gpu["vram_pct"], 1),
                "disk0_pct": round(d0["pct"], 1),
                "media_pct": media["pct"],
            }

            snap = {
                "layout_ver": self.layouts.version,
                "vars": vars_map,
                "nums": nums_map,
                "cpu_cores": cpu_cores,
                "disks": disks,
                "cpu_hist": list(self.cpu_hist),
                "ram_hist": list(self.ram_hist),
                "gpu_hist": gpu_h,
                "net_dn_hist": list(self.net_dn_hist),
                "net_up_hist": list(self.net_up_hist),
                "forecast": weather.get("forecast", []),
                "media_art_ver": media["art_ver"],
                "media_has_art": media["has_art"],
                "eq": eq,
                "eq_peaks": eq_peaks,
                "top_cpu": top_cpu,
                "top_mem": top_mem,
                "macros": self.macros.get_key_summary(),
                "astur": ast,
            }
            with self._lock:
                self._snapshot = snap

            time.sleep(0.55)

    def get_eq_fast(self) -> dict:
        self.notify_page(6)
        if HAS_AUDIO_FFT:
            eq, eq_peaks = self._audio_fft.get_bars_and_peaks()
        else:
            eq, eq_peaks = [4] * 20, [4] * 20
        return {"eq": eq, "peaks": eq_peaks}

    def request_phone_page(self, target) -> tuple[int, int]:
        """Request connected phone client(s) to switch to a target page (1..N, '0'->10, 'next', 'prev')."""
        pages = self.layouts.get_payload().get("pages") or []
        max_p = max(1, min(10, len(pages) or 10))
        with self._lock:
            cur = self._active_page if 1 <= self._active_page <= max_p else 1
            raw = str(target).strip().lower()
            if raw in ("next", "+1", "right"):
                page = (cur % max_p) + 1
            elif raw in ("prev", "previous", "-1", "left"):
                page = max_p if cur <= 1 else (cur - 1)
            elif raw == "0":
                page = min(10, max_p)
            else:
                try:
                    n = int(raw)
                    page = min(10, max_p) if n == 0 else max(1, min(max_p, n))
                except Exception:
                    return 0, self._remote_page_seq
            self._remote_page = page
            self._remote_page_seq += 1
            self._active_page = page
            return self._remote_page, self._remote_page_seq

    def get_snapshot(self, page: int = 1, full_mode: bool = False) -> dict:
        if full_mode:
            self._last_full_req = time.monotonic()
        with self._lock:
            full = dict(self._snapshot)
            remote_page = self._remote_page
            remote_page_seq = self._remote_page_seq
        if not full:
            return full
        full["remote_page"] = remote_page
        full["remote_page_seq"] = remote_page_seq
        # On-demand live Astur refresh for instant window-switch responsiveness (~200ms)
        needs_astur = full_mode or self.layouts.page_needs_astur(page)
        if needs_astur and self._astur:
            try:
                ast = self._astur.snapshot()
                self._astur_state = ast
                full["astur"] = ast
                v = dict(full.get("vars", {}))
                v["astur_layout"] = ast.get("layout", "ASTUR")
                v["astur_app"] = ast.get("focused_app", "Desktop")
                v["astur_icon"] = ast.get("focused_icon", "")
                v["astur_title"] = ast.get("focused_title", "")
                v["astur_wins"] = f"{ast.get('win_count', 0)} 窗口"
                full["vars"] = v
            except Exception:
                pass

        if full_mode:
            return full

        # Widget-driven slim payload: works regardless of which key slot a dashboard is assigned to!
        wtypes = self.layouts.page_widget_types(page)
        out = {
            "layout_ver": full.get("layout_ver", ""),
            "remote_page": remote_page,
            "remote_page_seq": remote_page_seq,
            "vars": full.get("vars", {}),
            "nums": full.get("nums", {}),
            "macros": full.get("macros", {}),
        }
        if "sparkline" in wtypes:
            out["cpu_hist"] = full.get("cpu_hist", [])
            out["gpu_hist"] = full.get("gpu_hist", [])
            out["ram_hist"] = full.get("ram_hist", [])
            out["net_dn_hist"] = full.get("net_dn_hist", [])
            out["net_up_hist"] = full.get("net_up_hist", [])
        if "core_bars" in wtypes:
            out["cpu_cores"] = full.get("cpu_cores", [])
        if "disk_list" in wtypes:
            out["disks"] = full.get("disks", [])
        if "macro_grid" in wtypes:
            out["macros"] = full.get("macros", {})
        if "forecast_row" in wtypes:
            out["forecast"] = full.get("forecast", [])
        if "proc_list" in wtypes:
            out["top_cpu"] = full.get("top_cpu", [])
            out["top_mem"] = full.get("top_mem", [])
        if "spectrum" in wtypes or "album_art" in wtypes or self.layouts.page_needs_eq(page):
            out["media_art_ver"] = full.get("media_art_ver", 0)
            out["media_has_art"] = full.get("media_has_art", False)
            out["eq"] = full.get("eq", [])
            out["eq_peaks"] = full.get("eq_peaks", [])
        if needs_astur:
            out["astur"] = full.get("astur", {})
        return out


# ---------------------------------------------------------------------------
# HTTP Server + UDP Auto-Discovery Responder
# ---------------------------------------------------------------------------

def start_udp_discovery(port: int, hostname: str):
    def _loop():
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("", port))
        except Exception as e:
            print(f"[UDP] Warning: could not bind UDP discovery on {port}: {e}")
            return
        reply = f"KY42C_DESK_HOST:{port}:{hostname}".encode("utf-8")
        while True:
            try:
                data, addr = sock.recvfrom(256)
                if data.strip() == DISCOVER_MAGIC:
                    sock.sendto(reply, addr)
            except Exception:
                time.sleep(0.2)

    threading.Thread(target=_loop, daemon=True).start()


def make_handler(telemetry: DeskTelemetry, macros: MacroManager, layouts: LayoutManager, canvas_hub: CanvasGameHub):
    class DeskHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass  # keep console clean

        def _send_json(self, code: int, obj: dict):
            raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                try:
                    with open(WEB_UI_PATH, "rb") as f:
                        raw = f.read()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(raw)
                except Exception as e:
                    self._send_json(500, {"error": str(e)})
                return
            elif parsed.path == "/api/config":
                macros.reload()
                with macros._lock:
                    cfg_copy = dict(macros._data)
                self._send_json(200, {
                    "ok": True,
                    "platform": "windows" if IS_WINDOWS else "linux",
                    "config": cfg_copy,
                })
                return
            elif parsed.path == "/api/dashboard_files":
                files = []
                if os.path.isdir(DASHBOARDS_DIR):
                    for fn in sorted(os.listdir(DASHBOARDS_DIR)):
                        if not fn.lower().endswith(".json"):
                            continue
                        fp = os.path.join(DASHBOARDS_DIR, fn)
                        name = fn
                        try:
                            with open(fp, "r", encoding="utf-8") as f:
                                name = json.load(f).get("name", fn)
                        except Exception:
                            pass
                        files.append({"file": fn, "name": name})
                self._send_json(200, {
                    "ok": True,
                    "files": files,
                    "slots": layouts.slot_files,
                })
                return
            elif parsed.path == "/api/dashboard":
                qs = urllib.parse.parse_qs(parsed.query)
                fn = os.path.basename(str(qs.get("file", [""])[0]).strip())
                fp = os.path.join(DASHBOARDS_DIR, fn)
                if not fn.lower().endswith(".json") or not os.path.isfile(fp):
                    self._send_json(404, {"ok": False, "msg": "未找到仪表盘文件"})
                    return
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        content = f.read()
                    self._send_json(200, {"ok": True, "file": fn, "content": content})
                except Exception as e:
                    self._send_json(500, {"ok": False, "msg": str(e)})
                return
            elif parsed.path == "/api/eq_stream":
                try:
                    self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except Exception:
                    pass
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=ascii")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                try:
                    while True:
                        t0 = time.perf_counter()
                        eq_d = telemetry.get_eq_fast()
                        line = (
                            ",".join(str(v) for v in eq_d["eq"])
                            + "|"
                            + ",".join(str(v) for v in eq_d["peaks"])
                            + "\n"
                        ).encode("ascii")
                        self.wfile.write(line)
                        self.wfile.flush()
                        dt = time.perf_counter() - t0
                        if dt < 0.032:
                            time.sleep(0.032 - dt)
                except Exception:
                    pass
            elif parsed.path == "/api/canvas_stream":
                qs = urllib.parse.parse_qs(parsed.query)
                app = str(qs.get("app", ["py_breakout"])[0]).strip()
                try:
                    fps = max(5, min(60, int(qs.get("fps", ["30"])[0])))
                except Exception:
                    fps = 30
                interval = 1.0 / fps
                try:
                    self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except Exception:
                    pass
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                try:
                    while True:
                        t0 = time.perf_counter()
                        cmds = canvas_hub.get_frame(app)
                        line = (json.dumps(cmds, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
                        self.wfile.write(line)
                        self.wfile.flush()
                        dt = time.perf_counter() - t0
                        if dt < interval:
                            time.sleep(interval - dt)
                except Exception:
                    pass
            elif parsed.path == "/api/canvas_apps":
                qs = urllib.parse.parse_qs(parsed.query)
                app = str(qs.get("app", [""])[0]).strip()
                if app:
                    src = canvas_hub.get_plugin_source(app)
                    if src is not None:
                        self._send_json(200, {"ok": True, "app": app, "code": src})
                    else:
                        self._send_json(404, {"ok": False, "msg": "未找到该插件源码"})
                else:
                    self._send_json(200, {"ok": True, "apps": canvas_hub.list_apps_detail()})
            elif parsed.path == "/api/eq":
                self._send_json(200, telemetry.get_eq_fast())
            elif parsed.path == "/api/layouts":
                self._send_json(200, layouts.get_payload())
            elif parsed.path == "/api/state":
                qs = urllib.parse.parse_qs(parsed.query)
                try:
                    page = int(qs.get("page", ["1"])[0])
                except Exception:
                    page = 1
                full_mode = qs.get("full", ["0"])[0] == "1"
                telemetry.notify_page(page)
                self._send_json(200, telemetry.get_snapshot(page, full_mode=full_mode))
            elif parsed.path == "/api/icon":
                qs = urllib.parse.parse_qs(parsed.query)
                key = str(qs.get("key", [""])[0]).strip().lower()
                png = telemetry.get_app_icon_png(key) if key else None
                if png:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(png)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(png)
                else:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
            elif parsed.path == "/api/art":
                jpg = telemetry.get_art_jpg()
                if jpg:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(jpg)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(jpg)
                else:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
            elif parsed.path == "/api/ping":
                self._send_json(200, {"ok": True, "host": socket.gethostname()})
            else:
                self._send_json(404, {"error": "not found"})

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/api/config":
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    body = self.rfile.read(n).decode("utf-8", errors="ignore")
                    data = json.loads(body) if body else {}
                    if not isinstance(data, dict) or not isinstance(data.get("keys"), dict):
                        self._send_json(400, {"ok": False, "msg": "配置格式无效"})
                        return
                    with macros._lock:
                        prev_slots = macros._data.get("slots")
                    if "slots" not in data and prev_slots is not None:
                        data["slots"] = prev_slots
                    with open(MACROS_PATH, "w", encoding="utf-8") as f:
                        json.dump(data, f, ensure_ascii=False, indent=2)
                    macros.reload(force=True)
                    layouts.reload(force=True)
                    threading.Thread(target=telemetry._fetch_weather_once, daemon=True).start()
                    print("[CONFIG] macros.json updated via Web Studio", flush=True)
                    self._send_json(200, {"ok": True})
                except Exception as e:
                    self._send_json(400, {"ok": False, "msg": str(e)})
            elif parsed.path == "/api/slots":
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    body = self.rfile.read(n).decode("utf-8", errors="ignore")
                    data = json.loads(body) if body else {}
                    new_slots = data.get("slots", [])
                    if not isinstance(new_slots, list) or len(new_slots) == 0:
                        self._send_json(400, {"ok": False, "msg": "slots 列表无效"})
                        return
                    clean_slots = [os.path.basename(str(x).strip()) for x in new_slots[:10] if str(x).strip()]
                    macros.reload()
                    with macros._lock:
                        cfg = dict(macros._data)
                    cfg["slots"] = clean_slots
                    with open(MACROS_PATH, "w", encoding="utf-8") as f:
                        json.dump(cfg, f, ensure_ascii=False, indent=2)
                    macros.reload(force=True)
                    layouts.reload(force=True)
                    print(f"[SLOTS] Updated key bindings -> {clean_slots}", flush=True)
                    self._send_json(200, {"ok": True, "slots": layouts.slot_files})
                except Exception as e:
                    self._send_json(400, {"ok": False, "msg": str(e)})
            elif parsed.path == "/api/dashboard":
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    body = self.rfile.read(n).decode("utf-8", errors="ignore")
                    data = json.loads(body) if body else {}
                    fn = os.path.basename(str(data.get("file", "")).strip())
                    content = str(data.get("content", ""))
                    if not fn.lower().endswith(".json"):
                        self._send_json(400, {"ok": False, "msg": "文件名必须以 .json 结尾"})
                        return
                    json.loads(content)  # validate JSON syntax
                    fp = os.path.join(DASHBOARDS_DIR, fn)
                    with open(fp, "w", encoding="utf-8") as f:
                        f.write(content)
                    layouts.reload(force=True)
                    print(f"[LAYOUT] {fn} updated via Web Studio", flush=True)
                    self._send_json(200, {"ok": True, "file": fn})
                except Exception as e:
                    self._send_json(400, {"ok": False, "msg": str(e)})
            elif parsed.path == "/api/canvas_apps":
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    body = self.rfile.read(n).decode("utf-8", errors="ignore")
                    data = json.loads(body) if body else {}
                    raw_app = str(data.get("app", "")).strip()
                    code = str(data.get("code", ""))
                    fps = max(5, min(60, int(data.get("fps", 30))))
                    clean_app = canvas_hub.sanitize_app_name(raw_app)
                    ok, msg, n_cmds = canvas_hub.load_plugin_code(clean_app, code, save_to_disk=True)
                    if not ok:
                        self._send_json(400, {"ok": False, "msg": msg})
                        return
                    dash_file = ""
                    if data.get("create_dashboard", True):
                        dash_fn = os.path.basename(str(data.get("dash_file", "")).strip())
                        if not dash_fn:
                            # Deterministic 1-to-1 filename: py_<app>.json (impossible to create duplicates!)
                            dash_fn = f"py_{clean_app}.json"
                        if not dash_fn.lower().endswith(".json"):
                            dash_fn += ".json"
                        dash_title = str(data.get("dash_name", "")).strip() or f"PY {clean_app}"
                        custom_dash = data.get("dash_json")
                        if isinstance(custom_dash, dict) and isinstance(custom_dash.get("widgets"), list):
                            dash_obj = custom_dash
                        else:
                            dash_obj = {
                                "name": dash_title,
                                "background": "#060910",
                                "canvas_stream": clean_app,
                                "widgets": [
                                    {"type": "card", "x": 12, "y": 10, "w": 456, "h": 54, "r": 12, "fill": "#0E1627", "border": "#233352"},
                                    {"type": "text", "x": 26, "y": 44, "size": 21, "color": "#00E5FF", "bold": True, "text": dash_title},
                                    {"type": "text", "x": 454, "y": 43, "size": 15, "color": "#30D158", "align": "right", "mono": True, "text": "CPU {cpu_pct_s} · {time_hm}", "refresh_ms": 1500},
                                    {"type": "remote_canvas", "x": 12, "y": 74, "w": 456, "h": 720, "app": clean_app, "fps": fps},
                                ],
                            }
                        with open(os.path.join(DASHBOARDS_DIR, dash_fn), "w", encoding="utf-8") as f:
                            json.dump(dash_obj, f, ensure_ascii=False, indent=2)
                        layouts.reload(force=True)
                        dash_file = dash_fn
                    print(f"[CANVAS] Hot-loaded '{clean_app}' ({n_cmds} cmds/frame) dash={dash_file or '-'}", flush=True)
                    self._send_json(200, {
                        "ok": True,
                        "app": clean_app,
                        "frame_cmds": n_cmds,
                        "dash_file": dash_file,
                        "apps": canvas_hub.list_apps_detail(),
                    })
                except Exception as e:
                    self._send_json(400, {"ok": False, "msg": str(e)})
            elif parsed.path == "/api/canvas_apps/delete":
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    body = self.rfile.read(n).decode("utf-8", errors="ignore")
                    data = json.loads(body) if body else {}
                    app = str(data.get("app", "")).strip()
                    clean_app = canvas_hub.sanitize_app_name(app)
                    ok, msg = canvas_hub.delete_plugin(app)
                    if ok and clean_app:
                        dp = os.path.join(DASHBOARDS_DIR, f"py_{clean_app}.json")
                        if os.path.isfile(dp):
                            try:
                                os.remove(dp)
                                layouts.reload(force=True)
                            except Exception:
                                pass
                    self._send_json(200 if ok else 400, {"ok": ok, "msg": msg, "apps": canvas_hub.list_apps_detail()})
                except Exception as e:
                    self._send_json(400, {"ok": False, "msg": str(e)})
            elif parsed.path == "/api/canvas_input":
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    body = self.rfile.read(n).decode("utf-8", errors="ignore")
                    data = json.loads(body) if body else {}
                    app = str(data.get("app", "")).strip()
                    action = str(data.get("action", "")).strip().lower()
                    ok = canvas_hub.handle_input(app, action)
                    self._send_json(200, {"ok": ok, "app": app, "action": action})
                except Exception as e:
                    self._send_json(400, {"ok": False, "msg": str(e)})
            elif parsed.path == "/api/phone_page":
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    body = self.rfile.read(n).decode("utf-8", errors="ignore")
                    data = json.loads(body) if body else {}
                    target = data.get("page", "")
                    page, seq = telemetry.request_phone_page(target)
                    if page > 0:
                        print(f"[PHONE] Remote switch page -> {page} (seq={seq})", flush=True)
                        self._send_json(200, {"ok": True, "page": page, "seq": seq})
                    else:
                        self._send_json(400, {"ok": False, "msg": f"Invalid page: {target}"})
                except Exception as e:
                    self._send_json(400, {"ok": False, "msg": str(e)})
            elif parsed.path == "/api/macro":
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    body = self.rfile.read(n).decode("utf-8", errors="ignore")
                    data = json.loads(body) if body else {}
                    key = str(data.get("key", "")).upper()
                    ok, label, msg = macros.execute(key)
                    print(f"[MACRO] {key:8s} -> {'OK' if ok else 'ERR'} : {msg}", flush=True)
                    self._send_json(200, {"ok": ok, "key": key, "label": label, "msg": msg})
                except Exception as e:
                    self._send_json(400, {"ok": False, "msg": str(e)})
            else:
                self._send_json(404, {"error": "not found"})

    return DeskHandler


def main():
    macros = MacroManager(MACROS_PATH)
    layouts = LayoutManager(DASHBOARDS_DIR, macros)
    canvas_hub = CanvasGameHub()
    port = macros.port
    telemetry = DeskTelemetry(macros, layouts)
    time.sleep(0.4)

    ip = get_local_ip()
    host = socket.gethostname()
    start_udp_discovery(port, host)

    server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(telemetry, macros, layouts, canvas_hub))
    print("============================================================")
    print("  PocketDesk PC Server started! (Live JSON & 30FPS Canvas)")
    print(f"  Web Studio UI   : http://127.0.0.1:{port}/  (or http://{ip}:{port}/)")
    print(f"  LAN (Wi-Fi)     : http://{ip}:{port}")
    print(f"  USB (ADB)       : adb reverse tcp:{port} tcp:{port}")
    print(f"  Dashboards Dir  : {DASHBOARDS_DIR} (hot-reload)")
    print(f"  Macros Config   : {MACROS_PATH} (hot-reload)")
    print("  Press Ctrl+C to stop")
    print("============================================================")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[EXIT] Server stopped.")
        server.server_close()


if __name__ == "__main__":
    main()
