package com.pocketdesk.app;

import android.app.Activity;
import android.graphics.Bitmap;
import android.media.AudioManager;
import android.media.ToneGenerator;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;

import org.json.JSONArray;
import org.json.JSONObject;

public class MainActivity extends Activity implements DeskClient.Listener, DeskView.TouchListener {
    private static final int[] CYCLE_OPTIONS = {8, 12, 20, 30};
    private static final int MENU_COUNT = 10;

    private DeskView deskView;
    private DeskClient client;
    private ArcadeEngine arcade;
    private final Handler ui = new Handler(Looper.getMainLooper());

    private JSONArray layouts = null;
    private int currentPage = 1;
    private boolean autoCycle = false;
    private int cycleIdx = 1; // default 12s
    private boolean showHelp = false;
    private boolean showMenu = false;
    private int menuCursor = 0;
    private boolean procRamMode = false;
    private boolean procShowBar = true;
    private float brightness = 0.75f;
    private long lastBackTs = 0L;

    // Dual-Mode Timer (Page 4): Countdown (UP/DOWN) + Stopwatch (Long-press OK -> 00:00 -> OK)
    private int timerMinutes = 25;
    private int timerSec = 25 * 60;
    private boolean timerCountUp = false;
    private boolean timerRunning = false;
    private boolean timerFinished = false;
    private boolean okLongPressed = false;
    private int alarmBeepsLeft = 0;
    private ToneGenerator alarmTone = null;

    private final Runnable alarmTask = new Runnable() {
        @Override
        public void run() {
            if (alarmBeepsLeft <= 0) {
                stopAlarm();
                return;
            }
            try {
                if (alarmTone == null) {
                    alarmTone = new ToneGenerator(AudioManager.STREAM_ALARM, 95);
                }
                alarmTone.startTone(ToneGenerator.TONE_CDMA_ALERT_CALL_GUARD, 420);
            } catch (Exception ignored) {
            }
            alarmBeepsLeft--;
            if (alarmBeepsLeft > 0) {
                ui.postDelayed(this, 850L);
            } else {
                ui.postDelayed(new Runnable() {
                    @Override
                    public void run() {
                        stopAlarm();
                    }
                }, 500L);
            }
        }
    };

    private final Runnable timerTask = new Runnable() {
        @Override
        public void run() {
            if (!timerRunning) return;
            if (timerCountUp) {
                timerSec++;
                syncTimerView();
                ui.postDelayed(this, 1000L);
            } else if (timerSec > 0) {
                timerSec--;
                if (timerSec == 0) {
                    timerRunning = false;
                    timerFinished = true;
                    syncTimerView();
                    startAlarm();
                    showToast("⏰ 倒计时结束！(按任意键停铃)", true);
                    return;
                }
                syncTimerView();
                ui.postDelayed(this, 1000L);
            }
        }
    };

    private void startAlarm() {
        stopAlarm();
        alarmBeepsLeft = 16; // ~14s crisp alarm chimes, or stop immediately on any key
        ui.post(alarmTask);
    }

    private void stopAlarm() {
        alarmBeepsLeft = 0;
        ui.removeCallbacks(alarmTask);
        if (alarmTone != null) {
            try {
                alarmTone.stopTone();
                alarmTone.release();
            } catch (Exception ignored) {
            }
            alarmTone = null;
        }
    }

    private final Runnable cycleTask = new Runnable() {
        @Override
        public void run() {
            if (autoCycle && !showHelp && !showMenu) {
                int n = getPageCount();
                switchPage((currentPage % n) + 1);
                ui.postDelayed(this, CYCLE_OPTIONS[cycleIdx] * 1000L);
            }
        }
    };

    private final Runnable arcadeTask = new Runnable() {
        @Override
        public void run() {
            if (pageIsArcade(currentPage)) {
                arcade.step();
                deskView.invalidate();
                ui.postDelayed(this, 60L);
            }
        }
    };

    private final Runnable clearToastTask = new Runnable() {
        @Override
        public void run() {
            deskView.clearToast();
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        applyFullscreen();
        applyBrightness(brightness);

        I18n.initDefault(getSharedPreferences("pocketdesk_prefs", MODE_PRIVATE).getString("lang", ""));
        arcade = new ArcadeEngine();
        deskView = new DeskView(this);
        deskView.setArcadeEngine(arcade);
        deskView.setTouchListener(this);
        procShowBar = getSharedPreferences("pocketdesk_prefs", MODE_PRIVATE).getBoolean("proc_show_bar", true);
        deskView.setProcShowBar(procShowBar);
        setContentView(deskView);

        client = new DeskClient(this, this);
        deskView.setAppIcons(client.getAppIcons());
        syncClientActivePage();
        syncTimerView();
    }

    @Override
    protected void onResume() {
        super.onResume();
        applyFullscreen();
        client.start();
        restartArcadeIfNeeded();
    }

    @Override
    protected void onPause() {
        super.onPause();
        client.stop();
        ui.removeCallbacks(cycleTask);
        ui.removeCallbacks(arcadeTask);
        ui.removeCallbacks(timerTask);
        stopAlarm();
    }

    private int getPageCount() {
        return (layouts != null && layouts.length() > 0) ? Math.min(10, layouts.length()) : 10;
    }

    private boolean pageNeedsEq(int page) {
        if (layouts == null) return false;
        JSONObject obj = layouts.optJSONObject(page - 1);
        return obj != null && obj.optBoolean("eq_stream", false);
    }

    private boolean pageIsArcade(int page) {
        if (layouts == null) return page == 10;
        JSONObject obj = layouts.optJSONObject(page - 1);
        return obj != null && obj.optBoolean("arcade_demo", false);
    }

    private boolean pageIsAstur(int page) {
        if (layouts == null) return page == 9;
        JSONObject obj = layouts.optJSONObject(page - 1);
        return obj != null && obj.optBoolean("astur_track", false);
    }

    private boolean pageHasProcList(int page) {
        if (layouts == null) return page == 5;
        JSONObject obj = layouts.optJSONObject(page - 1);
        if (obj == null) return false;
        JSONArray w = obj.optJSONArray("widgets");
        if (w == null) return false;
        for (int i = 0; i < w.length(); i++) {
            JSONObject item = w.optJSONObject(i);
            if (item != null && "proc_list".equals(item.optString("type"))) return true;
        }
        return false;
    }

    private boolean pageHasTimer(int page) {
        if (layouts == null) return page == 4;
        JSONObject obj = layouts.optJSONObject(page - 1);
        if (obj == null) return false;
        JSONArray w = obj.optJSONArray("widgets");
        if (w == null) return false;
        for (int i = 0; i < w.length(); i++) {
            JSONObject item = w.optJSONObject(i);
            if (item != null && "timer_card".equals(item.optString("type"))) return true;
        }
        return false;
    }

    private String pageCanvasApp(int page) {
        if (layouts == null) return null;
        JSONObject obj = layouts.optJSONObject(page - 1);
        if (obj == null) return null;
        JSONArray w = obj.optJSONArray("widgets");
        if (w != null) {
            for (int i = 0; i < w.length(); i++) {
                JSONObject item = w.optJSONObject(i);
                if (item != null && "remote_canvas".equals(item.optString("type"))) {
                    String app = item.optString("app", "");
                    if (!app.isEmpty()) return app;
                }
            }
        }
        String top = obj.optString("canvas_stream", "");
        return top.isEmpty() ? null : top;
    }

    private int pageCanvasFps(int page) {
        if (layouts == null) return 30;
        JSONObject obj = layouts.optJSONObject(page - 1);
        if (obj == null) return 30;
        JSONArray w = obj.optJSONArray("widgets");
        if (w != null) {
            for (int i = 0; i < w.length(); i++) {
                JSONObject item = w.optJSONObject(i);
                if (item != null && "remote_canvas".equals(item.optString("type"))) {
                    return Math.max(5, Math.min(60, item.optInt("fps", 30)));
                }
            }
        }
        return 30;
    }

    private long pageMinRefreshMs(int page) {
        if (layouts != null) {
            JSONObject obj = layouts.optJSONObject(page - 1);
            if (obj != null) {
                long minMs = Long.MAX_VALUE;
                int topRef = obj.optInt("refresh_ms", 0);
                if (topRef > 0) minMs = Math.min(minMs, topRef);
                JSONArray w = obj.optJSONArray("widgets");
                if (w != null) {
                    for (int i = 0; i < w.length(); i++) {
                        JSONObject item = w.optJSONObject(i);
                        if (item != null) {
                            int r = item.optInt("refresh_ms", 0);
                            if (r > 0) minMs = Math.min(minMs, r);
                        }
                    }
                }
                if (minMs < Long.MAX_VALUE) {
                    return Math.max(150L, Math.min(5000L, minMs));
                }
            }
        }
        if (pageIsAstur(page)) return 200L;
        if (pageIsArcade(page) || pageCanvasApp(page) != null) return 1000L;
        if (pageNeedsEq(page)) return 400L;
        return 500L;
    }

    private void syncClientActivePage() {
        client.setActivePage(
                currentPage,
                pageNeedsEq(currentPage),
                pageMinRefreshMs(currentPage),
                pageCanvasApp(currentPage),
                pageCanvasFps(currentPage)
        );
    }

    private void syncTimerView() {
        deskView.setTimerState(timerMinutes * 60, timerSec, timerCountUp, timerRunning, timerFinished);
    }

    private void clearTimerToZero() {
        stopAlarm();
        timerRunning = false;
        timerFinished = false;
        timerCountUp = true;
        timerMinutes = 0;
        timerSec = 0;
        ui.removeCallbacks(timerTask);
        syncTimerView();
        showToast("已清零 (按 OK 开始正计时)", true);
    }

    private void adjustTimerMinutes(int delta) {
        stopAlarm();
        timerFinished = false;
        if (timerCountUp) {
            // Switch from stopwatch/zero mode into countdown mode
            timerCountUp = false;
            timerRunning = false;
            ui.removeCallbacks(timerTask);
            timerMinutes = Math.max(1, Math.min(180, delta > 0 ? 1 : 1));
            timerSec = timerMinutes * 60;
        } else {
            timerMinutes = Math.max(1, Math.min(180, timerMinutes + delta));
            if (timerRunning) {
                timerSec = Math.max(1, timerSec + delta * 60);
            } else {
                timerSec = timerMinutes * 60;
            }
        }
        syncTimerView();
        showToast("倒计时：" + timerMinutes + " 分钟", true);
    }

    private void toggleTimerStartPause() {
        stopAlarm();
        if (timerFinished) {
            // After countdown finishes, short-press OK clears to 00:00 and starts stopwatch? No: clear to 00:00 ready!
            clearTimerToZero();
            return;
        }
        if (timerSec == 0 && !timerRunning) {
            // At 00:00 -> Start Stopwatch (正计时)!
            timerCountUp = true;
            timerRunning = true;
            ui.removeCallbacks(timerTask);
            ui.postDelayed(timerTask, 1000L);
            syncTimerView();
            showToast("正计时开始", true);
            return;
        }
        timerRunning = !timerRunning;
        ui.removeCallbacks(timerTask);
        if (timerRunning) {
            ui.postDelayed(timerTask, 1000L);
            showToast(timerCountUp ? "正计时继续" : "倒计时开始", true);
        } else {
            showToast(timerCountUp ? "正计时已暂停" : "倒计时已暂停", true);
        }
        syncTimerView();
    }

    private void restartArcadeIfNeeded() {
        ui.removeCallbacks(arcadeTask);
        if (pageIsArcade(currentPage)) {
            ui.postDelayed(arcadeTask, 60L);
        }
    }

    private void syncMenuView() {
        deskView.setMenuState(showMenu, menuCursor, autoCycle,
                CYCLE_OPTIONS[cycleIdx], Math.round(brightness * 100), procRamMode, procShowBar);
    }

    private void applyFullscreen() {
        View decor = getWindow().getDecorView();
        decor.setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
    }

    private void applyBrightness(float b) {
        brightness = Math.max(0.10f, Math.min(1.0f, b));
        WindowManager.LayoutParams lp = getWindow().getAttributes();
        lp.screenBrightness = brightness;
        getWindow().setAttributes(lp);
    }

    private void switchPage(int page) {
        int maxP = getPageCount();
        if (page < 1) page = maxP;
        if (page > maxP) page = 1;
        currentPage = page;
        syncClientActivePage();
        deskView.setPage(page);
        restartArcadeIfNeeded();
    }

    private void setAutoCycleEnabled(boolean enabled) {
        autoCycle = enabled;
        deskView.setAutoCycle(autoCycle);
        ui.removeCallbacks(cycleTask);
        if (autoCycle) {
            ui.postDelayed(cycleTask, CYCLE_OPTIONS[cycleIdx] * 1000L);
        }
    }

    private void showToast(String msg, boolean ok) {
        ui.removeCallbacks(clearToastTask);
        deskView.showToast(msg, ok);
        ui.postDelayed(clearToastTask, 2200L);
    }

    private void fireMacro(final String keyName) {
        deskView.flashMacroKey(keyName);
        client.triggerMacro(keyName, new DeskClient.MacroCallback() {
            @Override
            public void onResult(final boolean ok, final String key, final String msg) {
                ui.post(new Runnable() {
                    @Override
                    public void run() {
                        showToast((ok ? "✓ " : "✗ ") + key + " · " + msg, ok);
                    }
                });
            }
        });
    }

    private void handleMenuAction(int dir) {
        // dir: 0 = OK/Enter, -1 = Left, +1 = Right
        switch (menuCursor) {
            case 0: // Live Language Switch (ZH / JA / EN)
                String nl = I18n.cycleLang(dir);
                getSharedPreferences("pocketdesk_prefs", MODE_PRIVATE)
                        .edit().putString("lang", nl).apply();
                showToast(I18n.t("toast_lang"), true);
                break;
            case 1: // Auto-cycle toggle
                setAutoCycleEnabled(!autoCycle);
                break;
            case 2: // Cycle interval
                int step = (dir < 0) ? -1 : 1;
                cycleIdx = (cycleIdx + step + CYCLE_OPTIONS.length) % CYCLE_OPTIONS.length;
                if (autoCycle) setAutoCycleEnabled(true);
                break;
            case 3: // Brightness
                applyBrightness(brightness + (dir < 0 ? -0.10f : 0.10f));
                break;
            case 4: // Process rank sort
                procRamMode = !procRamMode;
                deskView.setProcRamMode(procRamMode);
                break;
            case 5: // Process rank percentage bar toggle
                procShowBar = !procShowBar;
                getSharedPreferences("pocketdesk_prefs", MODE_PRIVATE)
                        .edit().putBoolean("proc_show_bar", procShowBar).apply();
                deskView.setProcShowBar(procShowBar);
                showToast(procShowBar ? I18n.t("toast_bar_show") : I18n.t("toast_bar_hide"), true);
                break;
            case 6: // Local Arcade Demo game
                arcade.setMode(arcade.getMode() + (dir < 0 ? -1 : 1));
                break;
            case 7: // Reload layouts & reconnect
                if (dir == 0) {
                    showMenu = false;
                    client.triggerRediscover();
                    showToast(I18n.t("toast_reconnect"), true);
                }
                break;
            case 8: // Open Help / Connection info
                if (dir == 0) {
                    showMenu = false;
                    showHelp = true;
                    deskView.setShowHelp(true);
                }
                break;
            case 9: // Exit app
                if (dir == 0) {
                    finish();
                }
                break;
        }
        syncMenuView();
    }

    @Override
    public boolean onKeyLongPress(int keyCode, KeyEvent event) {
        if ((keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER)
                && !showMenu && !showHelp && pageHasTimer(currentPage)) {
            okLongPressed = true;
            clearTimerToZero();
            return true;
        }
        return super.onKeyLongPress(keyCode, event);
    }

    @Override
    public boolean onKeyUp(int keyCode, KeyEvent event) {
        if ((keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER)
                && !showMenu && !showHelp && pageHasTimer(currentPage)) {
            if (okLongPressed) {
                okLongPressed = false;
                return true;
            }
            toggleTimerStartPause();
            return true;
        }
        return super.onKeyUp(keyCode, event);
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        // Any keypress silences active countdown alarm
        if (alarmBeepsLeft > 0) {
            stopAlarm();
        }
        // III Key (F12) -> Toggle Settings & Control Menu!
        if (keyCode == KeyEvent.KEYCODE_F12) {
            if (showHelp) {
                showHelp = false;
                deskView.setShowHelp(false);
            } else {
                showMenu = !showMenu;
                syncMenuView();
            }
            return true;
        }

        // Menu Navigation Mode
        if (showMenu) {
            if (keyCode == KeyEvent.KEYCODE_DPAD_UP) {
                menuCursor = (menuCursor - 1 + MENU_COUNT) % MENU_COUNT;
                syncMenuView();
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_DPAD_DOWN) {
                menuCursor = (menuCursor + 1) % MENU_COUNT;
                syncMenuView();
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_DPAD_LEFT) {
                handleMenuAction(-1);
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_DPAD_RIGHT) {
                handleMenuAction(1);
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER) {
                handleMenuAction(0);
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_BACK) {
                showMenu = false;
                syncMenuView();
                return true;
            }
            return true;
        }

        // Number keys 1..9 -> Pages 1..9; Key 0 -> Page 10!
        if (keyCode >= KeyEvent.KEYCODE_1 && keyCode <= KeyEvent.KEYCODE_9) {
            showHelp = false;
            deskView.setShowHelp(false);
            switchPage(keyCode - KeyEvent.KEYCODE_0);
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_0) {
            showHelp = false;
            deskView.setShowHelp(false);
            switchPage(10);
            return true;
        }

        if (keyCode == KeyEvent.KEYCODE_DPAD_LEFT) {
            showHelp = false;
            deskView.setShowHelp(false);
            switchPage(currentPage - 1);
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_DPAD_RIGHT) {
            showHelp = false;
            deskView.setShowHelp(false);
            switchPage(currentPage + 1);
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_DPAD_UP) {
            String cApp = pageCanvasApp(currentPage);
            if (cApp != null) {
                client.sendCanvasInput(cApp, "up");
            } else if (pageHasTimer(currentPage)) {
                adjustTimerMinutes(1);
            }
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_DPAD_DOWN) {
            String cApp = pageCanvasApp(currentPage);
            if (cApp != null) {
                client.sendCanvasInput(cApp, "down");
            } else if (pageHasTimer(currentPage)) {
                adjustTimerMinutes(-1);
            }
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER) {
            String cApp = pageCanvasApp(currentPage);
            if (showHelp) {
                client.triggerRediscover();
                showToast("正在重新搜索电脑...", true);
            } else if (cApp != null) {
                client.sendCanvasInput(cApp, "ok");
                showToast("已发送交互指令 (OK)", true);
            } else if (pageHasTimer(currentPage)) {
                if (event.getRepeatCount() == 0) {
                    okLongPressed = false;
                    event.startTracking();
                }
            } else if (pageHasProcList(currentPage)) {
                procRamMode = !procRamMode;
                deskView.setProcRamMode(procRamMode);
                showToast(procRamMode ? "进程排行：按内存排序" : "进程排行：按 CPU 排序", true);
            } else if (pageIsArcade(currentPage)) {
                arcade.nextGameManual();
                deskView.invalidate();
                showToast("切换演示游戏：" + arcade.getModeName(), true);
            } else {
                client.triggerRediscover();
                showToast("刷新布局与连接...", true);
            }
            return true;
        }

        String cApp = pageCanvasApp(currentPage);
        if (cApp != null) {
            if (keyCode == KeyEvent.KEYCODE_F1) { client.sendCanvasInput(cApp, "left"); return true; }
            if (keyCode == KeyEvent.KEYCODE_F2) { client.sendCanvasInput(cApp, "right"); return true; }
            if (keyCode == KeyEvent.KEYCODE_F3) { client.sendCanvasInput(cApp, "reset"); showToast("游戏已重置", true); return true; }
        }

        switch (keyCode) {
            case KeyEvent.KEYCODE_F1: fireMacro("F1"); return true;
            case KeyEvent.KEYCODE_F2: fireMacro("F2"); return true;
            case KeyEvent.KEYCODE_F3: fireMacro("F3"); return true;
            case KeyEvent.KEYCODE_F4: fireMacro("F4"); return true;
            case KeyEvent.KEYCODE_CALL: fireMacro("CALL"); return true;
            case KeyEvent.KEYCODE_STAR: fireMacro("STAR"); return true;
            case KeyEvent.KEYCODE_POUND: fireMacro("POUND"); return true;
            case KeyEvent.KEYCODE_VOLUME_UP: fireMacro("VOL_UP"); return true;
            case KeyEvent.KEYCODE_VOLUME_DOWN: fireMacro("VOL_DOWN"); return true;
            case KeyEvent.KEYCODE_BACK:
                if (showHelp) {
                    showHelp = false;
                    deskView.setShowHelp(false);
                    return true;
                }
                long now = System.currentTimeMillis();
                if (now - lastBackTs < 2000L) {
                    finish();
                } else {
                    lastBackTs = now;
                    showToast("再按一次返回键退出", true);
                }
                return true;
            default:
                return super.onKeyDown(keyCode, event);
        }
    }

    @Override
    public void onTouchPage(int page) {
        if (alarmBeepsLeft > 0) stopAlarm();
        switchPage(page);
    }

    @Override
    public void onTouchSwipePage(int dir) {
        if (alarmBeepsLeft > 0) stopAlarm();
        switchPage(currentPage + dir);
    }

    @Override
    public void onTouchToggleMenu() {
        showMenu = !showMenu;
        syncMenuView();
    }

    @Override
    public void onTouchCloseOverlay() {
        showMenu = false;
        showHelp = false;
        deskView.setShowHelp(false);
        syncMenuView();
    }

    @Override
    public void onTouchMenuRow(int row, int dir) {
        menuCursor = row;
        handleMenuAction(dir);
    }

    @Override
    public void onTouchPrimaryAction() {
        if (alarmBeepsLeft > 0) { stopAlarm(); return; }
        if (pageHasTimer(currentPage)) {
            toggleTimerStartPause();
        } else if (pageHasProcList(currentPage)) {
            procRamMode = !procRamMode;
            deskView.setProcRamMode(procRamMode);
            showToast(procRamMode ? "进程排行：按内存排序" : "进程排行：按 CPU 排序", true);
        } else if (pageIsArcade(currentPage)) {
            arcade.nextGameManual();
            deskView.invalidate();
            showToast("切换演示游戏：" + arcade.getModeName(), true);
        } else {
            showMenu = true;
            syncMenuView();
        }
    }

    @Override
    public void onTouchTimerAdjust(int deltaMin) {
        if (pageHasTimer(currentPage)) {
            adjustTimerMinutes(deltaMin);
        }
    }

    @Override
    public void onTouchMacroKey(String keyName) {
        if (keyName != null && !keyName.isEmpty()) {
            fireMacro(keyName);
        }
    }

    @Override
    public void onLayouts(final JSONArray pages) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                boolean hadLayouts = (layouts != null);
                layouts = pages;
                if (currentPage > pages.length()) currentPage = 1;
                deskView.setLayouts(pages);
                syncClientActivePage();
                restartArcadeIfNeeded();
                if (hadLayouts) {
                    showToast("布局已热重载 (" + pages.length() + " 页)", true);
                }
            }
        });
    }

    @Override
    public void onData(final DeskData data, final Bitmap albumArt, final String endpoint, final int latencyMs) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                deskView.updateData(data, albumArt, endpoint, latencyMs);
            }
        });
    }

    @Override
    public void onRemotePage(final int page) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                switchPage(page);
            }
        });
    }

    @Override
    public void onEq(final int[] eq, final int[] peaks) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                deskView.updateEq(eq, peaks);
            }
        });
    }

    @Override
    public void onCanvasFrame(final String app, final JSONArray cmds) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                deskView.updateCanvasFrame(app, cmds);
            }
        });
    }

    @Override
    public void onStatus(final boolean connected, final String statusText, final String endpoint) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                deskView.updateStatus(connected, statusText, endpoint);
            }
        });
    }
}
