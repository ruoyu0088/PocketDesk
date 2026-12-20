"""Font discovery, CJK/symbol fallback merging, live reload, and user settings persistence."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from imgui_bundle import imgui

IS_WINDOWS = sys.platform == "win32"


@dataclass
class DesktopSettings:
    lang: str = "zh"
    theme: str = "dark"
    ui_font_path: str = ""
    ui_font_size: float = 16.0
    mono_font_path: str = ""
    mono_font_size: float = 15.0
    show_proc_bar: bool = True

    @staticmethod
    def config_path() -> Path:
        if IS_WINDOWS:
            base = os.environ.get("APPDATA") or str(Path.home())
            return Path(base) / "PocketDesk" / "desktop_settings.json"
        xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        return Path(xdg) / "pocketdesk" / "desktop_settings.json"

    @classmethod
    def load(cls) -> "DesktopSettings":
        p = cls.config_path()
        if p.is_file():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                obj = cls()
                for k in asdict(obj):
                    if k in raw:
                        setattr(obj, k, raw[k])
                obj.ui_font_size = max(11.0, min(32.0, float(obj.ui_font_size)))
                obj.mono_font_size = max(11.0, min(32.0, float(obj.mono_font_size)))
                if obj.lang not in ("zh", "ja", "en"):
                    obj.lang = "zh"
                if obj.theme not in ("dark", "light"):
                    obj.theme = "dark"
                return obj
            except Exception:
                pass
        return cls()

    def save(self) -> None:
        p = self.config_path()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass


@dataclass
class FontEntry:
    name: str
    path: str
    is_mono: bool


_MONO_HINTS = (
    "mono", "consolas", "courier", "code", "jetbrains", "cascadia",
    "fira", "hack", "sarasa", "maple", "iosevka", "menlo", "inconsolata",
    "source code", "ubuntu mono", "dejavu sans mono", "lucida console",
    "wenkai mono", "meslo", "nerd",
)


def _guess_is_mono(name: str, filename: str) -> bool:
    s = f"{name} {filename}".lower()
    return any(h in s for h in _MONO_HINTS)


def discover_system_fonts() -> list[FontEntry]:
    """Enumerate installed .ttf/.ttc/.otf fonts on Windows (Registry + dirs) or Linux."""
    found: dict[str, FontEntry] = {}

    def _add(display_name: str, path: str) -> None:
        if not path or not os.path.isfile(path):
            return
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".ttf", ".ttc", ".otf"):
            return
        norm = os.path.normcase(os.path.abspath(path))
        if norm in found:
            return
        clean_name = display_name.replace(" (TrueType)", "").replace(" (OpenType)", "").strip()
        if not clean_name:
            clean_name = os.path.splitext(os.path.basename(path))[0]
        found[norm] = FontEntry(
            name=clean_name,
            path=os.path.abspath(path),
            is_mono=_guess_is_mono(clean_name, os.path.basename(path)),
        )

    if IS_WINDOWS:
        win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        local_fonts = os.path.join(
            os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"
        )
        try:
            import winreg

            for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(
                        root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
                    ) as key:
                        idx = 0
                        while True:
                            try:
                                name, val, _ = winreg.EnumValue(key, idx)
                                idx += 1
                                if not isinstance(val, str):
                                    continue
                                if os.path.isabs(val):
                                    p = val
                                else:
                                    p = os.path.join(win_fonts, val)
                                    if not os.path.isfile(p) and local_fonts:
                                        p = os.path.join(local_fonts, val)
                                _add(name, p)
                            except OSError:
                                break
                except OSError:
                    pass
        except Exception:
            pass

        for folder in (win_fonts, local_fonts):
            if folder and os.path.isdir(folder):
                try:
                    for fn in os.listdir(folder):
                        fp = os.path.join(folder, fn)
                        _add(os.path.splitext(fn)[0], fp)
                except OSError:
                    pass
    else:
        for folder in (
            "/usr/share/fonts",
            "/usr/local/share/fonts",
            os.path.expanduser("~/.local/share/fonts"),
        ):
            if os.path.isdir(folder):
                for root_dir, _, files in os.walk(folder):
                    for fn in files:
                        _add(os.path.splitext(fn)[0], os.path.join(root_dir, fn))

    return sorted(found.values(), key=lambda e: e.name.lower())


def _first_existing(candidates: list[str]) -> str:
    for p in candidates:
        if p and os.path.isfile(p):
            return p
    return ""


def default_ui_font_path() -> str:
    if IS_WINDOWS:
        wf = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        return _first_existing([
            os.path.join(wf, "msyh.ttc"),
            os.path.join(wf, "YuGothM.ttc"),
            os.path.join(wf, "segoeui.ttf"),
            os.path.join(wf, "arial.ttf"),
        ])
    return _first_existing([
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ])


def default_mono_font_path() -> str:
    if IS_WINDOWS:
        wf = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        lf = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")
        return _first_existing([
            os.path.join(wf, "CascadiaMono.ttf"),
            os.path.join(lf, "CascadiaMono.ttf"),
            os.path.join(wf, "consola.ttf"),
            os.path.join(wf, "lucon.ttf"),
            os.path.join(wf, "cour.ttf"),
        ])
    return _first_existing([
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    ])


def _cjk_fallback_path() -> str:
    if IS_WINDOWS:
        wf = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        return _first_existing([
            os.path.join(wf, "msyh.ttc"),
            os.path.join(wf, "YuGothM.ttc"),
            os.path.join(wf, "simsun.ttc"),
        ])
    return _first_existing([
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    ])


def _symbol_fallback_path() -> str:
    if IS_WINDOWS:
        wf = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        return _first_existing([
            os.path.join(wf, "seguisym.ttf"),
        ])
    return ""


class FontManager:
    """Manages UI and Monospace ImFonts with CJK + symbol fallback and live reload."""

    def __init__(self, settings: DesktopSettings):
        self.settings = settings
        self.ui_font: imgui.ImFont | None = None
        self.mono_font: imgui.ImFont | None = None
        self._catalog: list[FontEntry] | None = None

    @property
    def catalog(self) -> list[FontEntry]:
        if self._catalog is None:
            self._catalog = discover_system_fonts()
        return self._catalog

    def _build_merged_font(self, primary_path: str, size: float) -> imgui.ImFont | None:
        io = imgui.get_io()
        atlas = io.fonts
        actual_primary = primary_path if (primary_path and os.path.isfile(primary_path)) else ""
        cjk_fb = _cjk_fallback_path()
        sym_fb = _symbol_fallback_path()

        base_font = None
        if actual_primary:
            try:
                base_font = atlas.add_font_from_file_ttf(actual_primary, size)
            except Exception:
                base_font = None
        if base_font is None and cjk_fb:
            try:
                base_font = atlas.add_font_from_file_ttf(cjk_fb, size)
                actual_primary = cjk_fb
            except Exception:
                base_font = None
        if base_font is None:
            base_font = atlas.add_font_default()

        # Merge CJK fallback if primary is different
        if cjk_fb and (not actual_primary or os.path.normcase(actual_primary) != os.path.normcase(cjk_fb)):
            try:
                cfg = imgui.ImFontConfig()
                cfg.merge_mode = True
                atlas.add_font_from_file_ttf(cjk_fb, size, cfg)
            except Exception:
                pass

        # Merge symbol fallback
        if sym_fb and (not actual_primary or os.path.normcase(actual_primary) != os.path.normcase(sym_fb)):
            try:
                cfg = imgui.ImFontConfig()
                cfg.merge_mode = True
                atlas.add_font_from_file_ttf(sym_fb, size, cfg)
            except Exception:
                pass

        return base_font

    def load_fonts(self) -> None:
        ui_path = self.settings.ui_font_path or default_ui_font_path()
        mono_path = self.settings.mono_font_path or default_mono_font_path()
        ui_sz = max(11.0, min(32.0, float(self.settings.ui_font_size)))
        mono_sz = max(11.0, min(32.0, float(self.settings.mono_font_size)))

        self.ui_font = self._build_merged_font(ui_path, ui_sz)
        self.mono_font = self._build_merged_font(mono_path, mono_sz)

        io = imgui.get_io()
        if self.ui_font is not None:
            io.font_default = self.ui_font
