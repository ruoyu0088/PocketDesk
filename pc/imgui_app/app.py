"""Main Dear ImGui desktop application for PocketDesk Studio."""

from __future__ import annotations

import asyncio
import json
import os
import time
import webbrowser

from imgui_bundle import (
    hello_imgui,
    imgui,
    imgui_color_text_edit as cte,
    immapp,
    portable_file_dialogs as pfd,
)

from .ai_helpers import (
    CANVAS_CHIPS,
    DASHBOARD_CHIPS,
    NEW_CANVAS_TEMPLATE,
    build_canvas_prompt,
    build_dashboard_prompt,
    extract_dashboard_json,
    extract_python_code,
)
from .backend import PocketDeskBackend
from .fonts import DesktopSettings, FontManager, default_mono_font_path, default_ui_font_path
from .i18n import resolve_i18n, tr
from .preview_renderer import KEY_ORDER, PreviewRenderer, VH, VW
from .theme import AppTheme, accent_button, danger_button, get_theme, hex_to_vec4, success_button

MACRO_TYPES = ["app", "url", "cmd", "media", "hotkey"]


class PocketDeskDesktopApp:
    """Native local desktop version of PocketDesk Studio built with imgui-bundle."""

    def __init__(self, start_server: bool = True):
        self.settings = DesktopSettings.load()
        self.theme: AppTheme = get_theme(self.settings.theme)
        self.fonts = FontManager(self.settings)
        self.backend = PocketDeskBackend(start_server=start_server)
        self.renderer = PreviewRenderer()

        # Deferred frame-boundary updates (applied in pre_new_frame)
        self._pending_theme: str | None = None
        self._pending_font_reload: bool = False

        # Live preview state
        self.layouts: list[dict] = []
        self.slot_files: list[str] = []
        self.dash_files: list[dict] = []
        self.canvas_apps: list[dict] = []
        self.current_page: int = 1
        self.preview_override_spec: dict | None = None
        self.preview_override_title: str = ""
        self.auto_cycle: bool = False
        self._last_cycle_t: float = time.monotonic()

        # Telemetry cache
        self._state_snap: dict = {}
        self._eq_fast: dict | None = None
        self._remote_cmds: list | None = None
        self._last_state_poll: float = 0.0
        self._last_canvas_poll: float = 0.0

        # Active tabs
        self.active_main_tab: str = "slots"
        self._select_main_tab: str | None = None
        self.active_settings_tab: str = "fonts"
        self.ai_mode: str = "dash"  # "dash" or "canvas"

        # Config / Macros editing buffer
        self.cfg_city: str = ""
        self.cfg_port: int = self.backend.port
        self.cfg_keys: dict[str, dict] = {}
        self.slot_selections: list[str] = [""] * 10

        # JSON Editor state
        self.json_editor = self._make_editor("JSON")
        self.selected_dash_file: str = ""
        self.json_status: str = "Ready"
        self.json_status_ok: bool = True

        # AI Dashboard Studio state
        self.ai_dash_idea: str = ""
        self.ai_dash_show_prompt: bool = False
        self.ai_dash_reply: str = ""
        self.ai_dash_filename: str = "20_ai_custom.json"
        self.ai_dash_status: str = ""
        self.ai_json_editor = self._make_editor("JSON")

        # AI Python Canvas Studio state
        self.ai_py_idea: str = ""
        self.ai_py_show_prompt: bool = False
        self.ai_py_app_id: str = "custom_fx"
        self.ai_py_dash_name: str = "PY Custom FX"
        self.ai_py_auto_dash: bool = True
        self.ai_py_status: str = ""
        self.py_editor = self._make_editor("Python")
        self.py_editor.set_text(NEW_CANVAS_TEMPLATE)

        # Settings modal & Font picker state
        self.show_settings_modal: bool = False
        self._open_settings_popup: bool = False
        self.font_search: str = ""
        self.font_mono_only: bool = False
        self.draft_ui_font_path: str = self.settings.ui_font_path
        self.draft_ui_font_size: float = self.settings.ui_font_size
        self.draft_mono_font_path: str = self.settings.mono_font_path
        self.draft_mono_font_size: float = self.settings.mono_font_size
        self._file_dialog = None
        self._file_dialog_target: str = ""  # "ui" or "mono"

        # Toast notification
        self._toast_msg: str = ""
        self._toast_err: bool = False
        self._toast_until: float = 0.0

        # Initial data load
        self.refresh_all(silent=True)

    def _make_editor(self, lang_name: str) -> cte.TextEditor:
        ed = cte.TextEditor()
        lang = cte.TextEditor.lookup_language(lang_name)
        if lang is not None:
            ed.set_language(lang)
        ed.set_show_current_line_highlight_enabled(False)
        ed.set_palette(
            cte.TextEditor.get_dark_palette()
            if self.theme.name == "dark"
            else cte.TextEditor.get_light_palette()
        )
        return ed

    def _sync_editor_palettes(self) -> None:
        pal = (
            cte.TextEditor.get_dark_palette()
            if self.theme.name == "dark"
            else cte.TextEditor.get_light_palette()
        )
        for ed in (self.json_editor, self.ai_json_editor, self.py_editor):
            ed.set_palette(pal)

    def _t(self, key: str, **kwargs) -> str:
        return tr(self.settings.lang, key, **kwargs)

    def toast(self, msg: str, err: bool = False, duration: float = 3.2) -> None:
        self._toast_msg = msg
        self._toast_err = err
        self._toast_until = time.monotonic() + duration

    def refresh_all(self, silent: bool = False) -> None:
        payload = self.backend.get_layouts_payload()
        self.layouts = payload.get("pages") or []
        self.slot_files = self.backend.get_slot_files()
        self.dash_files = self.backend.list_dashboard_files()
        self.canvas_apps = self.backend.list_canvas_apps()

        # Sync 10 slots
        self.slot_selections = list(self.slot_files[:10])
        while len(self.slot_selections) < 10:
            fallback = self.dash_files[len(self.slot_selections)]["file"] if len(self.dash_files) > len(self.slot_selections) else (self.dash_files[0]["file"] if self.dash_files else "")
            self.slot_selections.append(fallback)

        # Sync config & macros
        cfg = self.backend.get_config()
        self.cfg_city = str(cfg.get("weather_city", ""))
        self.cfg_port = int(cfg.get("port", self.backend.port))
        raw_keys = cfg.get("keys") or {}
        self.cfg_keys = {}
        for k in KEY_ORDER:
            item = raw_keys.get(k) or {}
            self.cfg_keys[k] = {
                "label": str(item.get("label", k)),
                "desc": str(item.get("desc", "")),
                "type": str(item.get("type", "app")),
                "target": str(item.get("target", "")),
                "linux_target": str(item.get("linux_target", "")),
                "color": str(item.get("color", "#00E5FF")),
            }

        # Sync JSON editor selection
        if not self.selected_dash_file and self.dash_files:
            self.load_dash_into_editor(self.dash_files[0]["file"], preview=False)

        self.ai_dash_filename = f"{len(self.dash_files) + 1:02d}_ai_custom.json"
        if not silent:
            self.toast(self._t("saved") if False else f"{self._t('refresh')} OK ({len(self.dash_files)})")

    def load_dash_into_editor(self, filename: str, preview: bool = True) -> None:
        raw, obj = self.backend.read_dashboard_file(filename)
        self.selected_dash_file = filename
        self.json_editor.set_text(raw)
        if obj is not None:
            self.json_status = f"Valid JSON · {filename}"
            self.json_status_ok = True
            if preview:
                self.preview_override_spec = obj
                self.preview_override_title = f"{self._t('preview_lbl')}: {filename}"
        else:
            self.json_status = f"Invalid JSON · {filename}"
            self.json_status_ok = False

    def _active_spec(self) -> dict | None:
        if self.preview_override_spec is not None:
            return self.preview_override_spec
        if 1 <= self.current_page <= len(self.layouts):
            return self.layouts[self.current_page - 1]
        return self.layouts[0] if self.layouts else None

    def _active_remote_canvas_app(self, spec: dict | None) -> tuple[str | None, int]:
        if not spec:
            return None, 30
        for w in spec.get("widgets") or []:
            if isinstance(w, dict) and w.get("type") == "remote_canvas" and w.get("app"):
                return str(w["app"]), int(w.get("fps", 30) or 30)
        return None, 30

    def _spec_needs_eq(self, spec: dict | None) -> bool:
        if not spec:
            return False
        if spec.get("eq_stream"):
            return True
        return any(isinstance(w, dict) and w.get("type") == "spectrum" for w in (spec.get("widgets") or []))

    # --- Lifecycle Callbacks ---

    def on_load_additional_fonts(self) -> None:
        self.fonts.load_fonts()

    def on_pre_new_frame(self) -> None:
        rp = hello_imgui.get_runner_params()

        # 1. Deferred theme switch (style stack is empty)
        if self._pending_theme is not None:
            self.settings.theme = self._pending_theme
            self._pending_theme = None
            self.theme = get_theme(self.settings.theme)
            self.theme.sync_runner_params(rp)
            self.theme.apply()
            self._sync_editor_palettes()
            self.settings.save()

        # 2. Deferred live font reload
        if self._pending_font_reload:
            self._pending_font_reload = False
            self.fonts.load_fonts()
            self.settings.save()

        # 3. Poll native file dialog non-blockingly
        if self._file_dialog is not None and self._file_dialog.ready(0):
            res = self._file_dialog.result()
            target = self._file_dialog_target
            self._file_dialog = None
            self._file_dialog_target = ""
            if res:
                chosen = res[0]
                if target == "ui":
                    self.draft_ui_font_path = chosen
                elif target == "mono":
                    self.draft_mono_font_path = chosen

        now = time.monotonic()

        # 4. Auto-cycle preview
        if self.auto_cycle and self.layouts and (now - self._last_cycle_t >= 4.0):
            self._last_cycle_t = now
            self.preview_override_spec = None
            self.current_page = (self.current_page % len(self.layouts)) + 1

        # 5. Poll telemetry snapshot (~400ms)
        if now - self._last_state_poll >= 0.40:
            self._last_state_poll = now
            self._state_snap = self.backend.get_snapshot(page=self.current_page, full_mode=True)

        # 6. Active remote_canvas / EQ fast updates + dynamic GIL-free idle boost
        spec = self._active_spec()
        rc_app, rc_fps = self._active_remote_canvas_app(spec)
        needs_eq = self._spec_needs_eq(spec)
        busy = bool(rc_app or needs_eq or self._file_dialog is not None)
        rp.fps_idling.enable_idling = not busy

        if rc_app:
            interval = 1.0 / max(10, min(60, rc_fps))
            if now - self._last_canvas_poll >= interval * 0.85:
                self._last_canvas_poll = now
                self._remote_cmds = self.backend.get_canvas_frame(rc_app)
        else:
            self._remote_cmds = None

        if needs_eq:
            self._eq_fast = self.backend.get_eq_fast()
        else:
            self._eq_fast = None

    def on_before_exit(self) -> None:
        self.backend.stop_http_server()

    # --- UI Helpers ---

    def _begin_styled_tab(self, label: str, tab_id: str, active_attr: str) -> bool:
        is_active = getattr(self, active_attr) == tab_id
        flags = 0
        if active_attr == "active_main_tab" and self._select_main_tab == tab_id:
            flags = imgui.TabItemFlags_.set_selected
            self._select_main_tab = None
            is_active = True
        if is_active:
            imgui.push_style_color(imgui.Col_.text, imgui.ImVec4(1.0, 1.0, 1.0, 1.0))
        opened = imgui.begin_tab_item(f"{label}###{tab_id}", None, flags)[0]
        if is_active:
            imgui.pop_style_color()
        if opened:
            setattr(self, active_attr, tab_id)
        return opened

    def _render_editor_with_full_line_highlight(self, ed: cte.TextEditor, title: str, size: imgui.ImVec2) -> None:
        if self.fonts.mono_font is not None:
            imgui.push_font(self.fonts.mono_font, self.settings.mono_font_size)
        p0 = imgui.get_cursor_screen_pos()
        ed.render(title, size, True)
        # Draw full-width translucent current-line band over the editor area
        try:
            cur = ed.get_main_cursor_position()
            sp = ed.doc_pos2_screen_pos(cur)
            lh = ed.get_line_height()
            p1 = imgui.ImVec2(p0.x + size.x, p0.y + size.y)
            if p0.y <= sp.y <= p1.y - lh * 0.5:
                dl = imgui.get_window_draw_list()
                dl.push_clip_rect(p0, p1, True)
                dl.add_rect_filled(
                    imgui.ImVec2(p0.x + 1, sp.y),
                    imgui.ImVec2(p1.x - 14, sp.y + lh),
                    self.theme.editor_cur_line,
                )
                dl.pop_clip_rect()
        except Exception:
            pass
        if self.fonts.mono_font is not None:
            imgui.pop_font()

    # --- Main GUI Frame ---

    def gui(self) -> None:
        vp = imgui.get_main_viewport()
        imgui.set_next_window_pos(vp.work_pos)
        imgui.set_next_window_size(vp.work_size)

        root_flags = (
            imgui.WindowFlags_.no_title_bar
            | imgui.WindowFlags_.no_resize
            | imgui.WindowFlags_.no_move
            | imgui.WindowFlags_.no_collapse
            | imgui.WindowFlags_.no_bring_to_front_on_focus
            | imgui.WindowFlags_.no_nav_focus
            | imgui.WindowFlags_.no_scrollbar
            | imgui.WindowFlags_.no_scroll_with_mouse
        )
        imgui.push_style_var(imgui.StyleVar_.window_rounding, 0.0)
        imgui.push_style_var(imgui.StyleVar_.window_border_size, 0.0)
        imgui.push_style_var(imgui.StyleVar_.window_padding, imgui.ImVec2(10.0, 8.0))
        imgui.begin("##PocketDeskRoot", None, root_flags)
        imgui.pop_style_var(3)

        style = imgui.get_style()
        bar_h = imgui.get_frame_height() + style.window_padding.y * 2 + 2
        status_h = imgui.get_text_line_height() + 12

        # 1. Top Toolbar
        self._draw_topbar(bar_h)

        # 2. Main Split Workspace (Left: 480x854 Phone Preview | Right: Studio Tabs)
        avail = imgui.get_content_region_avail()
        body_h = max(200.0, avail.y - status_h - style.item_spacing.y)
        # Dynamic left width so the 480x854 phone fits comfortably without scrollbars
        ideal_phone_h = max(320.0, body_h - 115.0)
        ideal_phone_w = ideal_phone_h * (VW / VH)
        left_w = max(280.0, min(420.0, ideal_phone_w + 28.0))

        no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
        imgui.begin_child("##LeftPreview", imgui.ImVec2(left_w, body_h), imgui.ChildFlags_.borders, no_scroll)
        self._draw_preview_column()
        imgui.end_child()

        imgui.same_line()
        imgui.begin_child("##RightStudio", imgui.ImVec2(0, body_h), imgui.ChildFlags_.borders, no_scroll)
        self._draw_studio_tabs()
        imgui.end_child()

        # 3. Bottom Status Bar
        self._draw_statusbar(status_h)

        # 4. Settings Modal & Toast Overlay
        self._draw_settings_modal()
        self._draw_toast(vp)

        imgui.end()

    # --- Topbar ---

    def _draw_topbar(self, bar_h: float) -> None:
        no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
        imgui.begin_child("##Topbar", imgui.ImVec2(0, bar_h), imgui.ChildFlags_.borders, no_scroll)

        # Brand + Server Status Badge
        imgui.align_text_to_frame_padding()
        imgui.text_colored(self.theme.accent, self._t("brand"))
        imgui.same_line()
        if self.backend.server_running:
            badge_col = self.theme.success
            badge_txt = f"● {self._t('online')} :{self.backend.port}"
        else:
            badge_col = self.theme.danger
            badge_txt = f"○ {self._t('offline')}"
        imgui.text_colored(badge_col, badge_txt)
        if imgui.is_item_hovered():
            imgui.set_tooltip(f"http://{self.backend.local_ip}:{self.backend.port}/")

        # Right-aligned controls (computed dynamically so nothing clips on font/lang change)
        style = imgui.get_style()
        pad_x = style.frame_padding.x * 2
        sp = style.item_spacing.x

        lbl_proc = self._t("proc_bar_on" if self.settings.show_proc_bar else "proc_bar_off")
        lbl_cycle = self._t("cycle_on" if self.auto_cycle else "cycle_off")
        lbl_theme = self._t("theme_light" if self.theme.name == "dark" else "theme_dark")
        lbl_refresh = self._t("refresh")
        lbl_settings = self._t("settings")

        btn_labels = ["中文", "日本語", "EN", lbl_proc, lbl_cycle, lbl_theme, lbl_refresh, lbl_settings]
        total_w = sum(imgui.calc_text_size(s).x + pad_x for s in btn_labels) + sp * (len(btn_labels) - 1) + 6
        avail_w = imgui.get_content_region_avail().x
        if avail_w > total_w:
            imgui.same_line(imgui.get_window_width() - total_w - style.window_padding.x)
        else:
            imgui.same_line()

        # Language switcher
        for code, lbl in (("zh", "中文"), ("ja", "日本語"), ("en", "EN")):
            if self.settings.lang == code:
                with accent_button(self.theme):
                    if imgui.button(lbl):
                        pass
            else:
                if imgui.button(lbl):
                    self.settings.lang = code
                    self.settings.save()
            imgui.same_line()

        # Proc bar toggle
        if imgui.button(lbl_proc):
            self.settings.show_proc_bar = not self.settings.show_proc_bar
            self.settings.save()
        imgui.same_line()

        # Auto-cycle toggle
        if self.auto_cycle:
            with accent_button(self.theme):
                if imgui.button(lbl_cycle):
                    self.auto_cycle = False
        else:
            if imgui.button(lbl_cycle):
                self.auto_cycle = True
                self._last_cycle_t = time.monotonic()
        imgui.same_line()

        # Theme toggle (deferred!)
        if imgui.button(lbl_theme):
            self._pending_theme = "light" if self.theme.name == "dark" else "dark"
        imgui.same_line()

        # Refresh All
        if imgui.button(lbl_refresh):
            self.refresh_all()
        imgui.same_line()

        # Settings
        with accent_button(self.theme):
            if imgui.button(lbl_settings):
                self.draft_ui_font_path = self.settings.ui_font_path
                self.draft_ui_font_size = self.settings.ui_font_size
                self.draft_mono_font_path = self.settings.mono_font_path
                self.draft_mono_font_size = self.settings.mono_font_size
                self.show_settings_modal = True
                self._open_settings_popup = True

        imgui.end_child()

    # --- Left Preview Column ---

    def _draw_preview_column(self) -> None:
        spec = self._active_spec()
        key_lbl = "0" if self.current_page == 10 else str(self.current_page)
        if self.preview_override_spec is not None:
            title = self.preview_override_title
        elif spec:
            title = f"{self._t('key_prefix')} [{key_lbl}] · {resolve_i18n(spec.get('name'), self.settings.lang)}"
        else:
            title = "..."

        # Header meta row
        imgui.text_colored(self.theme.accent, title)
        res_txt = self._t("res_live")
        res_w = imgui.calc_text_size(res_txt).x
        if imgui.get_content_region_avail().x > res_w + 16:
            imgui.same_line(imgui.get_window_width() - res_w - imgui.get_style().window_padding.x)
            imgui.text_colored(self.theme.text_muted, res_txt)

        rc_app, _ = self._active_remote_canvas_app(spec)
        footer_h = (imgui.get_frame_height() + 8) * (2 if rc_app else 1) + 6
        avail = imgui.get_content_region_avail()
        max_h = max(160.0, avail.y - footer_h)
        max_w = max(120.0, avail.x - 16.0)

        scale = min(max_w / VW, max_h / VH)
        rw = VW * scale
        rh = VH * scale
        pad_x = max(0.0, (avail.x - rw) * 0.5)

        imgui.set_cursor_pos_x(imgui.get_cursor_pos_x() + pad_x)
        p0 = imgui.get_cursor_screen_pos()
        dl = imgui.get_window_draw_list()

        # Phone bezel frame
        bezel = 6.0
        dl.add_rect_filled(
            imgui.ImVec2(p0.x - bezel, p0.y - bezel),
            imgui.ImVec2(p0.x + rw + bezel, p0.y + rh + bezel),
            self.theme.bezel_bg,
            14.0,
        )
        dl.add_rect(
            imgui.ImVec2(p0.x - bezel, p0.y - bezel),
            imgui.ImVec2(p0.x + rw + bezel, p0.y + rh + bezel),
            self.theme.bezel_border,
            rounding=14.0,
            thickness=2.0,
        )

        # Invisible button captures clicks on the phone preview canvas
        imgui.invisible_button("##PhoneCanvas", imgui.ImVec2(rw, rh))

        def _on_page(idx: int) -> None:
            self.preview_override_spec = None
            self.current_page = idx

        def _on_macro(key: str) -> None:
            ok, lbl, msg = self.backend.execute_macro(key)
            self.toast(f"[{key}] {msg}", err=not ok)

        self.renderer.render(
            dl=dl,
            ox=p0.x,
            oy=p0.y,
            rw=rw,
            rh=rh,
            spec=spec,
            state=self._state_snap,
            lang=self.settings.lang,
            ui_font=self.fonts.ui_font,
            mono_font=self.fonts.mono_font,
            current_page=self.current_page,
            page_count=len(self.layouts) or 10,
            is_override=self.preview_override_spec is not None,
            show_proc_bar=self.settings.show_proc_bar,
            remote_cmds=self._remote_cmds,
            eq_fast=self._eq_fast,
            on_click_page=_on_page,
            on_click_macro=_on_macro,
        )

        imgui.dummy(imgui.ImVec2(0, 6))

        # Page pills row (1..9, 0)
        count = max(1, min(10, len(self.layouts) or 10))
        sp = 3.0
        imgui.push_style_var(imgui.StyleVar_.item_spacing, imgui.ImVec2(sp, 4.0))
        pill_w = max(20.0, (imgui.get_content_region_avail().x - sp * (count - 1)) / count)
        for i in range(1, count + 1):
            if i > 1:
                imgui.same_line()
            lbl = "0" if i == 10 else str(i)
            is_cur = (self.preview_override_spec is None) and (self.current_page == i)
            if is_cur:
                with accent_button(self.theme):
                    if imgui.button(f"{lbl}##pill{i}", imgui.ImVec2(pill_w, 0)):
                        self.preview_override_spec = None
                        self.current_page = i
            else:
                if imgui.button(f"{lbl}##pill{i}", imgui.ImVec2(pill_w, 0)):
                    self.preview_override_spec = None
                    self.current_page = i
        imgui.pop_style_var()

        # Remote Canvas interactive keypad row when a Python game/animation is active
        if rc_app:
            imgui.dummy(imgui.ImVec2(0, 2))
            imgui.align_text_to_frame_padding()
            imgui.text_colored(self.theme.text_muted, self._t("ctrl_hint"))
            for act, lbl in (("left", "◀"), ("up", "▲"), ("down", "▼"), ("right", "▶"), ("ok", "OK"), ("reset", "RST")):
                imgui.same_line()
                if imgui.button(f"{lbl}##rc_{act}"):
                    self.backend.send_canvas_input(rc_app, act)

    # --- Right Studio Tabs ---

    def _draw_studio_tabs(self) -> None:
        if imgui.begin_tab_bar("##StudioTabs"):
            if self._begin_styled_tab(self._t("tab_slots"), "slots", "active_main_tab"):
                self._draw_tab_slots()
                imgui.end_tab_item()
            if self._begin_styled_tab(self._t("tab_ai"), "ai", "active_main_tab"):
                self._draw_tab_ai()
                imgui.end_tab_item()
            if self._begin_styled_tab(self._t("tab_config"), "config", "active_main_tab"):
                self._draw_tab_config()
                imgui.end_tab_item()
            if self._begin_styled_tab(self._t("tab_layout"), "layout", "active_main_tab"):
                self._draw_tab_json_editor()
                imgui.end_tab_item()
            imgui.end_tab_bar()

    # --- Tab 1: Key Slots (1-0) ---

    def _draw_tab_slots(self) -> None:
        imgui.text_colored(self.theme.text_muted, self._t("slots_hint"))
        with success_button(self.theme):
            if imgui.button(self._t("btn_save_slots")):
                ok, msg = self.backend.save_slots(self.slot_selections)
                if ok:
                    self.preview_override_spec = None
                    self.refresh_all(silent=True)
                    self.toast(self._t("saved"))
                else:
                    self.toast(msg, err=True)

        imgui.separator()
        imgui.begin_child("##SlotsScroll", imgui.ImVec2(0, 0), imgui.ChildFlags_.none)
        file_options = [d["file"] for d in self.dash_files]
        name_map = {d["file"]: resolve_i18n(d["name"], self.settings.lang) for d in self.dash_files}

        table_flags = (
            imgui.TableFlags_.row_bg
            | imgui.TableFlags_.borders_inner_h
            | imgui.TableFlags_.sizing_stretch_prop
        )
        if imgui.begin_table("##SlotsTable", 3, table_flags):
            imgui.table_setup_column("Key", imgui.TableColumnFlags_.width_fixed, 82.0)
            imgui.table_setup_column("Dashboard", imgui.TableColumnFlags_.width_stretch, 1.0)
            imgui.table_setup_column("Action", imgui.TableColumnFlags_.width_fixed, 150.0)

            for idx in range(10):
                key_lbl = "0" if idx == 9 else str(idx + 1)
                cur_file = self.slot_selections[idx] if idx < len(self.slot_selections) else ""
                imgui.table_next_row()
                imgui.table_next_column()
                imgui.align_text_to_frame_padding()
                imgui.text_colored(self.theme.accent, f"{self._t('key_prefix')} [{key_lbl}]")

                imgui.table_next_column()
                imgui.set_next_item_width(-1)
                preview_lbl = f"{cur_file}  —  {name_map.get(cur_file, '')}" if cur_file else "(None)"
                if imgui.begin_combo(f"##slot_combo_{idx}", preview_lbl):
                    for fn in file_options:
                        is_sel = fn == cur_file
                        item_lbl = f"{fn}  —  {name_map.get(fn, '')}"
                        if imgui.selectable(item_lbl, is_sel)[0]:
                            self.slot_selections[idx] = fn
                            _, obj = self.backend.read_dashboard_file(fn)
                            if obj:
                                self.preview_override_spec = obj
                                self.preview_override_title = f"{self._t('key_prefix')} [{key_lbl}] · {name_map.get(fn, fn)}"
                    imgui.end_combo()

                imgui.table_next_column()
                if imgui.button(f"{self._t('preview_btn')}##sp_{idx}"):
                    _, obj = self.backend.read_dashboard_file(cur_file)
                    if obj:
                        self.preview_override_spec = obj
                        self.preview_override_title = f"{self._t('key_prefix')} [{key_lbl}] · {name_map.get(cur_file, cur_file)}"
                imgui.same_line()
                if imgui.button(f"{self._t('edit_btn')}##se_{idx}"):
                    self.load_dash_into_editor(cur_file, preview=True)
                    self._select_main_tab = "layout"
            imgui.end_table()
        imgui.end_child()

    # --- Tab 2: AI Studio (Dashboard JSON + Python Live Canvas) ---

    def _draw_tab_ai(self) -> None:
        # Mode switch buttons
        if self.ai_mode == "dash":
            with accent_button(self.theme):
                imgui.button(self._t("ai_dash"))
        else:
            if imgui.button(self._t("ai_dash")):
                self.ai_mode = "dash"
        imgui.same_line()
        if self.ai_mode == "canvas":
            with accent_button(self.theme):
                imgui.button(self._t("ai_canvas"))
        else:
            if imgui.button(self._t("ai_canvas")):
                self.ai_mode = "canvas"

        imgui.separator()
        imgui.begin_child("##AiScroll", imgui.ImVec2(0, 0), imgui.ChildFlags_.none)
        if self.ai_mode == "dash":
            self._draw_ai_dash_mode()
        else:
            self._draw_ai_canvas_mode()
        imgui.end_child()

    def _draw_ai_dash_mode(self) -> None:
        # Step 1: Describe & Copy Prompt
        imgui.begin_child("##AiDashBox1", imgui.ImVec2(0, 0), imgui.ChildFlags_.borders | imgui.ChildFlags_.auto_resize_y)
        imgui.text_colored(self.theme.accent, self._t("ai_dash_h1"))
        for idx, (chip_key, idea_txt) in enumerate(DASHBOARD_CHIPS):
            if idx > 0:
                imgui.same_line()
            if imgui.button(f"{self._t(chip_key)}##dchip_{idx}"):
                self.ai_dash_idea = idea_txt
        _, self.ai_dash_idea = imgui.input_text_multiline(
            "##AiDashIdea", self.ai_dash_idea, imgui.ImVec2(-1, 64)
        )
        with accent_button(self.theme):
            if imgui.button(self._t("btn_copy_dash_prompt")):
                imgui.set_clipboard_text(build_dashboard_prompt(self.ai_dash_idea))
                self.toast(self._t("copied"))
        imgui.same_line()
        if imgui.button(self._t("btn_toggle_prompt")):
            self.ai_dash_show_prompt = not self.ai_dash_show_prompt
        if self.ai_dash_show_prompt:
            prompt_txt = build_dashboard_prompt(self.ai_dash_idea)
            imgui.input_text_multiline(
                "##AiDashPromptPrev",
                prompt_txt,
                imgui.ImVec2(-1, 140),
                imgui.InputTextFlags_.read_only,
            )
        imgui.end_child()

        imgui.dummy(imgui.ImVec2(0, 6))

        # Step 2: Paste AI Reply -> Extract -> Preview -> Save
        imgui.begin_child("##AiDashBox2", imgui.ImVec2(0, 0), imgui.ChildFlags_.borders | imgui.ChildFlags_.auto_resize_y)
        imgui.text_colored(self.theme.accent, self._t("ai_dash_h2"))
        if self.ai_dash_status:
            imgui.same_line()
            imgui.text_colored(self.theme.success, self.ai_dash_status)

        _, self.ai_dash_reply = imgui.input_text_multiline(
            "##AiDashReply", self.ai_dash_reply, imgui.ImVec2(-1, 95)
        )

        if imgui.button(self._t("btn_extract_json")):
            obj, err = extract_dashboard_json(self.ai_dash_reply)
            if obj is not None:
                pretty = json.dumps(obj, indent=2, ensure_ascii=False)
                self.ai_json_editor.set_text(pretty)
                self.preview_override_spec = obj
                self.preview_override_title = f"AI {self._t('preview_lbl')}: {resolve_i18n(obj.get('name'), self.settings.lang)}"
                self.ai_dash_status = f"OK ({len(obj.get('widgets', []))} widgets)"
                self.toast(self.ai_dash_status)
            else:
                self.ai_dash_status = err
                self.toast(err, err=True)

        imgui.same_line()
        imgui.set_next_item_width(200)
        _, self.ai_dash_filename = imgui.input_text("##AiSaveFn", self.ai_dash_filename)
        imgui.same_line()
        with success_button(self.theme):
            if imgui.button(self._t("btn_save_ai_dash")):
                raw = self.ai_json_editor.get_text().strip()
                if not raw and self.ai_dash_reply.strip():
                    obj, _ = extract_dashboard_json(self.ai_dash_reply)
                    if obj:
                        raw = json.dumps(obj, indent=2, ensure_ascii=False)
                ok, res = self.backend.save_dashboard_file(self.ai_dash_filename, raw)
                if ok:
                    self.refresh_all(silent=True)
                    self.toast(f"{self._t('saved')}: {res}")
                else:
                    self.toast(res, err=True)

        self._render_editor_with_full_line_highlight(
            self.ai_json_editor, "##AiJsonEditor", imgui.ImVec2(imgui.get_content_region_avail().x, 220)
        )
        imgui.end_child()

    def _draw_ai_canvas_mode(self) -> None:
        # Step 1: Describe Python Canvas Animation/Game
        imgui.begin_child("##AiPyBox1", imgui.ImVec2(0, 0), imgui.ChildFlags_.borders | imgui.ChildFlags_.auto_resize_y)
        imgui.text_colored(self.theme.accent, self._t("ai_py_h1"))
        for idx, (chip_key, app_id, dash_title, idea_txt) in enumerate(CANVAS_CHIPS):
            if idx > 0:
                imgui.same_line()
            if imgui.button(f"{self._t(chip_key)}##pchip_{idx}"):
                self.ai_py_app_id = app_id
                self.ai_py_dash_name = dash_title
                self.ai_py_idea = idea_txt
        _, self.ai_py_idea = imgui.input_text_multiline(
            "##AiPyIdea", self.ai_py_idea, imgui.ImVec2(-1, 56)
        )
        with accent_button(self.theme):
            if imgui.button(self._t("btn_copy_py_prompt")):
                imgui.set_clipboard_text(build_canvas_prompt(self.ai_py_idea))
                self.toast(self._t("copied"))
        imgui.same_line()
        if imgui.button(f"{self._t('btn_toggle_prompt')}##pyp"):
            self.ai_py_show_prompt = not self.ai_py_show_prompt
        if self.ai_py_show_prompt:
            imgui.input_text_multiline(
                "##AiPyPromptPrev",
                build_canvas_prompt(self.ai_py_idea),
                imgui.ImVec2(-1, 130),
                imgui.InputTextFlags_.read_only,
            )
        imgui.end_child()

        imgui.dummy(imgui.ImVec2(0, 6))

        # Step 2: Python Code Editor & Hot-Load
        imgui.begin_child("##AiPyBox2", imgui.ImVec2(0, 0), imgui.ChildFlags_.borders | imgui.ChildFlags_.auto_resize_y)
        imgui.text_colored(self.theme.accent, self._t("ai_py_h2"))
        if self.ai_py_status:
            imgui.same_line()
            imgui.text_colored(self.theme.success, self.ai_py_status)

        if imgui.button(self._t("btn_new_py")):
            self.ai_py_app_id = f"custom_{len(self.canvas_apps) + 1}"
            self.ai_py_dash_name = f"PY {self.ai_py_app_id}"
            self.py_editor.set_text(NEW_CANVAS_TEMPLATE)
        imgui.same_line()
        imgui.set_next_item_width(130)
        _, self.ai_py_app_id = imgui.input_text_with_hint("##PyAppId", self._t("lbl_app_id"), self.ai_py_app_id)
        imgui.same_line()
        imgui.set_next_item_width(150)
        _, self.ai_py_dash_name = imgui.input_text_with_hint("##PyDashName", self._t("lbl_dash_name"), self.ai_py_dash_name)
        imgui.same_line()
        _, self.ai_py_auto_dash = imgui.checkbox(self._t("lbl_auto_dash"), self.ai_py_auto_dash)
        imgui.same_line()
        with success_button(self.theme):
            if imgui.button(self._t("btn_hot_load_py")):
                self._hot_load_python_plugin()

        self._render_editor_with_full_line_highlight(
            self.py_editor, "##PyCodeEditor", imgui.ImVec2(imgui.get_content_region_avail().x, 260)
        )
        imgui.end_child()

        imgui.dummy(imgui.ImVec2(0, 6))

        # Step 3: Loaded Python Canvas Apps
        imgui.begin_child("##AiPyBox3", imgui.ImVec2(0, 0), imgui.ChildFlags_.borders | imgui.ChildFlags_.auto_resize_y)
        imgui.text_colored(self.theme.accent, self._t("ai_py_h3"))
        for app_info in self.canvas_apps:
            app_name = app_info["name"]
            is_builtin = bool(app_info.get("builtin"))
            tag = self._t("builtin_tag") if is_builtin else self._t("plugin_tag")
            if imgui.button(f"▶ {app_name} [{tag}]##play_{app_name}"):
                self._preview_canvas_app(app_name)
            if not is_builtin:
                imgui.same_line()
                if imgui.button(f"{self._t('edit_btn')}##editpy_{app_name}"):
                    src = self.backend.get_canvas_source(app_name)
                    if src:
                        self.ai_py_app_id = app_name
                        self.ai_py_dash_name = f"PY {app_name}"
                        self.py_editor.set_text(src)
                imgui.same_line()
                with danger_button(self.theme):
                    if imgui.button(f"{self._t('del_btn')}##delpy_{app_name}"):
                        ok, msg = self.backend.delete_canvas_plugin(app_name)
                        self.canvas_apps = self.backend.list_canvas_apps()
                        self.toast(msg, err=not ok)
        imgui.end_child()

    def _preview_canvas_app(self, app_name: str, title: str = "") -> None:
        t = title or f"PY {app_name}"
        self.preview_override_spec = {
            "name": t,
            "background": "#060910",
            "canvas_stream": app_name,
            "widgets": [
                {"type": "card", "x": 12, "y": 10, "w": 456, "h": 54, "r": 12, "fill": "#101624", "border": "#233352"},
                {"type": "text", "x": 26, "y": 44, "size": 21, "color": "#00E5FF", "bold": True, "mono": True, "text": t},
                {"type": "text", "x": 454, "y": 44, "size": 15, "color": "#30D158", "align": "right", "bold": True, "mono": True, "text": "{time_hm}"},
                {"type": "remote_canvas", "x": 12, "y": 74, "w": 456, "h": 720, "app": app_name, "fps": 30},
            ],
        }
        self.preview_override_title = f"{self._t('stream_lbl')}: {app_name}"

    def _hot_load_python_plugin(self) -> None:
        code = extract_python_code(self.py_editor.get_text())
        if not code.strip():
            self.toast("Empty Python code", err=True)
            return
        self.py_editor.set_text(code)
        ok, msg, dash_file = self.backend.load_canvas_plugin(
            self.ai_py_app_id or "custom_fx",
            code,
            self.ai_py_dash_name,
            self.ai_py_auto_dash,
        )
        if ok:
            self.ai_py_status = msg
            self.refresh_all(silent=True)
            clean_id = self.backend.canvas_hub.sanitize_app_name(self.ai_py_app_id or "custom_fx")
            self._preview_canvas_app(clean_id, self.ai_py_dash_name or f"PY {clean_id}")
            self.toast(f"{msg}" + (f" · {dash_file}" if dash_file else ""))
        else:
            self.ai_py_status = msg
            self.toast(msg, err=True)

    # --- Tab 3: Config & Macros ---

    def _draw_tab_config(self) -> None:
        # Top row: Weather City + Port + Save
        imgui.begin_child("##CfgHeader", imgui.ImVec2(0, 0), imgui.ChildFlags_.borders | imgui.ChildFlags_.auto_resize_y)
        imgui.text_colored(self.theme.text_muted, self._t("lbl_city"))
        imgui.set_next_item_width(260)
        _, self.cfg_city = imgui.input_text_with_hint("##CfgCity", self._t("ph_city"), self.cfg_city)
        imgui.same_line()
        imgui.set_next_item_width(110)
        _, self.cfg_port = imgui.input_int(self._t("lbl_port"), self.cfg_port, 0, 0)
        imgui.same_line()
        with success_button(self.theme):
            if imgui.button(self._t("btn_save_config")):
                cfg = self.backend.get_config()
                cfg["weather_city"] = self.cfg_city.strip()
                cfg["port"] = max(1024, min(65535, int(self.cfg_port)))
                cfg["keys"] = {}
                for k in KEY_ORDER:
                    entry = dict(self.cfg_keys[k])
                    if not entry.get("linux_target", "").strip():
                        entry.pop("linux_target", None)
                    cfg["keys"][k] = entry
                ok, msg = self.backend.save_config(cfg)
                if ok:
                    self.toast(self._t("saved"))
                else:
                    self.toast(msg, err=True)
        imgui.end_child()

        imgui.dummy(imgui.ImVec2(0, 4))
        os_name = "Windows" if self.backend.is_windows else "Linux"
        imgui.text_colored(self.theme.text_muted, f"{self._t('macro_hint')}  ({self._t('server_os')}{os_name})")

        imgui.begin_child("##MacrosScroll", imgui.ImVec2(0, 0), imgui.ChildFlags_.none)
        table_flags = (
            imgui.TableFlags_.row_bg
            | imgui.TableFlags_.borders_inner_h
            | imgui.TableFlags_.sizing_stretch_prop
        )
        if imgui.begin_table("##MacroTable", 7, table_flags):
            imgui.table_setup_column(self._t("col_key"), imgui.TableColumnFlags_.width_fixed, 74.0)
            imgui.table_setup_column(self._t("col_label"), imgui.TableColumnFlags_.width_fixed, 96.0)
            imgui.table_setup_column(self._t("col_type"), imgui.TableColumnFlags_.width_fixed, 86.0)
            imgui.table_setup_column(self._t("col_target"), imgui.TableColumnFlags_.width_stretch, 1.2)
            imgui.table_setup_column(self._t("col_linux"), imgui.TableColumnFlags_.width_stretch, 0.9)
            imgui.table_setup_column(self._t("col_color"), imgui.TableColumnFlags_.width_fixed, 82.0)
            imgui.table_setup_column(self._t("col_action"), imgui.TableColumnFlags_.width_fixed, 64.0)
            imgui.table_headers_row()

            for k in KEY_ORDER:
                m = self.cfg_keys[k]
                imgui.table_next_row()
                imgui.table_next_column()
                imgui.align_text_to_frame_padding()
                imgui.text_colored(hex_to_vec4(m["color"]), k)

                imgui.table_next_column()
                imgui.set_next_item_width(-1)
                _, m["label"] = imgui.input_text(f"##mlbl_{k}", m["label"])

                imgui.table_next_column()
                imgui.set_next_item_width(-1)
                if imgui.begin_combo(f"##mtype_{k}", m["type"]):
                    for mt in MACRO_TYPES:
                        if imgui.selectable(mt, m["type"] == mt)[0]:
                            m["type"] = mt
                    imgui.end_combo()

                imgui.table_next_column()
                imgui.set_next_item_width(-1)
                _, m["target"] = imgui.input_text(f"##mtgt_{k}", m["target"])

                imgui.table_next_column()
                imgui.set_next_item_width(-1)
                _, m["linux_target"] = imgui.input_text_with_hint(
                    f"##mlnx_{k}", self._t("same_as_win"), m["linux_target"]
                )

                imgui.table_next_column()
                imgui.set_next_item_width(-1)
                _, m["color"] = imgui.input_text(f"##mcol_{k}", m["color"])

                imgui.table_next_column()
                if imgui.button(f"{self._t('test_btn')}##mtest_{k}", imgui.ImVec2(-1, 0)):
                    ok, _, msg = self.backend.execute_macro(k)
                    self.toast(f"[{k}] {msg}", err=not ok)

            imgui.end_table()
        imgui.end_child()

    # --- Tab 4: JSON Layout Editor ---

    def _draw_tab_json_editor(self) -> None:
        # Toolbar row
        imgui.set_next_item_width(240)
        if imgui.begin_combo("##DashFileSelect", self.selected_dash_file or "(Select)"):
            for d in self.dash_files:
                fn = d["file"]
                lbl = f"{fn} — {resolve_i18n(d['name'], self.settings.lang)}"
                if imgui.selectable(lbl, fn == self.selected_dash_file)[0]:
                    self.load_dash_into_editor(fn, preview=True)
            imgui.end_combo()

        imgui.same_line()
        if imgui.button(self._t("btn_undo")) and self.json_editor.can_undo():
            self.json_editor.undo()
        imgui.same_line()
        if imgui.button(self._t("btn_redo")) and self.json_editor.can_redo():
            self.json_editor.redo()
        imgui.same_line()
        if imgui.button(self._t("btn_format_json")):
            try:
                obj = json.loads(self.json_editor.get_text())
                self.json_editor.set_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
                self.json_status = "Formatted OK"
                self.json_status_ok = True
            except Exception as e:
                self.json_status = f"JSON Error: {e}"
                self.json_status_ok = False
                self.toast(self.json_status, err=True)
        imgui.same_line()
        if imgui.button(self._t("btn_live_preview")):
            try:
                obj = json.loads(self.json_editor.get_text())
                self.preview_override_spec = obj
                self.preview_override_title = f"{self._t('preview_lbl')}: {self.selected_dash_file}"
                self.json_status = f"Previewing {self.selected_dash_file}"
                self.json_status_ok = True
            except Exception as e:
                self.json_status = f"JSON Error: {e}"
                self.json_status_ok = False
                self.toast(self.json_status, err=True)
        imgui.same_line()
        with success_button(self.theme):
            if imgui.button(self._t("btn_save_dash")):
                self._save_json_editor()

        # Ctrl+S shortcut
        io = imgui.get_io()
        if io.key_ctrl and imgui.is_key_pressed(imgui.Key.s, False):
            self._save_json_editor()

        avail = imgui.get_content_region_avail()
        footer_h = imgui.get_text_line_height() + 10
        ed_h = max(160.0, avail.y - footer_h)
        self._render_editor_with_full_line_highlight(
            self.json_editor, "##MainJsonEditor", imgui.ImVec2(avail.x, ed_h)
        )

        # Status strip
        imgui.text_colored(
            self.theme.success if self.json_status_ok else self.theme.danger,
            self.json_status,
        )
        hint = self._t("json_editor_hint")
        hw = imgui.calc_text_size(hint).x
        if imgui.get_content_region_avail().x > hw + 16:
            imgui.same_line(imgui.get_window_width() - hw - imgui.get_style().window_padding.x)
            imgui.text_colored(self.theme.text_muted, hint)

    def _save_json_editor(self) -> None:
        if not self.selected_dash_file:
            return
        raw = self.json_editor.get_text()
        ok, res = self.backend.save_dashboard_file(self.selected_dash_file, raw)
        if ok:
            self.json_status = f"Saved · {res}"
            self.json_status_ok = True
            self.refresh_all(silent=True)
            _, obj = self.backend.read_dashboard_file(res)
            if obj:
                self.preview_override_spec = obj
                self.preview_override_title = f"{self._t('preview_lbl')}: {res}"
            self.toast(f"{self._t('saved')}: {res}")
        else:
            self.json_status = f"Error: {res}"
            self.json_status_ok = False
            self.toast(res, err=True)

    # --- Settings Modal (Fonts + Server Info) ---

    def _draw_settings_modal(self) -> None:
        if self._open_settings_popup:
            imgui.open_popup(self._t("settings_title"))
            self._open_settings_popup = False

        imgui.set_next_window_size(imgui.ImVec2(700, 540), imgui.Cond_.appearing)
        opened, visible = imgui.begin_popup_modal(
            self._t("settings_title"), True, imgui.WindowFlags_.no_scrollbar
        )
        if not visible:
            self.show_settings_modal = False
        if not opened:
            return

        if imgui.begin_tab_bar("##SettingsTabs"):
            if self._begin_styled_tab(self._t("tab_fonts"), "fonts", "active_settings_tab"):
                self._draw_settings_fonts_tab()
                imgui.end_tab_item()
            if self._begin_styled_tab(self._t("tab_server"), "server", "active_settings_tab"):
                self._draw_settings_server_tab()
                imgui.end_tab_item()
            imgui.end_tab_bar()

        imgui.separator()
        if imgui.button(self._t("close"), imgui.ImVec2(100, 0)):
            imgui.close_current_popup()
            self.show_settings_modal = False

        imgui.end_popup()

    def _draw_settings_fonts_tab(self) -> None:
        avail_h = imgui.get_content_region_avail().y - imgui.get_frame_height() - 18
        no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
        imgui.begin_child("##FontsTabBody", imgui.ImVec2(0, max(160.0, avail_h)), imgui.ChildFlags_.none, no_scroll)

        # UI Font controls
        imgui.text_colored(self.theme.accent, self._t("ui_font"))
        imgui.set_next_item_width(-105)
        _, self.draft_ui_font_path = imgui.input_text_with_hint(
            "##UiFontPath", default_ui_font_path() or "Default", self.draft_ui_font_path
        )
        imgui.same_line()
        if imgui.button(f"{self._t('browse_font')}##bui", imgui.ImVec2(96, 0)):
            self._file_dialog = pfd.open_file("Select UI Font", "", ["Fonts", "*.ttf *.ttc *.otf"])
            self._file_dialog_target = "ui"
        imgui.set_next_item_width(220)
        _, self.draft_ui_font_size = imgui.slider_float(
            f"{self._t('font_size')}##uisz", self.draft_ui_font_size, 11.0, 32.0, "%.0f px"
        )

        imgui.dummy(imgui.ImVec2(0, 4))

        # Mono Font controls
        imgui.text_colored(self.theme.accent, self._t("mono_font"))
        imgui.set_next_item_width(-105)
        _, self.draft_mono_font_path = imgui.input_text_with_hint(
            "##MonoFontPath", default_mono_font_path() or "Default", self.draft_mono_font_path
        )
        imgui.same_line()
        if imgui.button(f"{self._t('browse_font')}##bmono", imgui.ImVec2(96, 0)):
            self._file_dialog = pfd.open_file("Select Monospace Font", "", ["Fonts", "*.ttf *.ttc *.otf"])
            self._file_dialog_target = "mono"
        imgui.set_next_item_width(220)
        _, self.draft_mono_font_size = imgui.slider_float(
            f"{self._t('font_size')}##monosz", self.draft_mono_font_size, 11.0, 32.0, "%.0f px"
        )

        imgui.dummy(imgui.ImVec2(0, 6))

        # Live CJK + English + ASCII preview strip
        imgui.begin_child("##FontPrev", imgui.ImVec2(0, 0), imgui.ChildFlags_.borders | imgui.ChildFlags_.auto_resize_y)
        imgui.text(self._t("font_preview"))
        if self.fonts.mono_font is not None:
            imgui.push_font(self.fonts.mono_font, self.settings.mono_font_size)
            imgui.text_colored(self.theme.accent, "0123456789 | CPU 42.5% | GPU 68°C | {time_hms}")
            imgui.pop_font()
        imgui.end_child()

        imgui.dummy(imgui.ImVec2(0, 6))

        # Installed system font picker
        imgui.set_next_item_width(240)
        _, self.font_search = imgui.input_text_with_hint("##FontSearch", self._t("search_font"), self.font_search)
        imgui.same_line()
        _, self.font_mono_only = imgui.checkbox(self._t("mono_only"), self.font_mono_only)
        imgui.same_line()
        with accent_button(self.theme):
            if imgui.button(self._t("apply_fonts")):
                self.settings.ui_font_path = self.draft_ui_font_path.strip()
                self.settings.ui_font_size = self.draft_ui_font_size
                self.settings.mono_font_path = self.draft_mono_font_path.strip()
                self.settings.mono_font_size = self.draft_mono_font_size
                self._pending_font_reload = True
                self.toast(self._t("apply_fonts") + " OK")
        imgui.same_line()
        if imgui.button(self._t("reset_fonts")):
            self.draft_ui_font_path = default_ui_font_path()
            self.draft_ui_font_size = 16.0
            self.draft_mono_font_path = default_mono_font_path()
            self.draft_mono_font_size = 15.0
            self.settings.ui_font_path = self.draft_ui_font_path
            self.settings.ui_font_size = self.draft_ui_font_size
            self.settings.mono_font_path = self.draft_mono_font_path
            self.settings.mono_font_size = self.draft_mono_font_size
            self._pending_font_reload = True

        q = self.font_search.strip().lower()
        filtered = [
            f for f in self.fonts.catalog
            if (not self.font_mono_only or f.is_mono)
            and (not q or q in f.name.lower() or q in os.path.basename(f.path).lower())
        ]

        imgui.begin_child("##FontCatalog", imgui.ImVec2(0, max(80.0, imgui.get_content_region_avail().y)), imgui.ChildFlags_.borders)
        clipper = imgui.ListClipper()
        clipper.begin(len(filtered))
        while clipper.step():
            for i in range(clipper.display_start, clipper.display_end):
                f = filtered[i]
                tag = "[Mono] " if f.is_mono else ""
                imgui.text(f"{tag}{f.name}")
                imgui.same_line(imgui.get_window_width() - 148)
                if imgui.small_button(f"UI##setui_{i}"):
                    self.draft_ui_font_path = f.path
                imgui.same_line()
                if imgui.small_button(f"Mono##setmn_{i}"):
                    self.draft_mono_font_path = f.path
        imgui.end_child()

        imgui.end_child()

    def _draw_settings_server_tab(self) -> None:
        avail_h = imgui.get_content_region_avail().y - imgui.get_frame_height() - 18
        imgui.begin_child("##ServerTabBody", imgui.ImVec2(0, max(160.0, avail_h)), imgui.ChildFlags_.none)

        imgui.text_colored(self.theme.accent, self._t("server_status"))
        if self.backend.server_running:
            imgui.text_colored(self.theme.success, f"● {self._t('online')} — Port {self.backend.port} (HTTP + UDP Discovery)")
        else:
            imgui.text_colored(self.theme.danger, f"○ {self._t('offline')} — {self.backend.server_error or 'Stopped'}")

        imgui.dummy(imgui.ImVec2(0, 8))
        lan_url = f"http://{self.backend.local_ip}:{self.backend.port}/"
        imgui.text_colored(self.theme.text_muted, self._t("lan_url"))
        imgui.set_next_item_width(-100)
        imgui.input_text("##LanUrl", lan_url, imgui.InputTextFlags_.read_only)
        imgui.same_line()
        if imgui.button(f"{self._t('copy_btn')}##cplan", imgui.ImVec2(90, 0)):
            imgui.set_clipboard_text(lan_url)
            self.toast(self._t("copied"))

        imgui.dummy(imgui.ImVec2(0, 6))
        adb_cmd = f"adb reverse tcp:{self.backend.port} tcp:{self.backend.port}"
        imgui.text_colored(self.theme.text_muted, self._t("usb_cmd"))
        imgui.set_next_item_width(-100)
        imgui.input_text("##AdbCmd", adb_cmd, imgui.InputTextFlags_.read_only)
        imgui.same_line()
        if imgui.button(f"{self._t('copy_btn')}##cpadb", imgui.ImVec2(90, 0)):
            imgui.set_clipboard_text(adb_cmd)
            self.toast(self._t("copied"))

        imgui.dummy(imgui.ImVec2(0, 12))
        with accent_button(self.theme):
            if imgui.button(self._t("open_web_btn")):
                webbrowser.open(f"http://127.0.0.1:{self.backend.port}/")

        imgui.end_child()

    # --- Status Bar & Toast ---

    def _draw_statusbar(self, status_h: float) -> None:
        no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
        imgui.begin_child("##StatusBar", imgui.ImVec2(0, status_h), imgui.ChildFlags_.none, no_scroll)
        lan = f"LAN: http://{self.backend.local_ip}:{self.backend.port}   |   USB: adb reverse tcp:{self.backend.port} tcp:{self.backend.port}"
        imgui.text_colored(self.theme.text_muted, lan)
        fps_txt = f"{imgui.get_io().framerate:.0f} FPS"
        fw = imgui.calc_text_size(fps_txt).x
        if imgui.get_content_region_avail().x > fw + 16:
            imgui.same_line(imgui.get_window_width() - fw - 12)
            imgui.text_colored(self.theme.text_muted, fps_txt)
        imgui.end_child()

    def _draw_toast(self, vp: imgui.Viewport) -> None:
        if not self._toast_msg or time.monotonic() > self._toast_until:
            return
        dl = imgui.get_foreground_draw_list()
        txt_sz = imgui.calc_text_size(self._toast_msg)
        pad_x, pad_y = 14.0, 9.0
        bw = txt_sz.x + pad_x * 2
        bh = txt_sz.y + pad_y * 2
        x1 = vp.work_pos.x + vp.work_size.x - 18.0
        y1 = vp.work_pos.y + vp.work_size.y - 34.0
        x0 = x1 - bw
        y0 = y1 - bh
        bg = imgui.color_convert_float4_to_u32(self.theme.bg_card)
        border = imgui.color_convert_float4_to_u32(self.theme.danger if self._toast_err else self.theme.success)
        tc = imgui.color_convert_float4_to_u32(self.theme.text)
        dl.add_rect_filled(imgui.ImVec2(x0, y0), imgui.ImVec2(x1, y1), bg, 8.0)
        dl.add_rect(imgui.ImVec2(x0, y0), imgui.ImVec2(x1, y1), border, rounding=8.0, thickness=2.0)
        dl.add_text(imgui.ImVec2(x0 + pad_x, y0 + pad_y), tc, self._toast_msg)


def build_runner_params(app: PocketDeskDesktopApp) -> hello_imgui.RunnerParams:
    rp = hello_imgui.RunnerParams()
    rp.app_window_params.window_title = "PocketDesk Studio"
    rp.app_window_params.window_geometry.size = (1320, 860)
    rp.imgui_window_params.default_imgui_window_type = (
        hello_imgui.DefaultImGuiWindowType.no_default_window
    )
    rp.ini_folder_type = hello_imgui.IniFolderType.app_user_config_folder
    rp.ini_filename = "pocketdesk_studio.ini"

    app.theme.sync_runner_params(rp)
    rp.callbacks.load_additional_fonts = app.on_load_additional_fonts
    rp.callbacks.setup_imgui_style = app.theme.apply
    rp.callbacks.pre_new_frame = app.on_pre_new_frame
    rp.callbacks.show_gui = app.gui
    rp.callbacks.before_exit = app.on_before_exit

    rp.fps_idling.enable_idling = True
    rp.fps_idling.fps_idle = 8.0
    rp.fps_idling.time_active_after_last_event = 0.5
    rp.fps_idling.fps_max = 60.0
    return rp


def run_desktop_app(start_server: bool = True) -> None:
    app = PocketDeskDesktopApp(start_server=start_server)
    rp = build_runner_params(app)
    asyncio.run(immapp.run_async(rp))
