# PocketDesk

**Turn any spare Android smartphone or physical-keypad flip phone (e.g. Kyocera KY-42C) into a programmable cyber desktop sub-display, hardware monitor, PC macro deck, and 30FPS Python live canvas terminal.**

**把闲置安卓手机或日系实体按键翻盖机（如 Kyocera KY-42C）变成可编程赛博桌面副屏、硬件监控屏、PC 快捷键宏面板与 30FPS Python 长连接实时画布终端。**

**余った Android スマホや物理キー搭載ガラホ（Kyocera KY-42C 等）を、プログラマブルなサイバー副画面・ハードウェアモニター・PC マクロデッキ・30FPS Python ライブ描画端末に変身させます。**

---

### 🌐 Interactive Live Demo (No Installation Required)
👉 **[https://ruoyu0088.github.io/PocketDesk/](https://ruoyu0088.github.io/PocketDesk/)**

Switch all 17 built-in dashboards, toggle **中文 / 日本語 / English** live, and watch real-time waveforms, 20-band audio spectrum, process rankings, and 30FPS Breakout/Snake animations directly in your browser.

---

## ✨ Key Features / 核心特性 / 主な特徴

- **Real-time Trilingual UI (`中文 / 日本語 / English`)**: Switch languages on the fly across the Android app, PC Web Studio, and all 17 built-in dashboards without restarting.
- **Declarative JSON Hot-Reload**: Edit layouts in the built-in Web Studio (`http://127.0.0.1:5789/`) with syntax highlighting, type-aware autocomplete (`Alt+/`), and 200-step undo/redo — changes stream to your phone instantly.
- **Per-Widget Refresh Rate (`refresh_ms`)**: Configure independent refresh intervals per widget (e.g. `400ms` sparklines, `2500ms` process list, `30000ms` weather) for smooth visuals and low power draw.
- **30FPS Python Live Vector Canvas (`remote_canvas`)**: Run games and animations in Python (`pc/canvas_games.py` & `pc/canvas_apps/*.py`) and push compact vector draw commands (`0.7–3 KB/frame`) over persistent HTTP streaming (`TCP_NODELAY`) to Android Canvas & Web Studio.
- **Built-in AI Studio (JSON & Python)**: Generate spec-complete prompts for any LLM, paste the reply, and hot-load brand-new dashboards or live 30FPS Python animations with zero restarts.
- **Universal & Ultra-Light**:
  - Android APK: **~62 KB** native Java Canvas app, Android 8–16 (touchscreen + physical D-pad/keypad), USB (ADB) & LAN Wi-Fi auto-discovery.
  - PC Server: Pure Python, cross-platform **Windows & Linux**.

---

## 🚀 Quick Start / 快速上手 / クイックスタート

### 1. Install Android App
Download `PocketDesk.apk` from [GitHub Releases](https://github.com/ruoyu0088/PocketDesk/releases) and install it on your phone:
```bash
adb install -r PocketDesk.apk
```

### 2. Run PC Server or Native Desktop Studio (Windows / Linux)
```bash
pip install -r pc/requirements.txt
# Option A: Headless PC Server + Web Studio (http://127.0.0.1:5789/)
python pc/desk_server.py

# Option B: Native Frameless Desktop Studio App (imgui-kit / imgui-bundle, with embedded server)
python pc/pocketdesk_app.py
```
*(For USB connection instead of Wi-Fi, run `adb reverse tcp:5789 tcp:5789`.)*

### 3. Open Web Studio
Open **`http://127.0.0.1:5789/`** in your PC browser to:
- Assign any of the 17+ dashboards to phone key slots `1`–`9` / `0`
- Edit JSON layouts with live 480×854 preview
- Create & hot-load AI-generated dashboards (JSON) or 30FPS live animations/games (Python)

---

## 📂 Project Structure

```text
PocketDesk/
├── android/                  # Ultra-light native Android app (~62 KB APK, Android 8–16)
│   ├── src/com/pocketdesk/app/
│   │   ├── I18n.java         # Live ZH / JA / EN localization engine
│   │   ├── DeskClient.java   # Telemetry poller + /api/eq_stream + /api/canvas_stream
│   │   ├── DeskView.java     # 480x854 declarative JSON & vector Canvas renderer
│   │   ├── ArcadeEngine.java # Built-in local retro arcade demo
│   │   └── MainActivity.java # Touch + physical keypad controller
│   └── build.ps1             # Fast zero-Gradle CLI APK build script
├── pc/                       # Cross-platform Windows / Linux telemetry & stream server
│   ├── desk_server.py        # HTTP/UDP server, hot-reload layouts, macros, streams
│   ├── pocketdesk_app.py     # Native Desktop Studio launcher (Dear ImGui / imgui-bundle)
│   ├── imgui_app/            # Native ImGui Studio UI, GPU preview renderer & font/theme manager
│   ├── canvas_games.py       # 30FPS Python vector games + dynamic plugin hot-loader
│   ├── web_ui.html           # Web Studio (preview, JSON/Python editors, AI Studio)
│   ├── dashboards/           # 17 trilingual declarative dashboard JSONs
│   ├── canvas_apps/          # Hot-loaded user/AI Python animation plugins
│   └── macros.example.json   # Clean macro & slot configuration template
└── docs/                     # GitHub Pages interactive live-demo website
    ├── index.html
    └── dashboards_bundle.js
```

## 📄 License
[MIT License](LICENSE)
