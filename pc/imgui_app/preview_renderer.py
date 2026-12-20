"""GPU-accelerated 480x854 PocketDesk live preview renderer using ImDrawList."""

from __future__ import annotations

import math
import re
from typing import Callable

from imgui_bundle import imgui
from imgui_kit import hex_to_vec4, u32

from .i18n import resolve_i18n, tr

VW = 480.0
VH = 854.0

PALETTE = {
    "bg": "#060910",
    "card": "#101624",
    "cardAlt": "#131B2E",
    "border": "#233352",
    "track": "#1D273D",
    "white": "#F4F7FF",
    "muted": "#8B9BB8",
    "cyan": "#00E5FF",
    "green": "#30D158",
    "amber": "#FFD60A",
    "orange": "#FF9F0A",
    "red": "#FF453A",
    "purple": "#BF5AF2",
    "pink": "#FF375F",
}

KEY_ORDER = ["F1", "F2", "F3", "F4", "CALL", "STAR", "POUND", "VOL_UP", "VOL_DOWN"]
_TPL_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


class PreviewRenderer:
    """Renders any PocketDesk declarative JSON dashboard & 30FPS Python remote_canvas."""

    def __init__(self):
        self._color_cache: dict[tuple[str, float], int] = {}

    def _u32(self, hex_col: str, alpha: float = 1.0) -> int:
        key = (hex_col or "#00E5FF", round(alpha, 3))
        val = self._color_cache.get(key)
        if val is None:
            val = u32(hex_to_vec4(key[0], key[1]))
            self._color_cache[key] = val
        return val

    def _get_var(self, k: str, state: dict, spec: dict | None, lang: str) -> str:
        vars_map = state.get("vars") or {}
        if k == "conn_badge":
            return f"● LIVE · {vars_map.get('ip') or 'LOCAL'}"
        if k == "proc_title":
            max_n = 10
            if spec:
                for w in spec.get("widgets") or []:
                    if isinstance(w, dict) and w.get("type") == "proc_list":
                        max_n = int(w.get("max") or 10)
                        break
            return tr(lang, "proc_title", n=max_n)
        if k == "proc_accent":
            return PALETTE["cyan"]
        v = vars_map.get(k)
        return "" if v is None else str(v)

    def _get_num(self, k: str, state: dict) -> float:
        nums = state.get("nums") or {}
        try:
            return float(nums.get(k, 0.0) or 0.0)
        except Exception:
            return 0.0

    def _eval_tpl(self, tpl: str, state: dict, spec: dict | None, lang: str) -> str:
        if not tpl:
            return ""
        return _TPL_RE.sub(lambda m: self._get_var(m.group(1), state, spec, lang), str(tpl))

    def _resolve_color(self, spec_col: str | None, fallback: str, state: dict, spec: dict | None, lang: str) -> str:
        if not spec_col:
            return fallback
        s = str(spec_col)
        if s.startswith("ref:"):
            return self._get_var(s[4:], state, spec, lang) or fallback
        if s.startswith("auto:"):
            key = s[5:]
            val = self._get_num(key, state)
            if "temp" in key:
                return PALETTE["red"] if val >= 80 else (PALETTE["orange"] if val >= 65 else PALETTE["green"])
            return PALETTE["red"] if val >= 85 else (PALETTE["amber"] if val >= 60 else PALETTE["cyan"])
        return s

    def render(
        self,
        dl: imgui.ImDrawList,
        ox: float,
        oy: float,
        rw: float,
        rh: float,
        spec: dict | None,
        state: dict,
        lang: str,
        ui_font: imgui.ImFont | None,
        mono_font: imgui.ImFont | None,
        current_page: int,
        page_count: int,
        is_override: bool,
        show_proc_bar: bool,
        remote_cmds: list | None = None,
        eq_fast: dict | None = None,
        on_click_page: Callable[[int], None] | None = None,
        on_click_macro: Callable[[str], None] | None = None,
    ) -> None:
        s = rw / VW

        def sx(x: float) -> float:
            return ox + x * s

        def sy(y: float) -> float:
            return oy + y * s

        def draw_card(x: float, y: float, w: float, h: float, r: float, fill: str, border: str | None):
            p0 = imgui.ImVec2(sx(x), sy(y))
            p1 = imgui.ImVec2(sx(x + w), sy(y + h))
            rr = r * s
            dl.add_rect_filled(p0, p1, self._u32(fill), rr)
            if border and border != fill:
                dl.add_rect(p0, p1, self._u32(border), rounding=rr, thickness=max(1.0, 1.8 * s))

        def measure_text(txt: str, font: imgui.ImFont | None, fsz: float) -> float:
            if not txt:
                return 0.0
            if font is not None:
                imgui.push_font(font, fsz)
                sz = imgui.calc_text_size(txt)
                imgui.pop_font()
                return sz.x
            return len(txt) * fsz * 0.55

        def draw_text(
            txt: str,
            x: float,
            y: float,
            sz: float,
            col: str,
            align: str = "left",
            mono: bool = False,
            max_w: float = 0.0,
            max_lines: int = 1,
            line_h: float = 0.0,
        ):
            if not txt:
                return
            font = (mono_font if mono else ui_font) or ui_font or mono_font
            fsz = max(8.0, sz * s)
            ucol = self._u32(col)
            # Align baseline y to ImGui top-left y
            top_y = sy(y) - fsz * 0.82

            lines: list[str]
            if max_w > 0 and max_lines >= 1:
                px_max = max_w * s
                lines = []
                rest = str(txt)
                for ln in range(max_lines):
                    if not rest:
                        break
                    if measure_text(rest, font, fsz) <= px_max:
                        lines.append(rest)
                        rest = ""
                        break
                    # Binary search fit length
                    lo, hi = 1, len(rest)
                    while lo < hi:
                        mid = (lo + hi + 1) // 2
                        if measure_text(rest[:mid], font, fsz) <= px_max:
                            lo = mid
                        else:
                            hi = mid - 1
                    part = rest[:lo]
                    if ln == max_lines - 1 and lo < len(rest) and len(part) > 1:
                        part = part[:-1] + "…"
                    lines.append(part)
                    rest = rest[lo:]
            else:
                lines = [str(txt)]

            lh = (line_h if line_h > 0 else sz * 1.25) * s
            for idx, part in enumerate(lines):
                tw = measure_text(part, font, fsz)
                px = sx(x)
                if align == "center":
                    px -= tw * 0.5
                elif align == "right":
                    px -= tw
                pos = imgui.ImVec2(px, top_y + idx * lh)
                if font is not None:
                    dl.add_text(font, fsz, pos, ucol, part)
                else:
                    dl.add_text(pos, ucol, part)

        def draw_sparkline(
            x: float,
            y: float,
            w: float,
            h: float,
            arr: list,
            fg: str,
            bg: str,
            alpha: float,
            arr2: list | None,
            fg2: str,
        ):
            draw_card(x, y, w, h, 8, bg or "#0A0F1A", "#1A253B")
            if not arr or len(arr) < 2:
                return
            n = len(arr)
            step_x = (w - 6.0) / (n - 1)
            pts: list[imgui.ImVec2] = []
            for i, v in enumerate(arr):
                clamped = max(0.0, min(100.0, float(v)))
                px = sx(x + 3.0 + i * step_x)
                py = sy(y + h - 3.0 - (h - 6.0) * (clamped / 100.0))
                pts.append(imgui.ImVec2(px, py))

            # Translucent area fill using vertical quads (safe for non-convex polygons)
            fill_col = self._u32(fg, max(0.05, min(0.85, (alpha or 55.0) / 255.0)))
            base_y = sy(y + h - 3.0)
            for i in range(len(pts) - 1):
                p0, p1 = pts[i], pts[i + 1]
                dl.add_quad_filled(
                    p0,
                    p1,
                    imgui.ImVec2(p1.x, base_y),
                    imgui.ImVec2(p0.x, base_y),
                    fill_col,
                )
            dl.add_polyline(pts, self._u32(fg), thickness=max(1.2, 2.2 * s), flags=0)

            if arr2 and len(arr2) > 1:
                step_x2 = (w - 6.0) / (len(arr2) - 1)
                pts2 = []
                for i, v in enumerate(arr2):
                    clamped = max(0.0, min(100.0, float(v)))
                    px = sx(x + 3.0 + i * step_x2)
                    py = sy(y + h - 3.0 - (h - 6.0) * (clamped / 100.0))
                    pts2.append(imgui.ImVec2(px, py))
                dl.add_polyline(pts2, self._u32(fg2 or PALETTE["orange"]), thickness=max(1.2, 2.0 * s), flags=0)

        def draw_ring(cx: float, cy: float, r: float, stroke: float, val_pct: float, fg: str, bg: str):
            center = imgui.ImVec2(sx(cx), sy(cy))
            rad = r * s
            th = max(2.0, stroke * s)
            dl.add_circle(center, rad, self._u32(bg), 48, th)
            if val_pct > 0.5:
                a0 = -math.pi * 0.5
                a1 = a0 + math.pi * 2.0 * (min(100.0, val_pct) / 100.0)
                dl.path_clear()
                dl.path_arc_to(center, rad, a0, a1, max(12, int(48 * val_pct / 100.0)))
                dl.path_stroke(self._u32(fg), flags=0, thickness=th)

        def draw_remote_canvas(x: float, y: float, w: float, h: float, app_name: str, fps: int):
            draw_card(x, y, w, h, 14, "#070B14", PALETTE["border"])
            if not remote_cmds:
                draw_text("PYTHON LIVE CANVAS...", x + w * 0.5, y + h * 0.5 - 8, 19, PALETTE["cyan"], "center", False)
                draw_text(f"STREAM: {app_name} @ {fps}FPS", x + w * 0.5, y + h * 0.5 + 22, 13, PALETTE["muted"], "center", True)
                return
            dl.push_clip_rect(imgui.ImVec2(sx(x), sy(y)), imgui.ImVec2(sx(x + w), sy(y + h)), True)
            for cmd in remote_cmds:
                if not isinstance(cmd, (list, tuple)) or len(cmd) < 2:
                    continue
                op = cmd[0]
                try:
                    if op == "bg":
                        dl.add_rect_filled(
                            imgui.ImVec2(sx(x), sy(y)),
                            imgui.ImVec2(sx(x + w), sy(y + h)),
                            self._u32(cmd[1] or PALETTE["bg"]),
                        )
                    elif op == "g" and len(cmd) >= 7:
                        gx, gy, gw, gh = float(cmd[1]), float(cmd[2]), float(cmd[3]), float(cmd[4])
                        step = max(8.0, float(cmd[5] or 24))
                        gcol = self._u32(cmd[6] or "#101A2E")
                        xx = gx
                        while xx <= gx + gw + 0.1:
                            dl.add_line(imgui.ImVec2(sx(x + xx), sy(y + gy)), imgui.ImVec2(sx(x + xx), sy(y + gy + gh)), gcol, 1.0)
                            xx += step
                        yy = gy
                        while yy <= gy + gh + 0.1:
                            dl.add_line(imgui.ImVec2(sx(x + gx), sy(y + yy)), imgui.ImVec2(sx(x + gx + gw), sy(y + yy)), gcol, 1.0)
                            yy += step
                    elif op == "r" and len(cmd) >= 6:
                        rx, ry, rrw, rrh = float(cmd[1]), float(cmd[2]), float(cmd[3]), float(cmd[4])
                        dl.add_rect_filled(
                            imgui.ImVec2(sx(x + rx), sy(y + ry)),
                            imgui.ImVec2(sx(x + rx + rrw), sy(y + ry + rrh)),
                            self._u32(cmd[5] or PALETTE["cyan"]),
                        )
                    elif op == "rr" and len(cmd) >= 7:
                        rx, ry, rrw, rrh, rad = float(cmd[1]), float(cmd[2]), float(cmd[3]), float(cmd[4]), float(cmd[5] or 6)
                        stroke = cmd[7] if len(cmd) >= 8 else ""
                        draw_card(x + rx, y + ry, rrw, rrh, rad, cmd[6] or PALETTE["card"], stroke or None)
                    elif op == "c" and len(cmd) >= 5:
                        cx, cy, cr = float(cmd[1]), float(cmd[2]), float(cmd[3])
                        dl.add_circle_filled(imgui.ImVec2(sx(x + cx), sy(y + cy)), max(1.0, cr * s), self._u32(cmd[4] or PALETTE["cyan"]))
                    elif op == "l" and len(cmd) >= 7:
                        x1, y1, x2, y2, lw = float(cmd[1]), float(cmd[2]), float(cmd[3]), float(cmd[4]), float(cmd[5] or 2)
                        dl.add_line(imgui.ImVec2(sx(x + x1), sy(y + y1)), imgui.ImVec2(sx(x + x2), sy(y + y2)), self._u32(cmd[6] or PALETTE["cyan"]), max(1.0, lw * s))
                    elif op == "t" and len(cmd) >= 7:
                        tx, ty, tsz = float(cmd[1]), float(cmd[2]), float(cmd[3] or 18)
                        al = "center" if cmd[5] == "C" else ("right" if cmd[5] == "R" else "left")
                        draw_text(str(cmd[6]), x + tx, y + ty, tsz, cmd[4] or PALETTE["white"], al, True)
                except Exception:
                    pass
            dl.pop_clip_rect()

        # Clip entire virtual 480x854 phone screen
        dl.push_clip_rect(imgui.ImVec2(ox, oy), imgui.ImVec2(ox + rw, oy + rh), True)
        bg_hex = (spec.get("background") if spec else None) or PALETTE["bg"]
        dl.add_rect_filled(imgui.ImVec2(ox, oy), imgui.ImVec2(ox + rw, oy + rh), self._u32(bg_hex))

        if spec:
            for w in spec.get("widgets") or []:
                if not isinstance(w, dict):
                    continue
                t = w.get("type", "")
                if t == "card":
                    draw_card(
                        float(w.get("x", 0)), float(w.get("y", 0)),
                        float(w.get("w", 0)), float(w.get("h", 0)),
                        float(w.get("r", 14)),
                        self._resolve_color(w.get("fill"), PALETTE["card"], state, spec, lang),
                        self._resolve_color(w.get("border"), PALETTE["border"], state, spec, lang),
                    )
                elif t == "rect":
                    x, y, ww, hh = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0)), float(w.get("h", 0))
                    col = self._resolve_color(w.get("color"), PALETTE["border"], state, spec, lang)
                    dl.add_rect_filled(imgui.ImVec2(sx(x), sy(y)), imgui.ImVec2(sx(x + ww), sy(y + hh)), self._u32(col))
                elif t == "text":
                    raw_txt = resolve_i18n(w.get("text"), lang)
                    txt = self._eval_tpl(raw_txt, state, spec, lang)
                    col = self._resolve_color(w.get("color"), PALETTE["white"], state, spec, lang)
                    draw_text(
                        txt,
                        float(w.get("x", 0)), float(w.get("y", 0)),
                        float(w.get("size", 20)),
                        col,
                        str(w.get("align", "left")),
                        bool(w.get("mono", False)),
                        float(w.get("max_w", 0) or 0),
                        int(w.get("max_lines", 1) or 1),
                        float(w.get("line_h", 0) or 0),
                    )
                elif t == "bar":
                    x, y, ww, hh = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0)), float(w.get("h", 10))
                    val = max(0.0, min(100.0, self._get_num(str(w.get("value", "")), state)))
                    bg = self._resolve_color(w.get("bg"), PALETTE["track"], state, spec, lang)
                    fg = self._resolve_color(w.get("fg"), PALETTE["cyan"], state, spec, lang)
                    rr = (hh * 0.5) * s
                    dl.add_rect_filled(imgui.ImVec2(sx(x), sy(y)), imgui.ImVec2(sx(x + ww), sy(y + hh)), self._u32(bg), rr)
                    if val > 1.0:
                        fw = max(hh, ww * val / 100.0)
                        dl.add_rect_filled(imgui.ImVec2(sx(x), sy(y)), imgui.ImVec2(sx(x + fw), sy(y + hh)), self._u32(fg), rr)
                elif t == "ring":
                    val = max(0.0, min(100.0, self._get_num(str(w.get("value", "")), state)))
                    draw_ring(
                        float(w.get("cx", 0)), float(w.get("cy", 0)),
                        float(w.get("r", 60)), float(w.get("stroke", 16)),
                        val,
                        self._resolve_color(w.get("fg"), PALETTE["cyan"], state, spec, lang),
                        self._resolve_color(w.get("bg"), PALETTE["track"], state, spec, lang),
                    )
                elif t == "sparkline":
                    h1 = state.get(w.get("history") or "cpu_hist") or []
                    h2 = state.get(w["history2"]) if w.get("history2") else None
                    draw_sparkline(
                        float(w.get("x", 0)), float(w.get("y", 0)),
                        float(w.get("w", 0)), float(w.get("h", 0)),
                        h1,
                        self._resolve_color(w.get("fg"), PALETTE["cyan"], state, spec, lang),
                        self._resolve_color(w.get("bg"), "#0A0F1A", state, spec, lang),
                        float(w.get("alpha", 55) or 55),
                        h2,
                        self._resolve_color(w.get("fg2"), PALETTE["orange"], state, spec, lang),
                    )
                elif t == "core_bars":
                    cores = state.get(w.get("source") or "cpu_cores") or []
                    if cores:
                        x, y, ww, hh = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0)), float(w.get("h", 0))
                        gap = 4.0
                        bw = (ww - gap * (len(cores) - 1)) / len(cores)
                        for i, v in enumerate(cores):
                            fv = float(v)
                            bx = x + i * (bw + gap)
                            dl.add_rect_filled(imgui.ImVec2(sx(bx), sy(y)), imgui.ImVec2(sx(bx + bw), sy(y + hh)), self._u32("#141B2B"))
                            bh = max(3.0, hh * min(100.0, fv) / 100.0)
                            col = PALETTE["red"] if fv >= 85 else (PALETTE["amber"] if fv >= 60 else PALETTE["cyan"])
                            dl.add_rect_filled(imgui.ImVec2(sx(bx), sy(y + hh - bh)), imgui.ImVec2(sx(bx + bw), sy(y + hh)), self._u32(col))
                elif t == "disk_list":
                    disks = state.get("disks") or []
                    x, y, ww = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0))
                    for i, d in enumerate(disks[: int(w.get("max", 3) or 3)]):
                        ry = y + i * 33.0
                        draw_text(str(d.get("drive", "")), x, ry + 13, 13, PALETTE["white"], "left", True)
                        draw_text(f"{d.get('used', 0)}/{d.get('total', 0)}G", x + ww, ry + 13, 12, PALETTE["muted"], "right", True)
                        pct = float(d.get("pct", 0) or 0)
                        dl.add_rect_filled(imgui.ImVec2(sx(x), sy(ry + 18)), imgui.ImVec2(sx(x + ww), sy(ry + 26)), self._u32(PALETTE["track"]), 4 * s)
                        fw = max(8.0, ww * min(100.0, pct) / 100.0)
                        dl.add_rect_filled(imgui.ImVec2(sx(x), sy(ry + 18)), imgui.ImVec2(sx(x + fw), sy(ry + 26)), self._u32(PALETTE["red"] if pct >= 85 else PALETTE["green"]), 4 * s)
                elif t == "proc_list":
                    procs = state.get("top_cpu") or []
                    max_n = min(int(w.get("max", 10) or 10), len(procs))
                    bar_on = show_proc_bar and (w.get("show_bar") is not False)
                    row_h = float(w.get("row_h", 0) or 0)
                    step = row_h if row_h > 18 else ((62.0 if bar_on else 56.0) if (w.get("max", 10) <= 6) else (69.0 if bar_on else 62.0))
                    text_off_y = min(26.0, step * 0.62)
                    bar_off_y = min(38.0, step - 16.0)
                    div_off_y = min(40.0, step - 4.0)
                    x, y, ww = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0))
                    pct_rx = x + ww - 96.0
                    mem_rx = x + ww
                    for i in range(max_n):
                        p = procs[i]
                        ry = y + i * step
                        cpu = float(p.get("cpu", 0) or 0)
                        mb = int(p.get("mem_mb", 0) or 0)
                        accent = PALETTE["cyan"]
                        draw_text(f"{i + 1:2d}", x, ry + text_off_y, 19, accent if i < 3 else PALETTE["muted"], "left", True)
                        draw_text(str(p.get("name", "")), x + 36, ry + text_off_y, 19, PALETTE["white"], "left", False, max_w=ww - 220, max_lines=1)
                        draw_text(f"{cpu:.1f}%", pct_rx, ry + text_off_y, 18, accent, "right", True)
                        draw_text(f"{mb}M", mem_rx, ry + text_off_y, 18, PALETTE["muted"], "right", True)
                        if bar_on:
                            pct = min(100.0, cpu * 2.0)
                            dl.add_rect_filled(imgui.ImVec2(sx(x + 36), sy(ry + bar_off_y)), imgui.ImVec2(sx(x + ww), sy(ry + bar_off_y + 11)), self._u32(PALETTE["track"]), 5.5 * s)
                            if pct > 0.5:
                                fw = max(11.0, (ww - 36.0) * pct / 100.0)
                                dl.add_rect_filled(imgui.ImVec2(sx(x + 36), sy(ry + bar_off_y)), imgui.ImVec2(sx(x + 36 + fw), sy(ry + bar_off_y + 11)), self._u32(PALETTE["amber"] if i == 0 else accent), 5.5 * s)
                        else:
                            dl.add_rect_filled(imgui.ImVec2(sx(x), sy(ry + div_off_y)), imgui.ImVec2(sx(x + ww), sy(ry + div_off_y + 1.5)), self._u32("#18243A"))
                elif t == "macro_grid":
                    cols = int(w.get("cols", 3) or 3)
                    keys = w.get("keys") or KEY_ORDER
                    rows = max(1, math.ceil(len(keys) / cols))
                    gap = 8.0
                    x, y, ww, hh = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0)), float(w.get("h", 0))
                    cw = (ww - gap * (cols - 1)) / cols
                    ch = (hh - gap * (rows - 1)) / rows
                    m_map = state.get("macros") or {}
                    compact = bool(w.get("compact", False))
                    for i, k in enumerate(keys):
                        r, c = divmod(i, cols)
                        bx = x + c * (cw + gap)
                        by = y + r * (ch + gap)
                        info = m_map.get(k) or {"label": k, "color": PALETTE["cyan"]}
                        mcol = info.get("color") or PALETTE["cyan"]
                        draw_card(bx, by, cw, ch, 10, PALETTE["cardAlt"], mcol)
                        draw_text(str(k), bx + cw * 0.5, by + (17 if compact else ch * 0.42), 11 if compact else 14, mcol, "center", True)
                        draw_text(str(info.get("label") or k), bx + cw * 0.5, by + (35 if compact else ch * 0.72), 13 if compact else 17, PALETTE["white"], "center", False, max_w=cw - 8, max_lines=1)
                elif t == "spectrum":
                    eq = (eq_fast.get("eq") if eq_fast else None) or state.get("eq") or [18] * 20
                    peaks = (eq_fast.get("peaks") if eq_fast else None) or state.get("eq_peaks") or []
                    n = min(20, len(eq))
                    if n > 0:
                        x, y, ww, hh = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0)), float(w.get("h", 0))
                        gap = 4.0
                        bw = (ww - gap * (n - 1)) / n
                        for i in range(n):
                            v = float(eq[i])
                            bh = max(4.0, hh * min(100.0, v) / 100.0)
                            col = PALETTE["pink"] if v > 75 else (PALETTE["amber"] if v > 45 else PALETTE["cyan"])
                            bx = x + i * (bw + gap)
                            dl.add_rect_filled(imgui.ImVec2(sx(bx), sy(y + hh - bh)), imgui.ImVec2(sx(bx + bw), sy(y + hh)), self._u32(col))
                            if i < len(peaks) and float(peaks[i]) > 3:
                                py = y + hh - min(100.0, float(peaks[i])) / 100.0 * (hh - 4.0) - 4.0
                                dl.add_rect_filled(imgui.ImVec2(sx(bx), sy(py)), imgui.ImVec2(sx(bx + bw), sy(py + 4.0)), self._u32(PALETTE["white"]))
                elif t == "weather_icon":
                    cx, cy, r = float(w.get("cx", 0)), float(w.get("cy", 0)), float(w.get("r", 48))
                    dl.add_circle_filled(imgui.ImVec2(sx(cx), sy(cy)), r * 0.55 * s, self._u32(PALETTE["amber"]))
                elif t == "forecast_row":
                    fc = state.get("forecast") or []
                    max_n = min(int(w.get("max", 3) or 3), len(fc))
                    if max_n > 0:
                        x, y, ww, hh = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0)), float(w.get("h", 0))
                        gap = 8.0
                        cw = (ww - gap * (max_n - 1)) / max_n
                        for i in range(max_n):
                            fx = x + i * (cw + gap)
                            f = fc[i]
                            draw_card(fx, y, cw, hh, 12, PALETTE["cardAlt"], PALETTE["border"])
                            draw_text(str(f.get("day", "")), fx + cw * 0.5, y + 28, 16, PALETTE["cyan"], "center", False)
                            draw_text(str(f.get("desc", "")), fx + cw * 0.5, y + 56, 14, PALETTE["muted"], "center", False)
                            draw_text(f"{f.get('lo', '')}~{f.get('hi', '')}", fx + cw * 0.5, y + hh - 16, 15, PALETTE["white"], "center", True)
                elif t == "album_art":
                    x, y, sz = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("size", 180))
                    draw_card(x, y, sz, sz, 12, PALETTE["cardAlt"], PALETTE["purple"])
                    draw_text("♪", x + sz * 0.5, y + sz * 0.62, sz * 0.38, PALETTE["purple"], "center", False)
                elif t == "timer_card":
                    x, y, ww, hh = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0)), float(w.get("h", 0))
                    draw_card(x, y, ww, hh, 16, PALETTE["cardAlt"], PALETTE["cyan"])
                    draw_text("25:00", x + ww * 0.5, y + hh * 0.56, 56, PALETTE["cyan"], "center", True)
                    draw_text("POMODORO / TIMER", x + ww * 0.5, y + hh * 0.80, 14, PALETTE["muted"], "center", True)
                elif t == "app_icon":
                    x, y, sz = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("size", 56))
                    ik = self._get_var(str(w.get("source") or "astur_icon"), state, spec, lang)
                    draw_card(x, y, sz, sz, 12, PALETTE["cardAlt"], PALETTE["border"])
                    ch = ik[0].upper() if ik else "W"
                    draw_text(ch, x + sz * 0.5, y + sz * 0.68, sz * 0.48, PALETTE["cyan"], "center", True)
                elif t == "astur_map":
                    x, y, ww, hh = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0)), float(w.get("h", 0))
                    ast = state.get("astur") or {}
                    draw_card(x, y, ww, 52, 12, PALETTE["card"], PALETTE["border"])
                    wss = ast.get("workspaces") or []
                    if wss:
                        gap = 6.0
                        pw = min(52.0, (ww - 20.0 - gap * (len(wss) - 1)) / len(wss))
                        px = x + 10.0
                        for ws in wss:
                            if ws.get("active"):
                                fc, bc, tc = PALETTE["cyan"], PALETTE["cyan"], PALETTE["bg"]
                            elif ws.get("occupied"):
                                fc, bc, tc = "#1C2E4A", "#4A78B8", PALETTE["white"]
                            else:
                                fc, bc, tc = "#121724", "#283248", PALETTE["muted"]
                            draw_card(px, y + 8, pw, 36, 9, fc, bc)
                            lbl = str(ws.get("label", "")) + (f"·{ws.get('count')}" if ws.get("count", 0) > 0 and not ws.get("active") else "")
                            draw_text(lbl, px + pw * 0.5, y + 32, 16, tc, "center", True)
                            px += pw + gap
                    else:
                        msg = "NO WORKSPACES" if ast.get("connected") else "ASTUR"
                        draw_text(msg, x + ww * 0.5, y + 32, 16, PALETTE["muted"], "center", True)
                    my, mh = y + 60.0, hh - 60.0
                    draw_card(x, my, ww, mh, 16, "#090D16", "#2B3C5E")
                    ix, iy, iw, ih = x + 10.0, my + 10.0, ww - 20.0, mh - 20.0
                    wins = ast.get("windows") or []
                    if not wins:
                        draw_text("EMPTY WORKSPACE", ix + iw * 0.5, iy + ih * 0.5 + 8, 22, PALETTE["muted"], "center", True)
                    else:
                        for wi in wins:
                            rx = ix + float(wi.get("x", 0)) * iw + 3.0
                            ry = iy + float(wi.get("y", 0)) * ih + 3.0
                            rrw = max(28.0, float(wi.get("w", 0.2)) * iw - 6.0)
                            rrh = max(28.0, float(wi.get("h", 0.2)) * ih - 6.0)
                            if rx + rrw > ix + iw:
                                rrw = max(20.0, ix + iw - rx)
                            if ry + rrh > iy + ih:
                                rrh = max(20.0, iy + ih - ry)
                            if wi.get("floating"):
                                fc = "#3D260C" if wi.get("focused") else "#2B1C0B"
                                bc, tc = PALETTE["orange"], (PALETTE["white"] if wi.get("focused") else PALETTE["orange"])
                            elif wi.get("focused"):
                                fc, bc, tc = "#14355C", PALETTE["cyan"], PALETTE["white"]
                            else:
                                fc, bc, tc = "#151C2D", "#3E5072", "#A5B7D6"
                            draw_card(rx, ry, rrw, rrh, 10, fc, bc)
                            if rrw >= 46 and rrh >= 26:
                                draw_text(str(wi.get("app", "")), rx + rrw * 0.5, ry + rrh * 0.5 + 6, 15, tc, "center", True, max_w=rrw - 10, max_lines=1)
                elif t == "arcade_demo":
                    x, y, ww, hh = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0)), float(w.get("h", 0))
                    draw_card(x, y, ww, hh, 14, "#080E1C", PALETTE["cyan"])
                    draw_text("ARCADE LIVE ON DEVICE", x + ww * 0.5, y + hh * 0.5, 20, PALETTE["cyan"], "center", True)
                elif t == "remote_canvas":
                    draw_remote_canvas(
                        float(w.get("x", 0)), float(w.get("y", 0)),
                        float(w.get("w", 0)), float(w.get("h", 0)),
                        str(w.get("app") or "py_breakout"),
                        int(w.get("fps", 30) or 30),
                    )

        # Bottom 1..0 Nav Bar (y=810..854)
        dl.add_rect_filled(imgui.ImVec2(sx(0), sy(810)), imgui.ImVec2(sx(VW), sy(VH)), self._u32("#0A0F1A"))
        dl.add_rect_filled(imgui.ImVec2(sx(0), sy(810)), imgui.ImVec2(sx(VW), sy(812)), self._u32(PALETTE["border"]))
        count = max(1, min(10, page_count or 10))
        gap = 4.0
        total_w = 456.0
        pill_w = (total_w - gap * (count - 1)) / count
        start_x = 12.0
        for i in range(1, count + 1):
            px = start_x + (i - 1) * (pill_w + gap)
            active = (not is_override) and (i == current_page)
            draw_card(px, 817, pill_w, 30, 7, PALETTE["cyan"] if active else PALETTE["card"], PALETTE["cyan"] if active else PALETTE["border"])
            lbl = "0" if i == 10 else str(i)
            draw_text(lbl, px + pill_w * 0.5, 839, 17, PALETTE["bg"] if active else PALETTE["muted"], "center", True)

        dl.pop_clip_rect()

        # Interactive click handling on the canvas (bottom nav bar + macro_grid)
        if imgui.is_item_hovered() and imgui.is_mouse_clicked(imgui.MouseButton_.left):
            mp = imgui.get_mouse_pos()
            vx = (mp.x - ox) / s
            vy = (mp.y - oy) / s
            if vy >= 810.0 and on_click_page:
                idx = max(1, min(count, int((vx - 12.0) / (456.0 / count)) + 1))
                on_click_page(idx)
            elif spec and on_click_macro:
                for w in spec.get("widgets") or []:
                    if not isinstance(w, dict) or w.get("type") != "macro_grid":
                        continue
                    wx, wy, ww, hh = float(w.get("x", 0)), float(w.get("y", 0)), float(w.get("w", 0)), float(w.get("h", 0))
                    if wx <= vx <= wx + ww and wy <= vy <= wy + hh:
                        cols = int(w.get("cols", 3) or 3)
                        keys = w.get("keys") or KEY_ORDER
                        rows = max(1, math.ceil(len(keys) / cols))
                        ci = min(cols - 1, max(0, int((vx - wx) / (ww / cols))))
                        ri = min(rows - 1, max(0, int((vy - wy) / (hh / rows))))
                        k_idx = ri * cols + ci
                        if 0 <= k_idx < len(keys):
                            on_click_macro(str(keys[k_idx]))
                        break
