"""Theme definitions and live style application for PocketDesk Desktop Studio."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass

from imgui_bundle import hello_imgui, imgui


def hex_to_vec4(h: str, alpha: float = 1.0) -> imgui.ImVec4:
    s = h.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return imgui.ImVec4(0.0, 0.9, 1.0, alpha)
    r = int(s[0:2], 16) / 255.0
    g = int(s[2:4], 16) / 255.0
    b = int(s[4:6], 16) / 255.0
    return imgui.ImVec4(r, g, b, alpha)


def hex_to_u32(h: str, alpha: float = 1.0) -> int:
    return imgui.color_convert_float4_to_u32(hex_to_vec4(h, alpha))


@dataclass
class AppTheme:
    name: str
    bg_window: imgui.ImVec4
    bg_panel: imgui.ImVec4
    bg_card: imgui.ImVec4
    bg_input: imgui.ImVec4
    border: imgui.ImVec4
    text: imgui.ImVec4
    text_muted: imgui.ImVec4
    accent: imgui.ImVec4
    accent_hover: imgui.ImVec4
    accent_active: imgui.ImVec4
    accent_text: imgui.ImVec4
    success: imgui.ImVec4
    success_hover: imgui.ImVec4
    warn: imgui.ImVec4
    danger: imgui.ImVec4
    tab_inactive: imgui.ImVec4
    tab_hover: imgui.ImVec4
    btn_bg: imgui.ImVec4
    btn_hover: imgui.ImVec4
    btn_active: imgui.ImVec4
    bezel_bg: int
    bezel_border: int
    editor_cur_line: int

    def apply(self) -> None:
        style = imgui.get_style()
        style.window_rounding = 8.0
        style.child_rounding = 8.0
        style.frame_rounding = 6.0
        style.popup_rounding = 6.0
        style.scrollbar_rounding = 6.0
        style.grab_rounding = 6.0
        style.tab_rounding = 6.0
        style.window_border_size = 1.0
        style.child_border_size = 1.0
        style.frame_border_size = 1.0
        style.window_padding = imgui.ImVec2(10.0, 8.0)
        style.frame_padding = imgui.ImVec2(9.0, 5.0)
        style.item_spacing = imgui.ImVec2(8.0, 6.0)
        style.item_inner_spacing = imgui.ImVec2(6.0, 4.0)
        style.scrollbar_size = 12.0

        set_c = style.set_color_
        set_c(imgui.Col_.window_bg, self.bg_window)
        set_c(imgui.Col_.child_bg, self.bg_panel)
        set_c(imgui.Col_.popup_bg, self.bg_card)
        set_c(imgui.Col_.border, self.border)
        set_c(imgui.Col_.border_shadow, imgui.ImVec4(0, 0, 0, 0))
        set_c(imgui.Col_.text, self.text)
        set_c(imgui.Col_.text_disabled, self.text_muted)

        set_c(imgui.Col_.frame_bg, self.bg_input)
        set_c(imgui.Col_.frame_bg_hovered, self.btn_hover)
        set_c(imgui.Col_.frame_bg_active, self.btn_active)

        set_c(imgui.Col_.title_bg, self.bg_panel)
        set_c(imgui.Col_.title_bg_active, self.bg_card)
        set_c(imgui.Col_.title_bg_collapsed, self.bg_panel)
        set_c(imgui.Col_.menu_bar_bg, self.bg_panel)

        set_c(imgui.Col_.button, self.btn_bg)
        set_c(imgui.Col_.button_hovered, self.btn_hover)
        set_c(imgui.Col_.button_active, self.btn_active)

        set_c(imgui.Col_.header, self.btn_bg)
        set_c(imgui.Col_.header_hovered, self.btn_hover)
        set_c(imgui.Col_.header_active, self.btn_active)

        set_c(imgui.Col_.tab, self.tab_inactive)
        set_c(imgui.Col_.tab_hovered, self.tab_hover)
        set_c(imgui.Col_.tab_selected, self.accent)
        set_c(imgui.Col_.tab_dimmed, self.tab_inactive)
        set_c(imgui.Col_.tab_dimmed_selected, self.accent)

        set_c(imgui.Col_.check_mark, self.accent)
        set_c(imgui.Col_.slider_grab, self.accent)
        set_c(imgui.Col_.slider_grab_active, self.accent_active)
        set_c(imgui.Col_.separator, self.border)
        set_c(imgui.Col_.separator_hovered, self.accent)
        set_c(imgui.Col_.separator_active, self.accent_active)
        set_c(imgui.Col_.resize_grip, self.border)
        set_c(imgui.Col_.resize_grip_hovered, self.accent)
        set_c(imgui.Col_.resize_grip_active, self.accent_active)
        set_c(imgui.Col_.table_header_bg, self.bg_card)
        set_c(imgui.Col_.table_border_strong, self.border)
        set_c(
            imgui.Col_.table_border_light,
            imgui.ImVec4(self.border.x, self.border.y, self.border.z, 0.45),
        )
        set_c(imgui.Col_.table_row_bg, imgui.ImVec4(0, 0, 0, 0))
        set_c(
            imgui.Col_.table_row_bg_alt,
            imgui.ImVec4(self.bg_card.x, self.bg_card.y, self.bg_card.z, 0.35),
        )
        set_c(imgui.Col_.scrollbar_bg, self.bg_panel)
        set_c(imgui.Col_.scrollbar_grab, self.border)
        set_c(imgui.Col_.scrollbar_grab_hovered, self.accent)
        set_c(imgui.Col_.scrollbar_grab_active, self.accent_active)

    def sync_runner_params(self, rp: hello_imgui.RunnerParams) -> None:
        rp.imgui_window_params.remember_theme = False
        rp.imgui_window_params.tweaked_theme.theme = (
            hello_imgui.ImGuiTheme_.imgui_colors_dark
            if self.name == "dark"
            else hello_imgui.ImGuiTheme_.imgui_colors_light
        )
        rp.imgui_window_params.background_color = self.bg_window


DARK_THEME = AppTheme(
    name="dark",
    bg_window=hex_to_vec4("#070B14"),
    bg_panel=hex_to_vec4("#0C1220"),
    bg_card=hex_to_vec4("#11192B"),
    bg_input=hex_to_vec4("#0A101E"),
    border=hex_to_vec4("#223250"),
    text=hex_to_vec4("#ECF2FF"),
    text_muted=hex_to_vec4("#8B9BB8"),
    accent=hex_to_vec4("#0EA5E9"),
    accent_hover=hex_to_vec4("#38BDF8"),
    accent_active=hex_to_vec4("#0284C7"),
    accent_text=imgui.ImVec4(1.0, 1.0, 1.0, 1.0),
    success=hex_to_vec4("#16A34A"),
    success_hover=hex_to_vec4("#22C55E"),
    warn=hex_to_vec4("#D97706"),
    danger=hex_to_vec4("#DC2626"),
    tab_inactive=hex_to_vec4("#161F33"),
    tab_hover=hex_to_vec4("#1E2C47"),
    btn_bg=hex_to_vec4("#162138"),
    btn_hover=hex_to_vec4("#1F2F4F"),
    btn_active=hex_to_vec4("#263B63"),
    bezel_bg=hex_to_u32("#03060C"),
    bezel_border=hex_to_u32("#253657"),
    editor_cur_line=hex_to_u32("#38BDF8", 0.13),
)

LIGHT_THEME = AppTheme(
    name="light",
    bg_window=hex_to_vec4("#F1F5F9"),
    bg_panel=hex_to_vec4("#FFFFFF"),
    bg_card=hex_to_vec4("#F8FAFC"),
    bg_input=hex_to_vec4("#FFFFFF"),
    border=hex_to_vec4("#CBD5E1"),
    text=hex_to_vec4("#0F172A"),
    text_muted=hex_to_vec4("#64748B"),
    accent=hex_to_vec4("#2563EB"),
    accent_hover=hex_to_vec4("#3B82F6"),
    accent_active=hex_to_vec4("#1D4ED8"),
    accent_text=imgui.ImVec4(1.0, 1.0, 1.0, 1.0),
    success=hex_to_vec4("#16A34A"),
    success_hover=hex_to_vec4("#22C55E"),
    warn=hex_to_vec4("#D97706"),
    danger=hex_to_vec4("#DC2626"),
    tab_inactive=hex_to_vec4("#E2E8F0"),
    tab_hover=hex_to_vec4("#CBD5E1"),
    btn_bg=hex_to_vec4("#E2E8F0"),
    btn_hover=hex_to_vec4("#CBD5E1"),
    btn_active=hex_to_vec4("#BFDBFE"),
    bezel_bg=hex_to_u32("#1E293B"),
    bezel_border=hex_to_u32("#475569"),
    editor_cur_line=hex_to_u32("#2563EB", 0.10),
)


def get_theme(name: str) -> AppTheme:
    return LIGHT_THEME if name == "light" else DARK_THEME


@contextmanager
def accent_button(theme: AppTheme):
    imgui.push_style_color(imgui.Col_.button, theme.accent)
    imgui.push_style_color(imgui.Col_.button_hovered, theme.accent_hover)
    imgui.push_style_color(imgui.Col_.button_active, theme.accent_active)
    imgui.push_style_color(imgui.Col_.text, theme.accent_text)
    try:
        yield
    finally:
        imgui.pop_style_color(4)


@contextmanager
def success_button(theme: AppTheme):
    imgui.push_style_color(imgui.Col_.button, theme.success)
    imgui.push_style_color(imgui.Col_.button_hovered, theme.success_hover)
    imgui.push_style_color(imgui.Col_.button_active, theme.success)
    imgui.push_style_color(imgui.Col_.text, imgui.ImVec4(1, 1, 1, 1))
    try:
        yield
    finally:
        imgui.pop_style_color(4)


@contextmanager
def danger_button(theme: AppTheme):
    imgui.push_style_color(imgui.Col_.button, theme.danger)
    imgui.push_style_color(imgui.Col_.button_hovered, hex_to_vec4("#EF4444"))
    imgui.push_style_color(imgui.Col_.button_active, theme.danger)
    imgui.push_style_color(imgui.Col_.text, imgui.ImVec4(1, 1, 1, 1))
    try:
        yield
    finally:
        imgui.pop_style_color(4)
