"""AI Studio prompt builders and JSON/Python code extractors for PocketDesk."""

from __future__ import annotations

import json
import re

DASHBOARD_CHIPS = [
    ("chip_music", "Design a cyberpunk purple-pink music + live spectrum + giant clock dashboard with album art, lyrics, spectrum and 4 quick macros"),
    ("chip_matrix", "Design a hacker terminal monochrome green performance monitor showing all-core CPU bars, CPU/GPU/RAM sparklines, disk I/O and live network speed"),
    ("chip_weather", "Design a warm retro weather clock dashboard with giant time/weekday, weather icon, feels-like temp, humidity, wind, 3-day forecast and compact CPU/RAM"),
    ("chip_gaming", "Design an esports gaming HUD with giant FPS, GPU temp/power, dual ring gauges for GPU/VRAM, CPU/GPU dual sparkline and live network speed"),
]

CANVAS_CHIPS = [
    ("chip_rain", "matrix_rain", "PY Matrix Rain", "Create a Matrix-style digital rain animation with glowing white lead glyphs, green/cyan trails at varied speeds, and a subtle cyber status bar"),
    ("chip_shooter", "space_shooter", "PY Space Shooter", "Create a vertical cyberpunk neon space shooter with smart AI auto-dodge and laser volleys, enemy waves, explosion particles, and manual F1/F2/OK override"),
    ("chip_orbit", "solar_orbit", "PY Solar Orbit", "Create a sci-fi solar system orbital animation with glowing central star, elliptical orbits, planets with moons, shooting stars and constellation lines"),
    ("chip_tetris", "neon_tetris", "PY Neon Tetris", "Create a cyberpunk neon Tetris demo with smart AI placement, glowing block borders, line-clear particle bursts and combo score HUD"),
    ("chip_wave", "particle_wave", "PY Particle Wave", "Create a 3D perspective sine-wave neon particle ocean animation with shifting colors, radar sweep lines and geometric energy rings"),
]

NEW_CANVAS_TEMPLATE = """import math
import time


class CanvasApp:
    \"\"\"PocketDesk 456x720 30FPS live vector canvas plugin.\"\"\"

    def __init__(self):
        self.t = 0.0
        self.last_t = time.perf_counter()
        self.speed = 1.0

    def handle_input(self, action: str):
        if action in ("ok", "up"):
            self.speed = min(3.0, self.speed + 0.4)
        elif action == "down":
            self.speed = max(0.3, self.speed - 0.3)
        elif action == "reset":
            self.speed = 1.0

    def step_and_render(self) -> list:
        now = time.perf_counter()
        dt = min(0.05, max(0.005, now - self.last_t))
        self.last_t = now
        self.t += dt * self.speed

        cmds = [
            ["bg", "#060A13"],
            ["g", 0, 40, 456, 680, 32, "#0E1728"],
            ["t", 228, 28, 16, "#00E5FF", "C", f"PY LIVE CANVAS  SPD {self.speed:.1f}x"],
        ]
        cx, cy = 228.0, 380.0
        for i in range(24):
            ang = self.t * 1.4 + i * (math.pi * 2 / 24)
            rad = 95.0 + 48.0 * math.sin(self.t * 2.2 + i * 0.5)
            x = round(cx + math.cos(ang) * rad, 1)
            y = round(cy + math.sin(ang) * rad, 1)
            col = "#00E5FF" if i % 2 == 0 else "#BF5AF2"
            cmds.append(["l", cx, cy, x, y, 1.5, "#1E2D4A"])
            cmds.append(["c", x, y, 6.0, col])
        return cmds
"""


def build_dashboard_prompt(user_idea: str) -> str:
    idea = (user_idea or "").strip() or "请帮我设计一个美观、信息清晰、现代赛博暗色风格的桌面副屏仪表盘。"
    return f"""你是一位精通 480×854 竖屏赛博桌面副屏（PocketDesk）UI 设计的专家。请严格按照以下声明式 JSON 规范，根据我的需求设计一套全新的、支持中/日/英三语实时切换的仪表盘布局。

【用户设计需求】
{idea}

【画布与安全区规范】
- 虚拟分辨率固定为 480 × 854 px。
- 有效内容区域：x 范围 12 ~ 468，y 范围 10 ~ 802（底部 y=810~854 为系统 1–0 页码栏，绝对不要覆盖）。
- 所有卡片与文字禁止超出边界、禁止相互遮挡；配色需高对比度、美观现代。

【多语言规范（重要：支持中/日/英实时切换）】
- 顶层 "name" 必须使用三语对象格式：{{"zh": "中文名称", "ja": "日本語名", "en": "English Name"}}。
- 任何包含自然语言标题、标签或操作提示的 text 组件，其 "text" 字段也必须使用三语对象格式。
- 纯数字/通用缩写变量（如 "{{time_hm}}"、"CPU {{cpu_pct_s}}"、"{{fps_str}} FPS"）可以直接用普通字符串。

【顶层 JSON 结构】
{{
  "name": {{ "zh": "仪表盘中文名", "ja": "日本語名", "en": "English Name" }},
  "background": "#060910",
  "eq_stream": false,
  "astur_track": false,
  "arcade_demo": false,
  "canvas_stream": "",
  "widgets": [ ... ]
}}

【全部可用的 Widget 组件类型及字段】
1. card: {{ "type":"card", "x":12, "y":10, "w":456, "h":120, "r":14, "fill":"#101624", "border":"#233352" }}
2. rect: {{ "type":"rect", "x":24, "y":100, "w":432, "h":2, "color":"#233352" }}
3. text: {{ "type":"text", "x":26, "y":45, "size":22, "color":"#00E5FF", "align":"left|center|right", "bold":true, "mono":true, "max_w":420, "max_lines":1, "line_h":26, "text":"CPU {{cpu_pct_s}}" }}
4. bar: {{ "type":"bar", "x":26, "y":120, "w":428, "h":14, "value":"cpu_pct", "fg":"auto:cpu_pct", "bg":"#1D273D" }}
5. ring: {{ "type":"ring", "cx":123, "cy":220, "r":60, "stroke":16, "value":"gpu_pct", "fg":"auto:gpu_pct", "bg":"#1D273D" }}
6. sparkline: {{ "type":"sparkline", "x":24, "y":180, "w":432, "h":80, "history":"cpu_hist", "fg":"#00E5FF", "bg":"#0A0F1A", "alpha":55, "history2":"gpu_hist", "fg2":"#BF5AF2" }}
7. core_bars: {{ "type":"core_bars", "x":24, "y":300, "w":432, "h":70, "source":"cpu_cores" }}
8. spectrum (需 eq_stream:true): {{ "type":"spectrum", "x":24, "y":420, "w":432, "h":120 }}
9. album_art (需 eq_stream:true): {{ "type":"album_art", "x":24, "y":100, "size":160, "border":"#BF5AF2" }}
10. weather_icon: {{ "type":"weather_icon", "cx":96, "cy":200, "r":46, "source":"w_icon" }}
11. disk_list: {{ "type":"disk_list", "x":26, "y":430, "w":428, "h":130, "max":3 }}
12. proc_list: {{ "type":"proc_list", "x":22, "y":100, "w":436, "max":10, "show_bar":true, "row_h":58 }}
13. forecast_row: {{ "type":"forecast_row", "x":22, "y":640, "w":436, "h":110, "max":3 }}
14. macro_grid: {{ "type":"macro_grid", "x":22, "y":720, "w":436, "h":60, "cols":4, "compact":true, "keys":["F1","F2","F3","F4"] }}
15. timer_card: {{ "type":"timer_card", "x":14, "y":106, "w":452, "h":360 }}
16. astur_map (需 astur_track:true): {{ "type":"astur_map", "x":12, "y":74, "w":456, "h":410 }}
17. app_icon: {{ "type":"app_icon", "x":28, "y":510, "size":56, "source":"astur_icon" }}
18. arcade_demo (需 arcade_demo:true): {{ "type":"arcade_demo", "x":12, "y":74, "w":456, "h":720 }}
19. remote_canvas: {{ "type":"remote_canvas", "x":12, "y":74, "w":456, "h":720, "app":"py_breakout", "fps":30 }}

【可用文本模板变量】
- 系统/时间: {{host}} {{ip}} {{uptime}} {{conn_badge}} {{time_hm}} {{time_s}} {{time_hms}} {{date_str}} {{wday_cn}} {{wday_en}} {{bat_s}}
- CPU/内存: {{cpu_pct_s}} {{cpu_ghz_s}} {{cpu_topo}} {{cpu_ncpu}} {{ram_pct_s}} {{ram_gb_s}}
- GPU/帧率: {{gpu_name}} {{gpu_pct_s}} {{gpu_temp_s}} {{vram_s}} {{vram_pct_s}} {{gpu_clock}} {{gpu_power_s}} {{fps_str}}
- 磁盘/网络: {{disk0_pct_s}} {{disk0_sub}} {{disk_io_s}} {{disk_r_mb}} {{disk_w_mb}} {{net_dn}} {{net_up}} {{net_dn_s}} {{net_up_s}} {{net_rx_mb}} {{net_tx_mb}}
- 天气: {{w_city}} {{w_temp}} {{w_feels}} {{w_hum}} {{w_wind}} {{w_uv}} {{w_desc}} {{w_hi}} {{w_lo}}
- 媒体/歌词: {{media_title}} {{media_artist}} {{media_pos}} {{media_dur}} {{media_badge}} {{media_lyric}} {{media_lyric_next}}
- 进程/窗口: {{proc_title}} {{astur_layout}} {{astur_app}} {{astur_title}} {{astur_wins}}

【输出要求】
请只输出一个合法、无注释、可直接被 JSON 解析的 JSON 对象，并包裹在 ```json 代码块中。"""


def build_canvas_prompt(user_idea: str) -> str:
    idea = (user_idea or "").strip() or "编写一个炫酷的赛博朋克风格实时粒子动画或小游戏演示。"
    return f"""你是一位精通 Python 实时动画与小游戏开发的专家。请为 PocketDesk 桌面副屏的「Python 长连接矢量绘图引擎 (remote_canvas)」编写一个完整的、可直接动态热加载运行的 Python 程序。

【用户创意需求】
{idea}

【运行环境与严格接口规范】
1. 画布尺寸固定为宽 W = 456.0、高 H = 720.0（坐标系左上角为 0,0，右下角为 456,720）。
2. 必须只使用 Python 标准库（如 math, random, time, collections, colorsys），禁止依赖 pygame/numpy/PIL 等第三方库。
3. 必须定义一个名为 CanvasApp 的类，包含：
   - __init__(self): 初始化状态，记录 self.last_t = time.perf_counter()
   - step_and_render(self) -> list: 每帧被调用约 30 次（30 FPS），按真实 dt = min(0.05, max(0.005, now - self.last_t)) 更新动画/物理/AI，返回一个由绘图指令组成的 Python list。
   - handle_input(self, action: str): （可选但推荐）接收按键指令 action，取值为 "up" / "down" / "left" / "right" / "ok" / "reset"。即使无人操作时也应有精彩的 AI 自动演示。

【全部可用的矢量绘图指令（每条指令是一个数组）】
- ["bg", "#060A13"]                              // 清空画布背景色（建议放第 1 条）
- ["g", x, y, w, h, step, "#0E1728"]             // 绘制赛博网格
- ["r", x, y, w, h, "#00E5FF"]                   // 实心矩形
- ["rr", x, y, w, h, radius, "#fill", "#stroke"] // 圆角矩形
- ["c", cx, cy, r, "#FFD60A"]                    // 实心圆
- ["l", x1, y1, x2, y2, width, "#BF5AF2"]        // 线段
- ["t", x, y, size, "#F4F7FF", "L|C|R", "文本"]   // 文字（align: "L"/"C"/"R"，y 为基线）

【输出要求】
请只输出完整可运行的 Python 代码，并包裹在 ```python 代码块中。"""


def _try_parse_relaxed_json(text: str) -> dict | None:
    s = (text or "").strip()
    if not s:
        return None
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    # Strip trailing commas and // comments
    cleaned = re.sub(r"//[^\n]*", "", s)
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def extract_dashboard_json(raw: str) -> tuple[dict | None, str]:
    """Extract a PocketDesk dashboard JSON object from a raw LLM reply."""
    text = (raw or "").strip()
    if not text:
        return None, "Empty input"

    # 1. Code fences
    for m in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE):
        obj = _try_parse_relaxed_json(m.group(1))
        if obj and isinstance(obj.get("widgets"), list):
            return obj, "OK"

    # 2. Direct parse
    obj = _try_parse_relaxed_json(text)
    if obj and isinstance(obj.get("widgets"), list):
        return obj, "OK"

    # 3. Balanced brace scan
    start = text.find("{")
    end = text.rfind("}")
    if 0 <= start < end:
        obj = _try_parse_relaxed_json(text[start : end + 1])
        if obj and isinstance(obj.get("widgets"), list):
            return obj, "OK"

    return None, "No valid dashboard JSON with 'widgets' array found"


def extract_python_code(raw: str) -> str:
    """Extract Python code from ```python ... ``` fence if present, else return raw."""
    text = (raw or "").strip()
    m = re.search(r"```(?:python|py)?\s*\n([\s\S]*?)```", text, re.IGNORECASE)
    if m:
        return m.group(1).strip() + "\n"
    return text
