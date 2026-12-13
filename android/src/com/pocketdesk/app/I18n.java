package com.pocketdesk.app;

import org.json.JSONObject;

import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

/**
 * Lightweight live ZH / JA / EN localization engine for PocketDesk.
 * Supports instant language switching without restarting Activity, plus
 * resolving trilingual JSON objects {"zh": "...", "ja": "...", "en": "..."}.
 */
public final class I18n {
    public static final String ZH = "zh";
    public static final String JA = "ja";
    public static final String EN = "en";
    public static final String[] LANGS = {ZH, JA, EN};

    private static volatile String curLang = ZH;
    private static final Map<String, String[]> DICT = new HashMap<String, String[]>();

    static {
        // [0] = zh, [1] = ja, [2] = en
        put("lang_name", "中文", "日本語", "English");
        put("menu_title", "POCKETDESK · 设置菜单", "POCKETDESK · 設定メニュー", "POCKETDESK · SETTINGS");
        put("menu_hint", "方向键选择 / 左右调整 / OK 确认 / 点外侧关闭", "十字キー選択 / 左右調整 / OK決定 / 外側タップで閉じる", "D-Pad/Tap · Left/Right Adjust · OK Confirm");
        put("menu_lang", "界面语言 / Language", "表示言語 / Language", "Language / 语言");
        put("menu_cycle", "自动轮播屏幕", "自動スライド切替", "Auto Cycle Pages");
        put("menu_cycle_sec", "轮播间隔时间", "切替間隔", "Cycle Interval");
        put("menu_bright", "屏幕亮度", "画面の明るさ", "Screen Brightness");
        put("menu_proc_sort", "进程排行排序", "プロセス並び順", "Process Sort");
        put("menu_proc_bar", "进程百分比条", "プロセス進捗バー", "Process Bars");
        put("menu_arcade", "本地街机演示游戏", "ローカルデモゲーム", "Local Arcade Game");
        put("menu_reload", "刷新布局与重连电脑", "レイアウト更新・再接続", "Reload & Reconnect");
        put("menu_help", "查看按键说明与连接", "操作ガイド・接続情報", "Controls & Connection");
        put("menu_exit", "退出 PocketDesk", "PocketDesk を終了", "Exit PocketDesk");

        put("on", "已开启", "オン", "ON");
        put("off", "已关闭", "オフ", "OFF");
        put("shown", "已显示", "表示", "SHOW");
        put("hidden", "已隐藏", "非表示", "HIDE");
        put("sec_suffix", " 秒", " 秒", " s");
        put("cpu_first", "CPU 优先", "CPU 優先", "By CPU");
        put("ram_first", "内存优先", "メモリ優先", "By RAM");
        put("tap_ok", "点击 / OK", "タップ / OK", "Tap / OK");

        put("wait_sub", "桌面副屏 · 声明式 JSON & 长连接引擎", "デスクトップ副画面 · JSON & リアルタイム描画", "Desktop Sub-Display · JSON & Live Stream");
        put("wait_search", "正在搜索电脑 (USB / Wi-Fi)...", "PC を検索中 (USB / Wi-Fi)...", "Searching PC (USB / Wi-Fi)...");
        put("wait_run_pc", "请在电脑上运行：", "PC で以下を実行してください：", "Run on your PC:");
        put("wait_proto", "支持 USB (ADB) 或 局域网 Wi-Fi 自动发现", "USB (ADB) / LAN Wi-Fi 自動検出に対応", "Supports USB (ADB) & LAN Wi-Fi Discovery");
        put("wait_tip", "按 [OK] 立即重新搜索  ·  点右上角打开菜单", "[OK] で再検索 · 右上タップでメニュー", "Press [OK] to Retry · Top-Right for Menu");
        put("disconnected", "未连接", "未接続", "Offline");
        put("reconnecting", "连接已断开，正在重连...", "切断されました。再接続中...", "Disconnected, reconnecting...");

        put("help_title", "POCKETDESK · 按键与连接", "POCKETDESK · 操作と接続", "POCKETDESK · HELP & LINK");
        put("help_conn", "状态：已连接", "状態：接続済み", "Status: Connected");
        put("help_disc", "状态：未连接", "状態：未接続", "Status: Offline");
        put("help_addr", "地址：", "アドレス：", "Host: ");
        put("help_r1", "直接切换 1~10 号仪表盘", "1〜10 番ダッシュボードへ切替", "Switch dashboards 1–10");
        put("help_r2", "打开设置菜单 (支持三语切换)", "設定メニューを開く (言語切替)", "Open Settings (ZH/JA/EN)");
        put("help_r3", "切换上一页 / 下一页", "前 / 次のページへ切替", "Previous / Next page");
        put("help_r4", "计时页调分钟 / 游戏页操控", "タイマー調整 / ゲーム操作", "Timer adjust / Game control");
        put("help_r5", "计时开始暂停 / 进程切CPU内存", "タイマー開始 / プロセス切替", "Timer toggle / Proc sort");
        put("help_r6", "触发电脑快捷宏 1 ~ 4", "PC マクロ 1〜4 を実行", "Trigger PC macros 1–4");
        put("help_r7", "Web Studio 改 JSON 热重载", "Web Studio から即座に反映", "Live JSON hot-reload");
        put("help_r8", "长连接 30FPS Python 实时推流", "30FPS Python 描画ストリーム", "30FPS Python live canvas");
        put("help_foot", "按 [返回] 或点击任意处关闭 · 按 [OK] 重连", "[戻る] またはタップで閉じる · [OK] 再接続", "Tap / [Back] to Close · [OK] Reconnect");

        put("canvas_conn", "PYTHON 实时画布连接中...", "PYTHON ライブ描画に接続中...", "CONNECTING PYTHON CANVAS...");
        put("toast_lang", "已切换语言：中文", "言語を変更：日本語", "Language: English");
        put("toast_reloaded", "布局已热重载", "レイアウトを更新しました", "Layouts hot-reloaded");
        put("toast_reconnect", "正在刷新布局与连接...", "再接続とレイアウト更新中...", "Reloading & reconnecting...");
        put("toast_proc_ram", "进程排行：按内存排序", "プロセス：メモリ順", "Processes: Sort by RAM");
        put("toast_proc_cpu", "进程排行：按 CPU 排序", "プロセス：CPU 順", "Processes: Sort by CPU");
        put("toast_bar_show", "进程百分比条：已显示", "進捗バー：表示", "Process bars: SHOWN");
        put("toast_bar_hide", "进程百分比条：已隐藏", "進捗バー：非表示", "Process bars: HIDDEN");
        put("toast_back_exit", "再按一次返回键退出", "もう一度戻ると終了します", "Press Back again to exit");
        put("toast_game_reset", "游戏已重置", "ゲームをリセットしました", "Game reset");
        put("toast_sent_ok", "已发送交互指令", "操作コマンドを送信しました", "Input sent");
    }

    private static void put(String k, String zh, String ja, String en) {
        DICT.put(k, new String[]{zh, ja, en});
    }

    public static void initDefault(String saved) {
        if (ZH.equals(saved) || JA.equals(saved) || EN.equals(saved)) {
            curLang = saved;
            return;
        }
        String sys = Locale.getDefault().getLanguage();
        if ("ja".equalsIgnoreCase(sys)) curLang = JA;
        else if ("zh".equalsIgnoreCase(sys)) curLang = ZH;
        else curLang = EN;
    }

    public static String getLang() {
        return curLang;
    }

    public static void setLang(String lang) {
        if (ZH.equals(lang) || JA.equals(lang) || EN.equals(lang)) {
            curLang = lang;
        }
    }

    public static String cycleLang(int dir) {
        int idx = 0;
        for (int i = 0; i < LANGS.length; i++) {
            if (LANGS[i].equals(curLang)) { idx = i; break; }
        }
        int step = (dir < 0) ? -1 : 1;
        curLang = LANGS[(idx + step + LANGS.length) % LANGS.length];
        return curLang;
    }

    public static int langIndex() {
        if (JA.equals(curLang)) return 1;
        if (EN.equals(curLang)) return 2;
        return 0;
    }

    public static String t(String key) {
        String[] arr = DICT.get(key);
        if (arr == null) return key;
        return arr[langIndex()];
    }

    public static String procTitle(int maxN, boolean ramMode) {
        if (JA.equals(curLang)) {
            return ramMode ? ("TOP " + maxN + " メモリ") : ("TOP " + maxN + " CPU");
        }
        if (EN.equals(curLang)) {
            return ramMode ? ("TOP " + maxN + " RAM PROCS") : ("TOP " + maxN + " CPU PROCS");
        }
        return ramMode ? ("TOP " + maxN + " 内存进程") : ("TOP " + maxN + " CPU 进程");
    }

    /**
     * Resolves either a plain String or a trilingual JSONObject {"zh":..., "ja":..., "en":...}.
     */
    public static String resolveJson(JSONObject parent, String key, String fallback) {
        if (parent == null || !parent.has(key)) return fallback;
        Object raw = parent.opt(key);
        if (raw instanceof JSONObject) {
            JSONObject obj = (JSONObject) raw;
            String v = obj.optString(curLang, "");
            if (!v.isEmpty()) return v;
            v = obj.optString(EN, "");
            if (!v.isEmpty()) return v;
            v = obj.optString(ZH, "");
            if (!v.isEmpty()) return v;
            return fallback;
        }
        if (raw == null || raw == JSONObject.NULL) return fallback;
        return String.valueOf(raw);
    }
}
