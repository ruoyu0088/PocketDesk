"""PocketDesk Desktop Studio — Native frameless Windows desktop app built with imgui-kit."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time
import webbrowser

from imgui_bundle import imgui
from imgui_kit import (
    Card,
    CodeEditor,
    CommandContext,
    CommandItem,
    CommandPalette,
    DesktopApp,
    FormGrid,
    IconButton,
    ModalDialog,
    SplitPane,
    StatusBadge,
    StatusBar,
    TabControl,
    TabItem,
    Toolbar,
    ToolbarButton,
    ToolbarCombo,
    accent_button,
    copy_text,
    danger_button,
    hex_to_vec4,
    list_themes,
    success_button,
    u32,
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
from .i18n import resolve_i18n, tr
from .preview_renderer import KEY_ORDER, PreviewRenderer, VH, VW

MACRO_TYPES = ["app", "url", "cmd", "media", "hotkey"]
LANG_CODES = ["zh", "ja", "en"]
LANG_LABELS = ["中文", "日本語", "EN"]

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
ICON_PNG_PATH = ASSETS_DIR / "pocketdesk_icon.png"
ICON_ICO_PATH = ASSETS_DIR / "pocketdesk_icon.ico"
PC_DIR = Path(__file__).resolve().parent.parent
LAUNCHER_PATH = PC_DIR / "pocketdesk_app.py"


class PocketDeskDesktopApp(DesktopApp):
    """Frameless Win11 desktop studio for PocketDesk powered by imgui-kit."""

    def __init__(self, start_server: bool = True, expose_external_commands: bool = True) -> None:
        super().__init__(
            app_id="PocketDesk.DesktopStudio",
            title="PocketDesk",
            window_title="PocketDesk Studio",
            size=(1340, 860),
            min_size=(960, 640),
            icon_path=str(ICON_PNG_PATH) if ICON_PNG_PATH.is_file() else "",
            ico_path=str(ICON_ICO_PATH) if ICON_ICO_PATH.is_file() else "",
            default_theme="dark",
            settings_defaults={
                "lang": "zh",
                "show_proc_bar": True,
                "split_w": 370.0,
            },
            fps_idle=8.0,
            fps_max=60.0,
            ini_filename="pocketdesk_studio.ini",
            show_theme_button=True,
            show_font_button=True,
            single_instance=expose_external_commands,
        )

        self.backend = PocketDeskBackend(start_server=start_server)
        self.renderer = PreviewRenderer()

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

        # Telemetry & stream caches
        self._state_snap: dict = {}
        self._eq_fast: dict | None = None
        self._remote_cmds: list | None = None
        self._last_state_poll: float = 0.0
        self._last_canvas_poll: float = 0.0

        # Config & Macros buffers
        self.cfg_city: str = ""
        self.cfg_port: int = self.backend.port
        self.cfg_keys: dict[str, dict] = {}
        self.slot_selections: list[str] = [""] * 10

        # JSON Editor (imgui-kit CodeEditor)
        self.selected_dash_file: str = ""
        self.json_status: str = "Ready"
        self.json_status_ok: bool = True
        self.json_editor = CodeEditor(
            "##MainJsonEditor",
            language="JSON",
            tab_size=2,
            show_toolbar=False,
            on_save=lambda _txt: self._save_json_editor(),
        )

        # AI Studio state
        self.ai_mode: str = "dash"  # "dash" | "canvas"
        self.ai_dash_idea: str = ""
        self.ai_dash_show_prompt: bool = False
        self.ai_dash_reply: str = ""
        self.ai_dash_filename: str = "20_ai_custom.json"
        self.ai_dash_status: str = ""
        self.ai_json_editor = CodeEditor(
            "##AiJsonEditor",
            language="JSON",
            tab_size=2,
            show_toolbar=False,
        )

        self.ai_py_idea: str = ""
        self.ai_py_show_prompt: bool = False
        self.ai_py_app_id: str = "custom_fx"
        self.ai_py_dash_name: str = "PY Custom FX"
        self.ai_py_auto_dash: bool = True
        self.ai_py_status: str = ""
        self.py_editor = CodeEditor(
            "##PyCodeEditor",
            text=NEW_CANVAS_TEMPLATE,
            language="Python",
            tab_size=4,
            show_toolbar=False,
            on_save=lambda _txt: self._hot_load_python_plugin(),
        )

        # Titlebar Main Tabs (rendered as pills in topbar left!)
        self.main_tabs = TabControl(
            "##StudioTabs",
            [
                TabItem("slots", lambda: self._t("tab_slots"), self._draw_tab_slots),
                TabItem("ai", lambda: self._t("tab_ai"), self._draw_tab_ai),
                TabItem("config", lambda: self._t("tab_config"), self._draw_tab_config),
                TabItem("layout", lambda: self._t("tab_layout"), self._draw_tab_json_editor),
            ],
            active_key="slots",
        )

        # Resizable SplitPane: Left 480x854 Live Phone Preview | Right Studio Content
        self.split = SplitPane(
            "##MainSplit",
            self._draw_preview_column,
            lambda: self.main_tabs.render_content(bordered=False),
            orientation="horizontal",
            size=float(self.settings.get("split_w", 370.0)),
            fixed_pane="first",
            min_size=270.0,
            max_size=500.0,
            min_other=420.0,
            bordered=True,
            on_resize=lambda sz: self.settings.set("split_w", float(sz)),
        )

        # Server Info Modal
        self.server_modal = ModalDialog(
            "##ServerModal",
            lambda: self._t("tab_server"),
            self._draw_server_modal_body,
            size=(560.0, 0.0),
            confirm_label="OK",
            show_cancel=False,
        )

        # Bilingual Ctrl+K Command Palette & External Command Bus
        self._expose_external_commands = bool(expose_external_commands)
        self.command_palette = CommandPalette(
            "##PocketDeskCommandPalette",
            commands=(),
            ctrl_k_shortcut=True,
            pinyin_search=True,
            width=600.0,
            max_height=380.0,
        )

        # Titlebar Right Toolbar (before imgui-kit's built-in Theme / Font / Window buttons)
        self.topbar_toolbar = Toolbar(
            [
                StatusBadge(
                    lambda: (
                        f"{self._t('online')} :{self.backend.port}"
                        if self.backend.server_running
                        else self._t("offline")
                    ),
                    tone=lambda: "ok" if self.backend.server_running else "err",
                    tooltip=lambda: f"http://{self.backend.local_ip}:{self.backend.port}/",
                ),
                "|",
                ToolbarCombo(
                    "##LangCombo",
                    items=lambda: LANG_LABELS,
                    selected_index=lambda: LANG_CODES.index(self.get_ui_language()),
                    on_change=self._on_lang_combo_change,
                    width=82.0,
                ),
                ToolbarButton(
                    "##ProcBarBtn",
                    lambda: self._t("proc_bar_on" if self.show_proc_bar else "proc_bar_off"),
                    self._toggle_proc_bar,
                ),
                ToolbarButton(
                    "##CycleBtn",
                    lambda: self._t("cycle_on" if self.auto_cycle else "cycle_off"),
                    self._toggle_auto_cycle,
                    variant="default",
                ),
                IconButton(
                    "##CmdPaletteBtn",
                    "search",
                    self.command_palette.open,
                    tooltip="命令面板 / Command Palette (Ctrl+K)",
                ),
                IconButton(
                    "##RefreshBtn",
                    "refresh",
                    lambda: self.refresh_all(silent=False),
                    tooltip=lambda: self._t("refresh"),
                ),
                IconButton(
                    "##ServerBtn",
                    "settings",
                    self.server_modal.open,
                    tooltip=lambda: self._t("tab_server"),
                ),
            ],
            gap=5.0,
        )

        # Bottom StatusBar
        self.status_bar = StatusBar(
            "##PocketDeskStatusBar",
            text=lambda: (
                f"LAN: http://{self.backend.local_ip}:{self.backend.port}"
                f"   |   USB: adb reverse tcp:{self.backend.port} tcp:{self.backend.port}"
                f"   |   Ctrl+K"
            ),
            tone=lambda: "ok" if self.backend.server_running else "muted",
            right_items=[lambda: f"{imgui.get_io().framerate:.0f} FPS"],
        )

        # Initial data load & register bilingual commands
        self.refresh_all(silent=True)
        self.bind_command_palette(
            self.command_palette,
            expose_external=self._expose_external_commands,
            launch_argv=[sys.executable, str(LAUNCHER_PATH)],
            cwd=str(PC_DIR),
            app_name="PocketDesk Studio",
        )

    # --- Settings & Localization helpers ---

    @property
    def show_proc_bar(self) -> bool:
        return bool(self.settings.get("show_proc_bar", True))

    def get_ui_language(self) -> str:
        lang = str(self.settings.get("lang", "zh"))
        return lang if lang in LANG_CODES else "zh"

    def _t(self, key: str, **kwargs) -> str:
        return tr(self.get_ui_language(), key, **kwargs)

    def _on_lang_combo_change(self, idx: int, _text: str) -> None:
        if 0 <= idx < len(LANG_CODES):
            self.settings.set("lang", LANG_CODES[idx])
            self.save_settings()

    def _toggle_proc_bar(self) -> None:
        self.settings.set("show_proc_bar", not self.show_proc_bar)
        self.save_settings()

    def _toggle_auto_cycle(self) -> None:
        self.auto_cycle = not self.auto_cycle
        self._last_cycle_t = time.monotonic()

    # --- DesktopApp Shell Hooks ---

    def measure_topbar_left(self) -> float:
        return self.main_tabs.measure_tabs("pills")

    def render_topbar_left(self) -> None:
        self.main_tabs.render_tabs("pills")

    def measure_topbar_extra(self) -> float:
        return self.topbar_toolbar.measure_width()

    def render_topbar_extra(self) -> None:
        self.topbar_toolbar.render()

    def is_busy(self) -> bool:
        spec = self._active_spec()
        rc_app, _ = self._active_remote_canvas_app(spec)
        return bool(rc_app or self._spec_needs_eq(spec))

    def on_pre_new_frame(self) -> None:
        now = time.monotonic()

        # Auto-cycle preview
        if self.auto_cycle and self.layouts and (now - self._last_cycle_t >= 4.0):
            self._last_cycle_t = now
            self.preview_override_spec = None
            self.current_page = (self.current_page % len(self.layouts)) + 1

        # Poll telemetry snapshot (~400ms)
        if now - self._last_state_poll >= 0.40:
            self._last_state_poll = now
            self._state_snap = self.backend.get_snapshot(page=self.current_page, full_mode=True)

        # Active remote_canvas / EQ fast updates
        spec = self._active_spec()
        rc_app, rc_fps = self._active_remote_canvas_app(spec)
        if rc_app:
            interval = 1.0 / max(10, min(60, rc_fps))
            if now - self._last_canvas_poll >= interval * 0.85:
                self._last_canvas_poll = now
                self._remote_cmds = self.backend.get_canvas_frame(rc_app)
        else:
            self._remote_cmds = None

        if self._spec_needs_eq(spec):
            self._eq_fast = self.backend.get_eq_fast()
        else:
            self._eq_fast = None

    def on_before_exit(self) -> None:
        self.backend.stop_http_server()

    def render_body(self) -> None:
        sb_h = self.status_bar.measure_height()
        body_h = max(160.0, imgui.get_content_region_avail().y - sb_h - imgui.get_style().item_spacing.y)
        self.split.render(0.0, body_h)
        self.status_bar.render(height=sb_h)

    def render_modals(self) -> None:
        self.server_modal.render()
        self.command_palette.render()

    # --- Bilingual Ctrl+K & External Command Bus Catalog ---

    def _rebuild_commands(self) -> None:
        """Build the full Chinese/English bilingual command list for Ctrl+K and external IPC."""
        cmds: list[CommandItem] = [
            # Navigation
            CommandItem(
                "tab.slots",
                "切换标签：按键分配 (1-0) / Switch Tab: Key Slots (1-0)",
                lambda: self.main_tabs.select("slots"),
                category="导航 / Navigation",
                keywords="tab slots keys dashboard 按键 分配 槽位 仪表盘",
            ),
            CommandItem(
                "tab.ai",
                "切换标签：AI 创作工坊 / Switch Tab: AI Studio",
                lambda: self.main_tabs.select("ai"),
                category="导航 / Navigation",
                keywords="tab ai studio prompt generate 创作 工坊 生成",
            ),
            CommandItem(
                "tab.ai.dash",
                "AI 工坊：设计仪表盘 (JSON) / AI Studio: Dashboard Designer (JSON)",
                self._cmd_open_ai_dash,
                category="导航 / Navigation",
                keywords="ai json dashboard design 设计 仪表盘",
            ),
            CommandItem(
                "tab.ai.canvas",
                "AI 工坊：Python 实时动画 / AI Studio: Python Live Canvas",
                self._cmd_open_ai_canvas,
                category="导航 / Navigation",
                keywords="ai python canvas game animation 实时 动画 游戏 长连接",
            ),
            CommandItem(
                "tab.config",
                "切换标签：配置与快捷键 / Switch Tab: Settings & Macros",
                lambda: self.main_tabs.select("config"),
                category="导航 / Navigation",
                keywords="tab config settings macro weather port 配置 快捷键 宏 天气 端口",
            ),
            CommandItem(
                "tab.layout",
                "切换标签：JSON 编辑器 / Switch Tab: JSON Editor",
                lambda: self.main_tabs.select("layout"),
                category="导航 / Navigation",
                keywords="tab json editor layout code 编辑 布局 代码",
            ),
            # Phone Remote Page Control (External Command Bus + Ctrl+K)
            CommandItem(
                "phone.page.goto",
                "切换手机页面 (1-9 / 0 / next / prev) / Switch Phone Page (1-9 / 0 / next / prev)",
                self._cmd_phone_page_arg,
                category="手机控制 / Phone Control",
                keywords="phone remote switch page slot next prev 手机 遥控 切换 页面 翻页",
                ask_args=True,
                args_hint="1-9, 0, next, prev",
            ),
            CommandItem(
                "phone.page.next",
                "手机下一页 / Next Phone Page",
                lambda: self._switch_phone_page("next"),
                category="手机控制 / Phone Control",
                keywords="phone next page right forward 手机 下一页 翻页",
            ),
            CommandItem(
                "phone.page.prev",
                "手机上一页 / Previous Phone Page",
                lambda: self._switch_phone_page("prev"),
                category="手机控制 / Phone Control",
                keywords="phone prev previous page left back 手机 上一页 翻页",
            ),
            CommandItem(
                "phone.page.sync_current",
                "将当前预览页同步到手机 / Push Current Preview Page to Phone",
                lambda: self._switch_phone_page(self.current_page),
                category="手机控制 / Phone Control",
                keywords="phone sync push current preview page 手机 同步 推送 当前 页面",
            ),
            # Preview & Page Switching
            CommandItem(
                "page.goto",
                "切换预览页码 (1-9 / 0) / Switch Preview Slot (1-9 / 0)",
                self._cmd_goto_page,
                category="预览 / Preview",
                keywords="page slot switch preview 页码 切换 预览 仪表盘",
                ask_args=True,
                args_hint="1-9 or 0",
            ),
            CommandItem(
                "dashboard.preview",
                "按名称预览仪表盘 / Preview Dashboard by Name",
                self._cmd_preview_dashboard_arg,
                category="预览 / Preview",
                keywords="dashboard preview file json 仪表盘 预览 文件",
                ask_args=True,
                args_hint="filename or keyword (e.g. weather / 01_cyber_grid.json)",
            ),
            CommandItem(
                "view.toggle_cycle",
                "切换自动轮播预览 / Toggle Auto-Cycle Preview",
                self._toggle_auto_cycle,
                category="视图 / View",
                keywords="cycle auto preview carousel 自动 轮播 预览",
            ),
            CommandItem(
                "view.toggle_proc_bar",
                "切换进程百分比条 / Toggle Process Percentage Bars",
                self._toggle_proc_bar,
                category="视图 / View",
                keywords="process bar cpu toggle 进程 百分比 进度条",
            ),
            # Editor Actions
            CommandItem(
                "editor.format",
                "格式化当前 JSON / Format Current JSON",
                self._cmd_format_json,
                category="编辑 / Editor",
                keywords="format pretty json editor 格式化 整理",
            ),
            CommandItem(
                "editor.save",
                "保存并热重载当前 JSON / Save & Hot-Reload Current JSON",
                self._save_json_editor,
                category="编辑 / Editor",
                shortcut="Ctrl+S",
                keywords="save reload json hot 保存 热重载",
            ),
            CommandItem(
                "canvas.input",
                "向实时画布发送按键 / Send Input to Active Live Canvas",
                self._cmd_canvas_input_arg,
                category="画布 / Live Canvas",
                keywords="canvas input game control up down left right ok reset 画布 控制 按键 游戏",
                ask_args=True,
                args_hint="up | down | left | right | ok | reset",
            ),
            # Macro Runner
            CommandItem(
                "macro.run",
                "执行快捷键宏 / Execute Macro Key",
                self._cmd_run_macro_arg,
                category="快捷键宏 / Macros",
                keywords="macro execute run hotkey shortcut 宏 执行 快捷键",
                ask_args=True,
                args_hint="F1..F4, CALL, STAR, POUND, VOL_UP, VOL_DOWN",
            ),
            # Server & Connection
            CommandItem(
                "app.reload",
                "刷新所有布局与配置 / Reload All Layouts & Config",
                lambda: self.refresh_all(silent=False),
                category="服务 / Server",
                keywords="reload refresh layouts config 刷新 重载 布局 配置",
            ),
            CommandItem(
                "server.info",
                "查看服务与连接信息 / Show Server & Connection Info",
                self.server_modal.open,
                category="服务 / Server",
                keywords="server info lan usb adb port 服务 连接 地址 端口",
            ),
            CommandItem(
                "server.open_web",
                "在浏览器打开 Web Studio / Open Web Studio in Browser",
                lambda: webbrowser.open(f"http://127.0.0.1:{self.backend.port}/"),
                category="服务 / Server",
                keywords="web browser open studio 浏览器 打开 网页",
            ),
            CommandItem(
                "server.copy_lan",
                "复制局域网服务地址 / Copy LAN Server URL",
                self._cmd_copy_lan,
                category="服务 / Server",
                keywords="copy lan url ip address 复制 局域网 地址",
            ),
            CommandItem(
                "server.copy_adb",
                "复制 USB (ADB) 转发命令 / Copy USB ADB Reverse Command",
                self._cmd_copy_adb,
                category="服务 / Server",
                keywords="copy usb adb reverse forward 复制 转发 命令",
            ),
            # Appearance & Language
            CommandItem(
                "app.theme_picker",
                "打开主题选择器 / Open Theme Picker",
                self.open_theme_popup,
                category="外观 / Appearance",
                keywords="theme color dark light picker 主题 配色 暗色 亮色",
            ),
            CommandItem(
                "theme.set",
                "切换界面主题 / Switch UI Theme",
                self._cmd_set_theme_arg,
                category="外观 / Appearance",
                keywords="theme switch dark light nord dracula 主题 切换",
                ask_args=True,
                args_hint="dark | light | nord | dracula | ocean | ...",
            ),
            CommandItem(
                "app.fonts",
                "打开字体设置 / Open Font Settings",
                self.fonts.open_modal,
                category="外观 / Appearance",
                keywords="font size mono cjk settings 字体 字号 设置",
            ),
            CommandItem(
                "lang.zh",
                "切换语言：中文 / Switch Language: Chinese",
                lambda: self._cmd_set_lang("zh"),
                category="语言 / Language",
                keywords="language chinese zh 语言 中文 简体",
            ),
            CommandItem(
                "lang.en",
                "切换语言：English / Switch Language: English",
                lambda: self._cmd_set_lang("en"),
                category="语言 / Language",
                keywords="language english en 语言 英文 英语",
            ),
            CommandItem(
                "lang.ja",
                "切换语言：日本語 / Switch Language: Japanese",
                lambda: self._cmd_set_lang("ja"),
                category="语言 / Language",
                keywords="language japanese ja 语言 日语 日本語",
            ),
            CommandItem(
                "app.quit",
                "退出 PocketDesk Studio / Quit PocketDesk Studio",
                self.request_exit,
                category="应用 / Application",
                keywords="quit exit close 退出 关闭",
            ),
        ]

        def _bind0(fn, *args):
            return lambda: fn(*args)

        # Dynamic slot shortcuts (Keys 1..9, 0) — both PC Preview & Phone Remote Switch
        for idx, spec in enumerate(self.layouts[:10]):
            page_num = idx + 1
            key_lbl = "0" if page_num == 10 else str(page_num)
            name_zh = resolve_i18n(spec.get("name"), "zh")
            name_en = resolve_i18n(spec.get("name"), "en")
            bi_name = name_zh if name_zh == name_en else f"{name_zh} / {name_en}"
            cmds.append(
                CommandItem(
                    f"phone.page.slot.{key_lbl}",
                    f"切换手机到按键 [{key_lbl}]：{bi_name} / Switch Phone to Slot [{key_lbl}]",
                    _bind0(self._switch_phone_page, page_num),
                    category="手机控制 / Phone Control",
                    keywords=f"phone remote slot key page {key_lbl} {name_zh} {name_en} 手机 切换 按键 页面",
                )
            )
            cmds.append(
                CommandItem(
                    f"page.slot.{key_lbl}",
                    f"预览按键 [{key_lbl}]：{bi_name} / Preview Slot [{key_lbl}]",
                    _bind0(self._select_page, page_num),
                    category="预览 / Preview",
                    keywords=f"slot key page {key_lbl} {name_zh} {name_en} 按键 预览 仪表盘",
                )
            )

        # Dynamic Python 30FPS Live Canvas Apps
        for app_info in self.canvas_apps:
            app_name = str(app_info.get("name", "")).strip()
            if not app_name:
                continue
            cmds.append(
                CommandItem(
                    f"canvas.stream.{app_name}",
                    f"运行实时画布：{app_name} / Stream Live Canvas: {app_name}",
                    _bind0(self._preview_canvas_app, app_name),
                    category="画布 / Live Canvas",
                    keywords=f"canvas stream python game live {app_name} 画布 实时 动画 游戏",
                )
            )

        # Dynamic Macros
        for k in KEY_ORDER:
            m = self.cfg_keys.get(k)
            if not m:
                continue
            lbl = m.get("label") or k
            cmds.append(
                CommandItem(
                    f"macro.run.{k}",
                    f"执行宏 [{k}]：{lbl} / Run Macro [{k}]: {lbl}",
                    _bind0(self._execute_macro_with_toast, k),
                    category="快捷键宏 / Macros",
                    keywords=f"macro key {k} {lbl} {m.get('target', '')} 宏 快捷键 执行",
                )
            )

        self.command_palette.set_commands(cmds)
        if self._expose_external_commands:
            self.sync_external_commands()

    def _select_page(self, page_num: int) -> None:
        if not self.layouts:
            return
        self.preview_override_spec = None
        self.current_page = max(1, min(len(self.layouts), int(page_num)))

    def _switch_phone_page(self, target) -> None:
        page, seq = self.backend.set_phone_page(target)
        if page <= 0:
            self.toast(f"无效页码 / Invalid phone page: {target}", "warn")
            return
        self._select_page(page)
        key_lbl = "0" if page == 10 else str(page)
        spec = self.layouts[page - 1] if 1 <= page <= len(self.layouts) else None
        name = resolve_i18n(spec.get("name"), self.get_ui_language()) if spec else ""
        self.toast(f"手机切页 / Phone -> [{key_lbl}] {name} (#{seq})", "ok")

    def _cmd_phone_page_arg(self, ctx: CommandContext) -> None:
        raw = (ctx.args or "").strip()
        if not raw:
            self.toast("请提供页码 1-9 / 0 / next / prev / Specify 1-9, 0, next, or prev", "warn")
            return
        self._switch_phone_page(raw)

    def _execute_macro_with_toast(self, key: str) -> None:
        ok, _lbl, msg = self.backend.execute_macro(key)
        self.toast(f"[{key}] {msg}", "ok" if ok else "err")

    def _cmd_open_ai_dash(self) -> None:
        self.ai_mode = "dash"
        self.main_tabs.select("ai")

    def _cmd_open_ai_canvas(self) -> None:
        self.ai_mode = "canvas"
        self.main_tabs.select("ai")

    def _cmd_goto_page(self, ctx: CommandContext) -> None:
        raw = (ctx.args or "").strip()
        if raw == "0":
            self._select_page(10)
        elif raw.isdigit() and 1 <= int(raw) <= 10:
            self._select_page(int(raw))
        else:
            self.toast("请提供页码 1-9 或 0 / Specify slot 1-9 or 0", "warn")

    def _cmd_preview_dashboard_arg(self, ctx: CommandContext) -> None:
        q = (ctx.args or "").strip().lower()
        if not q:
            self.toast("请提供仪表盘名称或关键词 / Provide dashboard name or keyword", "warn")
            return
        for d in self.dash_files:
            fn = d["file"]
            n_zh = resolve_i18n(d["name"], "zh").lower()
            n_en = resolve_i18n(d["name"], "en").lower()
            if q == fn.lower() or q in fn.lower() or q in n_zh or q in n_en:
                _, obj = self.backend.read_dashboard_file(fn)
                if obj:
                    self.preview_override_spec = obj
                    self.preview_override_title = f"{self._t('preview_lbl')}: {fn}"
                    self.toast(f"预览 / Preview: {fn}", "ok")
                    return
        self.toast(f"未找到仪表盘 / Dashboard not found: {ctx.args}", "err")

    def _cmd_canvas_input_arg(self, ctx: CommandContext) -> None:
        action = (ctx.args or "").strip().lower()
        spec = self._active_spec()
        rc_app, _ = self._active_remote_canvas_app(spec)
        if not rc_app:
            self.toast("当前未运行 Python 实时画布 / No active Python live canvas", "warn")
            return
        if action not in ("up", "down", "left", "right", "ok", "reset"):
            self.toast("支持按键 / Valid actions: up, down, left, right, ok, reset", "warn")
            return
        ok = self.backend.send_canvas_input(rc_app, action)
        self.toast(f"{rc_app} <- {action}", "ok" if ok else "err")

    def _cmd_run_macro_arg(self, ctx: CommandContext) -> None:
        key = (ctx.args or "").strip().upper()
        if not key:
            self.toast("请提供宏按键 / Specify macro key (e.g. F1)", "warn")
            return
        self._execute_macro_with_toast(key)

    def _cmd_format_json(self) -> None:
        try:
            obj = json.loads(self.json_editor.text)
            self.json_editor.set_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", mark_clean=False)
            self.json_status = "Formatted OK"
            self.json_status_ok = True
            self.toast("JSON 已格式化 / JSON Formatted", "ok")
        except Exception as e:
            self.json_status = f"JSON Error: {e}"
            self.json_status_ok = False
            self.toast(self.json_status, "err")

    def _cmd_copy_lan(self) -> None:
        url = f"http://{self.backend.local_ip}:{self.backend.port}/"
        copy_text(url)
        self.toast(f"{self._t('copied')}: {url}", "ok")

    def _cmd_copy_adb(self) -> None:
        cmd = f"adb reverse tcp:{self.backend.port} tcp:{self.backend.port}"
        copy_text(cmd)
        self.toast(f"{self._t('copied')}: {cmd}", "ok")

    def _cmd_set_theme_arg(self, ctx: CommandContext) -> None:
        name = (ctx.args or "").strip().lower()
        available = list_themes()
        if name in available:
            self.request_theme(name)
            self.toast(f"主题 / Theme: {name}", "ok")
        else:
            self.open_theme_popup()

    def _cmd_set_lang(self, code: str) -> None:
        if code in LANG_CODES:
            self.settings.set("lang", code)
            self.save_settings()
            self.toast(f"语言 / Language: {code.upper()}", "ok")

    # --- Data Loading ---

    def refresh_all(self, silent: bool = False) -> None:
        payload = self.backend.get_layouts_payload()
        self.layouts = payload.get("pages") or []
        self.slot_files = self.backend.get_slot_files()
        self.dash_files = self.backend.list_dashboard_files()
        self.canvas_apps = self.backend.list_canvas_apps()

        self.slot_selections = list(self.slot_files[:10])
        while len(self.slot_selections) < 10:
            fallback = (
                self.dash_files[len(self.slot_selections)]["file"]
                if len(self.dash_files) > len(self.slot_selections)
                else (self.dash_files[0]["file"] if self.dash_files else "")
            )
            self.slot_selections.append(fallback)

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

        if not self.selected_dash_file and self.dash_files:
            self.load_dash_into_editor(self.dash_files[0]["file"], preview=False)

        self.ai_dash_filename = f"{len(self.dash_files) + 1:02d}_ai_custom.json"
        self._rebuild_commands()
        if not silent:
            self.toast(f"{self._t('refresh')} OK ({len(self.dash_files)})", "ok")

    def load_dash_into_editor(self, filename: str, preview: bool = True) -> None:
        raw, obj = self.backend.read_dashboard_file(filename)
        self.selected_dash_file = filename
        self.json_editor.set_text(raw, mark_clean=True)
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
        return any(
            isinstance(w, dict) and w.get("type") == "spectrum"
            for w in (spec.get("widgets") or [])
        )

    # --- Left Column: Live 480x854 Phone Preview ---

    def _draw_preview_column(self) -> None:
        lang = self.get_ui_language()
        spec = self._active_spec()
        key_lbl = "0" if self.current_page == 10 else str(self.current_page)
        if self.preview_override_spec is not None:
            title = self.preview_override_title
        elif spec:
            title = f"{self._t('key_prefix')} [{key_lbl}] · {resolve_i18n(spec.get('name'), lang)}"
        else:
            title = "..."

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

        # Phone bezel
        bezel = 6.0
        bezel_bg = u32(hex_to_vec4("#03060C" if self.theme.is_dark else "#1E293B"))
        bezel_bd = u32(self.theme.border)
        dl.add_rect_filled(
            imgui.ImVec2(p0.x - bezel, p0.y - bezel),
            imgui.ImVec2(p0.x + rw + bezel, p0.y + rh + bezel),
            bezel_bg,
            14.0,
        )
        dl.add_rect(
            imgui.ImVec2(p0.x - bezel, p0.y - bezel),
            imgui.ImVec2(p0.x + rw + bezel, p0.y + rh + bezel),
            bezel_bd,
            rounding=14.0,
            thickness=2.0,
        )

        imgui.invisible_button("##PhoneCanvas", imgui.ImVec2(rw, rh))

        def _on_page(idx: int) -> None:
            self.preview_override_spec = None
            self.current_page = idx

        def _on_macro(key: str) -> None:
            ok, _lbl, msg = self.backend.execute_macro(key)
            self.toast(f"[{key}] {msg}", "ok" if ok else "err")

        self.renderer.render(
            dl=dl,
            ox=p0.x,
            oy=p0.y,
            rw=rw,
            rh=rh,
            spec=spec,
            state=self._state_snap,
            lang=lang,
            ui_font=self.fonts.ui_font,
            mono_font=self.fonts.mono_font,
            current_page=self.current_page,
            page_count=len(self.layouts) or 10,
            is_override=self.preview_override_spec is not None,
            show_proc_bar=self.show_proc_bar,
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

        # Interactive remote_canvas D-pad controls
        if rc_app:
            imgui.dummy(imgui.ImVec2(0, 2))
            imgui.align_text_to_frame_padding()
            imgui.text_colored(self.theme.text_muted, self._t("ctrl_hint"))
            for act, lbl in (("left", "◀"), ("up", "▲"), ("down", "▼"), ("right", "▶"), ("ok", "OK"), ("reset", "RST")):
                imgui.same_line()
                if imgui.button(f"{lbl}##rc_{act}"):
                    self.backend.send_canvas_input(rc_app, act)

    # --- Tab 1: Key Slots (1-0) ---

    def _draw_tab_slots(self) -> None:
        lang = self.get_ui_language()
        imgui.text_colored(self.theme.text_muted, self._t("slots_hint"))
        with success_button(self.theme):
            if imgui.button(self._t("btn_save_slots")):
                ok, msg = self.backend.save_slots(self.slot_selections)
                if ok:
                    self.preview_override_spec = None
                    self.refresh_all(silent=True)
                    self.toast(self._t("saved"), "ok")
                else:
                    self.toast(msg, "err")

        imgui.separator()
        imgui.begin_child("##SlotsScroll", imgui.ImVec2(0, 0), imgui.ChildFlags_.none)
        file_options = [d["file"] for d in self.dash_files]
        name_map = {d["file"]: resolve_i18n(d["name"], lang) for d in self.dash_files}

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
                        item_lbl = f"{fn}  —  {name_map.get(fn, '')}"
                        if imgui.selectable(item_lbl, fn == cur_file)[0]:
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
                    self.main_tabs.select("layout")
            imgui.end_table()
        imgui.end_child()

    # --- Tab 2: AI Studio ---

    def _draw_tab_ai(self) -> None:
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
        lang = self.get_ui_language()
        with Card("##AiDashBox1", self._t("ai_dash_h1")):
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
                    copy_text(build_dashboard_prompt(self.ai_dash_idea))
                    self.toast(self._t("copied"), "ok")
            imgui.same_line()
            if imgui.button(self._t("btn_toggle_prompt")):
                self.ai_dash_show_prompt = not self.ai_dash_show_prompt
            if self.ai_dash_show_prompt:
                imgui.input_text_multiline(
                    "##AiDashPromptPrev",
                    build_dashboard_prompt(self.ai_dash_idea),
                    imgui.ImVec2(-1, 140),
                    imgui.InputTextFlags_.read_only,
                )

        imgui.dummy(imgui.ImVec2(0, 6))

        with Card("##AiDashBox2", self._t("ai_dash_h2")):
            if self.ai_dash_status:
                imgui.text_colored(self.theme.green, self.ai_dash_status)
            _, self.ai_dash_reply = imgui.input_text_multiline(
                "##AiDashReply", self.ai_dash_reply, imgui.ImVec2(-1, 90)
            )
            if imgui.button(self._t("btn_extract_json")):
                obj, err = extract_dashboard_json(self.ai_dash_reply)
                if obj is not None:
                    pretty = json.dumps(obj, indent=2, ensure_ascii=False)
                    self.ai_json_editor.set_text(pretty, mark_clean=True)
                    self.preview_override_spec = obj
                    self.preview_override_title = f"AI {self._t('preview_lbl')}: {resolve_i18n(obj.get('name'), lang)}"
                    self.ai_dash_status = f"OK ({len(obj.get('widgets', []))} widgets)"
                    self.toast(self.ai_dash_status, "ok")
                else:
                    self.ai_dash_status = err
                    self.toast(err, "err")
            imgui.same_line()
            imgui.set_next_item_width(200)
            _, self.ai_dash_filename = imgui.input_text("##AiSaveFn", self.ai_dash_filename)
            imgui.same_line()
            with success_button(self.theme):
                if imgui.button(self._t("btn_save_ai_dash")):
                    raw = self.ai_json_editor.text.strip()
                    if not raw and self.ai_dash_reply.strip():
                        obj, _ = extract_dashboard_json(self.ai_dash_reply)
                        if obj:
                            raw = json.dumps(obj, indent=2, ensure_ascii=False)
                    ok, res = self.backend.save_dashboard_file(self.ai_dash_filename, raw)
                    if ok:
                        self.refresh_all(silent=True)
                        self.toast(f"{self._t('saved')}: {res}", "ok")
                    else:
                        self.toast(res, "err")

            self.ai_json_editor.render(width=-1.0, height=220.0)

    def _draw_ai_canvas_mode(self) -> None:
        with Card("##AiPyBox1", self._t("ai_py_h1")):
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
                    copy_text(build_canvas_prompt(self.ai_py_idea))
                    self.toast(self._t("copied"), "ok")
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

        imgui.dummy(imgui.ImVec2(0, 6))

        with Card("##AiPyBox2", self._t("ai_py_h2")):
            if self.ai_py_status:
                imgui.text_colored(self.theme.green, self.ai_py_status)
            if imgui.button(self._t("btn_new_py")):
                self.ai_py_app_id = f"custom_{len(self.canvas_apps) + 1}"
                self.ai_py_dash_name = f"PY {self.ai_py_app_id}"
                self.py_editor.set_text(NEW_CANVAS_TEMPLATE, mark_clean=True)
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

            self.py_editor.render(width=-1.0, height=260.0)

        imgui.dummy(imgui.ImVec2(0, 6))

        with Card("##AiPyBox3", self._t("ai_py_h3")):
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
                            self.py_editor.set_text(src, mark_clean=True)
                    imgui.same_line()
                    with danger_button(self.theme):
                        if imgui.button(f"{self._t('del_btn')}##delpy_{app_name}"):
                            ok, msg = self.backend.delete_canvas_plugin(app_name)
                            self.canvas_apps = self.backend.list_canvas_apps()
                            self.toast(msg, "ok" if ok else "err")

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
        code = extract_python_code(self.py_editor.text)
        if not code.strip():
            self.toast("Empty Python code", "err")
            return
        self.py_editor.set_text(code, mark_clean=True)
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
            self.toast(f"{msg}" + (f" · {dash_file}" if dash_file else ""), "ok")
        else:
            self.ai_py_status = msg
            self.toast(msg, "err")

    # --- Tab 3: Config & Macros ---

    def _draw_tab_config(self) -> None:
        with Card("##CfgHeader"):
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
                        self._rebuild_commands()
                    self.toast(self._t("saved") if ok else msg, "ok" if ok else "err")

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
                    self.toast(f"[{k}] {msg}", "ok" if ok else "err")

            imgui.end_table()
        imgui.end_child()

    # --- Tab 4: JSON Layout Editor ---

    def _draw_tab_json_editor(self) -> None:
        lang = self.get_ui_language()
        imgui.set_next_item_width(240)
        if imgui.begin_combo("##DashFileSelect", self.selected_dash_file or "(Select)"):
            for d in self.dash_files:
                fn = d["file"]
                lbl = f"{fn} — {resolve_i18n(d['name'], lang)}"
                if imgui.selectable(lbl, fn == self.selected_dash_file)[0]:
                    self.load_dash_into_editor(fn, preview=True)
            imgui.end_combo()

        imgui.same_line()
        if imgui.button(self._t("btn_undo")):
            self.json_editor.undo()
        imgui.same_line()
        if imgui.button(self._t("btn_redo")):
            self.json_editor.redo()
        imgui.same_line()
        if imgui.button(self._t("btn_format_json")):
            self._cmd_format_json()
        imgui.same_line()
        if imgui.button(self._t("btn_live_preview")):
            try:
                obj = json.loads(self.json_editor.text)
                self.preview_override_spec = obj
                self.preview_override_title = f"{self._t('preview_lbl')}: {self.selected_dash_file}"
                self.json_status = f"Previewing {self.selected_dash_file}"
                self.json_status_ok = True
            except Exception as e:
                self.json_status = f"JSON Error: {e}"
                self.json_status_ok = False
                self.toast(self.json_status, "err")
        imgui.same_line()
        with success_button(self.theme):
            if imgui.button(self._t("btn_save_dash")):
                self._save_json_editor()

        avail = imgui.get_content_region_avail()
        footer_h = imgui.get_text_line_height() + 10
        ed_h = max(160.0, avail.y - footer_h)
        self.json_editor.render(width=-1.0, height=ed_h)

        imgui.text_colored(
            self.theme.green if self.json_status_ok else self.theme.red,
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
        raw = self.json_editor.text
        ok, res = self.backend.save_dashboard_file(self.selected_dash_file, raw)
        if ok:
            self.json_status = f"Saved · {res}"
            self.json_status_ok = True
            self.json_editor.mark_clean()
            self.refresh_all(silent=True)
            _, obj = self.backend.read_dashboard_file(res)
            if obj:
                self.preview_override_spec = obj
                self.preview_override_title = f"{self._t('preview_lbl')}: {res}"
            self.toast(f"{self._t('saved')}: {res}", "ok")
        else:
            self.json_status = f"Error: {res}"
            self.json_status_ok = False
            self.toast(res, "err")

    # --- Server & Connection Modal ---

    def _draw_server_modal_body(self) -> None:
        lan_url = f"http://{self.backend.local_ip}:{self.backend.port}/"
        adb_cmd = f"adb reverse tcp:{self.backend.port} tcp:{self.backend.port}"
        with FormGrid("##ServerForm", label_width=155.0) as form:
            form.kv(
                self._t("server_status"),
                f"● {self._t('online')} (:{self.backend.port})"
                if self.backend.server_running
                else f"○ {self._t('offline')} ({self.backend.server_error or 'Stopped'})",
            )
            if form.kv(self._t("lan_url"), lan_url, copyable=True):
                self.toast(self._t("copied"), "ok")
            if form.kv(self._t("usb_cmd"), adb_cmd, copyable=True):
                self.toast(self._t("copied"), "ok")

        imgui.dummy(imgui.ImVec2(0, 8))
        with accent_button(self.theme):
            if imgui.button(self._t("open_web_btn")):
                webbrowser.open(f"http://127.0.0.1:{self.backend.port}/")


def run_desktop_app(start_server: bool = True) -> None:
    PocketDeskDesktopApp(start_server=start_server).run()
