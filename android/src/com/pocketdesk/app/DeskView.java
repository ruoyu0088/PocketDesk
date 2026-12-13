package com.pocketdesk.app;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.os.SystemClock;
import android.view.MotionEvent;
import android.view.View;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Pure declarative JSON Canvas Renderer for KY-42C (480x854).
 * Zero hardcoded dashboards — all layouts are pushed by Python (pc/dashboards/*.json)
 * and hot-reloaded live whenever edited!
 */
public class DeskView extends View {
    private static final float VW = 480f;
    private static final float VH = 854f;

    private static final int C_BG       = 0xFF060910;
    private static final int C_CARD     = 0xFF101624;
    private static final int C_CARD_ALT = 0xFF131B2E;
    private static final int C_BORDER   = 0xFF233352;
    private static final int C_TRACK    = 0xFF1D273D;
    private static final int C_WHITE    = 0xFFF4F7FF;
    private static final int C_MUTED    = 0xFF8B9BB8;
    private static final int C_CYAN     = 0xFF00E5FF;
    private static final int C_GREEN    = 0xFF30D158;
    private static final int C_AMBER    = 0xFFFFD60A;
    private static final int C_ORANGE   = 0xFFFF9F0A;
    private static final int C_RED      = 0xFFFF453A;
    private static final int C_PURPLE   = 0xFFBF5AF2;
    private static final int C_PINK     = 0xFFFF375F;

    private static final Map<String, String> KEY_BADGES = new HashMap<String, String>();
    static {
        KEY_BADGES.put("F1", "F1");
        KEY_BADGES.put("F2", "F2");
        KEY_BADGES.put("F3", "F3");
        KEY_BADGES.put("F4", "F4");
        KEY_BADGES.put("CALL", "CALL");
        KEY_BADGES.put("STAR", "* 键");
        KEY_BADGES.put("POUND", "# 键");
        KEY_BADGES.put("VOL_UP", "I 键");
        KEY_BADGES.put("VOL_DOWN", "II 键");
    }

    private final Paint pFill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pStroke = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pText = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pMono = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF tmpRect = new RectF();
    private final Path tmpPath = new Path();

    private JSONArray layouts = null;
    private DeskData data = null;
    private Bitmap albumArt = null;
    private Map<String, Bitmap> appIcons = null;
    private ArcadeEngine arcade = null;
    private final Map<Integer, DeskData> widgetDataCache = new HashMap<Integer, DeskData>();
    private final Map<Integer, Long> widgetLastRefreshMs = new HashMap<Integer, Long>();
    private String canvasFrameApp = null;
    private JSONArray canvasFrameCmds = null;
    private boolean connected = false;
    private String statusText = "正在搜索电脑 (USB / Wi-Fi)...";
    private String endpoint = "未连接";
    private int latencyMs = 0;

    private int page = 1;
    private boolean autoCycle = false;
    private int cycleSec = 12;
    private int brightnessPct = 75;
    private boolean showHelp = false;
    private boolean showMenu = false;
    private int menuCursor = 0;
    private boolean procRamMode = false;
    private boolean procShowBar = true;

    private int timerTotalSec = 25 * 60;
    private int timerSec = 25 * 60;
    private boolean timerCountUp = false;
    private boolean timerRunning = false;
    private boolean timerFinished = false;

    private String toastText = null;
    private boolean toastOk = true;
    private String flashKey = null;
    private long flashUntil = 0L;

    public interface TouchListener {
        void onTouchPage(int page);
        void onTouchSwipePage(int dir);
        void onTouchToggleMenu();
        void onTouchCloseOverlay();
        void onTouchMenuRow(int row, int dir);
        void onTouchPrimaryAction();
        void onTouchTimerAdjust(int deltaMin);
        void onTouchMacroKey(String keyName);
    }

    private TouchListener touchListener = null;
    private float downVx, downVy;
    private boolean swiped = false;
    private float renderScale = 1f, renderOffX = 0f, renderOffY = 0f;

    public void setTouchListener(TouchListener l) {
        this.touchListener = l;
    }

    public DeskView(Context ctx) {
        super(ctx);
        pFill.setStyle(Paint.Style.FILL);
        pStroke.setStyle(Paint.Style.STROKE);
        pText.setTypeface(Typeface.create(Typeface.SANS_SERIF, Typeface.NORMAL));
        pMono.setTypeface(Typeface.create(Typeface.MONOSPACE, Typeface.BOLD));
    }

    public void setLayouts(JSONArray pages) {
        this.layouts = pages;
        widgetDataCache.clear();
        widgetLastRefreshMs.clear();
        invalidate();
    }

    public void setAppIcons(Map<String, Bitmap> icons) {
        this.appIcons = icons;
    }

    public void setArcadeEngine(ArcadeEngine engine) {
        this.arcade = engine;
    }

    public void setMenuState(boolean open, int cursor, boolean ac, int sec, int brPct, boolean ramMode, boolean showBar) {
        this.showMenu = open;
        this.menuCursor = cursor;
        this.autoCycle = ac;
        this.cycleSec = sec;
        this.brightnessPct = brPct;
        this.procRamMode = ramMode;
        this.procShowBar = showBar;
        invalidate();
    }

    public void setTimerState(int totalSec, int sec, boolean countUp, boolean running, boolean finished) {
        this.timerTotalSec = Math.max(0, totalSec);
        this.timerSec = Math.max(0, sec);
        this.timerCountUp = countUp;
        this.timerRunning = running;
        this.timerFinished = finished;
        invalidate();
    }

    public void updateData(DeskData d, Bitmap art, String ep, int latMs) {
        if (this.data != null) {
            if (this.data.eq != null && this.data.eq.length > 0 && isCurrentPageEq()) {
                d.eq = this.data.eq;
                d.eqPeaks = this.data.eqPeaks;
            }
            if ((d.macros == null || d.macros.isEmpty()) && this.data.macros != null && !this.data.macros.isEmpty()) {
                d.macros = this.data.macros;
            }
            if ((d.disks == null || d.disks.isEmpty()) && this.data.disks != null && !this.data.disks.isEmpty()) {
                d.disks = this.data.disks;
            }
            if ((d.forecast == null || d.forecast.isEmpty()) && this.data.forecast != null && !this.data.forecast.isEmpty()) {
                d.forecast = this.data.forecast;
            }
            if ((d.topCpu == null || d.topCpu.isEmpty()) && this.data.topCpu != null && !this.data.topCpu.isEmpty()) {
                d.topCpu = this.data.topCpu;
                d.topMem = this.data.topMem;
            }
        }
        this.data = d;
        this.albumArt = art;
        this.connected = true;
        this.endpoint = ep;
        this.latencyMs = latMs;
        invalidate();
    }

    public void updateEq(int[] eq, int[] peaks) {
        if (this.data != null && isCurrentPageEq()) {
            this.data.eq = eq;
            this.data.eqPeaks = peaks;
            invalidate();
        }
    }

    public void updateCanvasFrame(String app, JSONArray cmds) {
        this.canvasFrameApp = app;
        this.canvasFrameCmds = cmds;
        invalidate();
    }

    private boolean isCurrentPageEq() {
        if (layouts == null) return false;
        JSONObject cur = layouts.optJSONObject(page - 1);
        return cur != null && cur.optBoolean("eq_stream", false);
    }

    public void updateStatus(boolean conn, String text, String ep) {
        this.connected = conn;
        this.statusText = text;
        this.endpoint = ep;
        invalidate();
    }

    public void setPage(int p) {
        if (this.page != p) {
            widgetDataCache.clear();
            widgetLastRefreshMs.clear();
            canvasFrameCmds = null;
        }
        this.page = p;
        invalidate();
    }

    public void setAutoCycle(boolean ac) {
        this.autoCycle = ac;
        invalidate();
    }

    public void setShowHelp(boolean h) {
        this.showHelp = h;
        invalidate();
    }

    public void setProcRamMode(boolean ram) {
        this.procRamMode = ram;
        invalidate();
    }

    public void setProcShowBar(boolean show) {
        this.procShowBar = show;
        invalidate();
    }

    public void showToast(String msg, boolean ok) {
        this.toastText = msg;
        this.toastOk = ok;
        invalidate();
    }

    public void clearToast() {
        this.toastText = null;
        invalidate();
    }

    public void flashMacroKey(String key) {
        this.flashKey = key;
        this.flashUntil = System.currentTimeMillis() + 500L;
        invalidate();
        postDelayed(new Runnable() {
            @Override
            public void run() {
                invalidate();
            }
        }, 520L);
    }

    @Override
    protected void onDraw(Canvas c) {
        super.onDraw(c);
        c.drawColor(C_BG);
        c.save();
        float sx = getWidth() / VW;
        float sy = getHeight() / VH;
        renderScale = Math.min(sx, sy);
        renderOffX = (getWidth() - VW * renderScale) / 2f;
        renderOffY = (getHeight() - VH * renderScale) / 2f;
        c.translate(renderOffX, renderOffY);
        c.scale(renderScale, renderScale);
        c.clipRect(0, 0, VW, VH);

        if (data == null || layouts == null || layouts.length() == 0) {
            drawWaitingScreen(c);
        } else {
            JSONObject spec = layouts.optJSONObject(Math.min(Math.max(0, page - 1), layouts.length() - 1));
            if (spec != null) {
                renderLayout(c, spec, data);
            }
        }

        drawBottomNavBar(c);
        if (showMenu) drawSettingsMenu(c);
        if (showHelp) drawHelpOverlay(c);
        if (toastText != null) drawToast(c, toastText, toastOk);
        c.restore();
    }

    @Override
    public boolean onTouchEvent(MotionEvent ev) {
        if (touchListener == null) return super.onTouchEvent(ev);
        float vx = (ev.getX() - renderOffX) / Math.max(0.01f, renderScale);
        float vy = (ev.getY() - renderOffY) / Math.max(0.01f, renderScale);

        switch (ev.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                downVx = vx;
                downVy = vy;
                swiped = false;
                return true;
            case MotionEvent.ACTION_MOVE:
                if (Math.abs(vx - downVx) > 20f || Math.abs(vy - downVy) > 20f) swiped = true;
                return true;
            case MotionEvent.ACTION_UP:
                float dx = vx - downVx;
                float dy = vy - downVy;
                if (swiped) {
                    if (!showMenu && !showHelp) {
                        if (Math.abs(dx) > 55f && Math.abs(dx) > Math.abs(dy) * 1.2f) {
                            touchListener.onTouchSwipePage(dx < 0 ? 1 : -1);
                        } else if (Math.abs(dy) > 65f && Math.abs(dy) > Math.abs(dx) * 1.2f) {
                            touchListener.onTouchTimerAdjust(dy < 0 ? 1 : -1);
                        }
                    }
                } else {
                    handleTouchTap(vx, vy);
                }
                return true;
        }
        return super.onTouchEvent(ev);
    }

    private void handleTouchTap(float vx, float vy) {
        if (showHelp) {
            touchListener.onTouchCloseOverlay();
            return;
        }
        if (showMenu) {
            if (vx < 22f || vx > 458f || vy < 62f || vy > 776f) {
                touchListener.onTouchCloseOverlay();
                return;
            }
            float relY = vy - 166f;
            if (relY >= 0f) {
                int idx = (int) (relY / 58f);
                if (idx >= 0 && idx < 10) {
                    int dir = (idx == 0 || idx == 2 || idx == 3 || idx == 6) ? (vx < 240f ? -1 : 1) : 0;
                    touchListener.onTouchMenuRow(idx, dir);
                }
            }
            return;
        }
        // Bottom 1..10 page nav pills
        if (vy >= 808f) {
            int count = (layouts != null && layouts.length() > 0) ? Math.min(10, layouts.length()) : 10;
            int idx = Math.max(1, Math.min(count, 1 + (int) ((vx - 12f) / (456f / count))));
            touchListener.onTouchPage(idx);
            return;
        }
        // Top-right corner tap -> open Settings Menu
        if (vy < 76f && vx > 340f) {
            touchListener.onTouchToggleMenu();
            return;
        }
        // Check if current page has a macro_grid and tap hit a macro tile
        if (layouts != null && layouts.length() > 0) {
            JSONObject spec = layouts.optJSONObject(Math.min(Math.max(0, page - 1), layouts.length() - 1));
            if (spec != null) {
                JSONArray ws = spec.optJSONArray("widgets");
                if (ws != null) {
                    for (int i = 0; i < ws.length(); i++) {
                        JSONObject w = ws.optJSONObject(i);
                        if (w != null && "macro_grid".equals(w.optString("type"))) {
                            float gx = (float) w.optDouble("x"), gy = (float) w.optDouble("y");
                            float gw = (float) w.optDouble("w"), gh = (float) w.optDouble("h");
                            if (vx >= gx && vx <= gx + gw && vy >= gy && vy <= gy + gh) {
                                int cols = Math.max(1, w.optInt("cols", 3));
                                JSONArray ks = w.optJSONArray("keys");
                                int total = (ks != null && ks.length() > 0) ? ks.length() : 9;
                                int rows = (total + cols - 1) / cols;
                                int cIdx = Math.max(0, Math.min(cols - 1, (int) ((vx - gx) / (gw / cols))));
                                int rIdx = Math.max(0, Math.min(rows - 1, (int) ((vy - gy) / (gh / rows))));
                                int kIdx = rIdx * cols + cIdx;
                                if (ks != null && kIdx < ks.length()) {
                                    touchListener.onTouchMacroKey(ks.optString(kIdx));
                                    return;
                                }
                            }
                        }
                    }
                }
            }
        }
        touchListener.onTouchPrimaryAction();
    }

    // -----------------------------------------------------------------------
    // Declarative JSON Layout Renderer
    // -----------------------------------------------------------------------
    private void renderLayout(Canvas c, JSONObject spec, DeskData liveData) {
        int bg = parseColorSafe(spec.optString("background", "#060910"), C_BG);
        c.drawColor(bg);
        JSONArray widgets = spec.optJSONArray("widgets");
        if (widgets == null) return;

        long nowMs = SystemClock.uptimeMillis();
        for (int i = 0; i < widgets.length(); i++) {
            JSONObject w = widgets.optJSONObject(i);
            if (w == null) continue;
            int refreshMs = w.optInt("refresh_ms", 0);
            DeskData d = liveData;
            if (refreshMs > 0) {
                Long last = widgetLastRefreshMs.get(i);
                DeskData cached = widgetDataCache.get(i);
                if (cached == null || last == null || (nowMs - last) >= refreshMs) {
                    widgetDataCache.put(i, liveData);
                    widgetLastRefreshMs.put(i, nowMs);
                    d = liveData;
                } else {
                    d = cached;
                }
            }
            String type = w.optString("type", "");
            if ("card".equals(type)) {
                int fill = resolveColor(w.optString("fill", "#101624"), d, C_CARD);
                int border = resolveColor(w.optString("border", "#233352"), d, fill);
                drawCard(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("w"), (float) w.optDouble("h"),
                        (float) w.optDouble("r", 14), fill, border);
            } else if ("rect".equals(type)) {
                pFill.setColor(resolveColor(w.optString("color", "#233352"), d, C_BORDER));
                float rx = (float) w.optDouble("x"), ry = (float) w.optDouble("y");
                c.drawRect(rx, ry, rx + (float) w.optDouble("w"), ry + (float) w.optDouble("h"), pFill);
            } else if ("text".equals(type)) {
                String txt = evalTemplate(I18n.resolveJson(w, "text", ""), d);
                float x = (float) w.optDouble("x"), y = (float) w.optDouble("y");
                float sz = (float) w.optDouble("size", 20);
                int col = resolveColor(w.optString("color", "#F4F7FF"), d, C_WHITE);
                Paint.Align align = parseAlign(w.optString("align", "left"));
                boolean bold = w.optBoolean("bold", false);
                boolean mono = w.optBoolean("mono", false);
                float maxW = (float) w.optDouble("max_w", 0);
                int maxLines = w.optInt("max_lines", 1);
                if (maxW > 0 && maxLines >= 1) {
                    float lh = (float) w.optDouble("line_h", sz * 1.25);
                    drawWrappedText(c, txt, x, y, maxW, sz, lh, maxLines, col, align, bold);
                } else {
                    drawText(c, txt, x, y, sz, col, align, bold, mono);
                }
            } else if ("bar".equals(type)) {
                double val = getNum(d, w.optString("value", ""));
                int fg = resolveColor(w.optString("fg", "#00E5FF"), d, C_CYAN);
                int bbg = resolveColor(w.optString("bg", "#1D273D"), d, C_TRACK);
                drawBar(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("w"), (float) w.optDouble("h"), val, fg, bbg);
            } else if ("ring".equals(type)) {
                double val = getNum(d, w.optString("value", ""));
                int fg = resolveColor(w.optString("fg", "#00E5FF"), d, C_CYAN);
                int rbg = resolveColor(w.optString("bg", "#1D273D"), d, C_TRACK);
                drawRingGauge(c, (float) w.optDouble("cx"), (float) w.optDouble("cy"),
                        (float) w.optDouble("r", 60), (float) w.optDouble("stroke", 16), val, fg, rbg);
            } else if ("sparkline".equals(type)) {
                int[] h1 = d.arrays.get(w.optString("history", "cpu_hist"));
                int fg1 = resolveColor(w.optString("fg", "#00E5FF"), d, C_CYAN);
                int sbg = resolveColor(w.optString("bg", "#0A0F1A"), d, 0xFF0A0F1A);
                int alpha = w.optInt("alpha", 55);
                String h2Key = w.optString("history2", "");
                if (!h2Key.isEmpty()) {
                    int[] h2 = d.arrays.get(h2Key);
                    int fg2 = resolveColor(w.optString("fg2", "#FF9F0A"), d, C_ORANGE);
                    drawDualSparkline(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                            (float) w.optDouble("w"), (float) w.optDouble("h"), h1, fg1, h2, fg2, sbg);
                } else {
                    drawSparkline(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                            (float) w.optDouble("w"), (float) w.optDouble("h"), h1, fg1, sbg, alpha);
                }
            } else if ("core_bars".equals(type)) {
                int[] cores = d.arrays.get(w.optString("source", "cpu_cores"));
                drawCoreBars(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("w"), (float) w.optDouble("h"), cores);
            } else if ("spectrum".equals(type)) {
                drawSpectrum(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("w"), (float) w.optDouble("h"), d.eq, d.eqPeaks);
            } else if ("album_art".equals(type)) {
                float ax = (float) w.optDouble("x"), ay = (float) w.optDouble("y");
                float sz = (float) w.optDouble("size", 180);
                int bd = resolveColor(w.optString("border", "#BF5AF2"), d, C_PURPLE);
                if (albumArt != null) {
                    tmpRect.set(ax, ay, ax + sz, ay + sz);
                    c.drawBitmap(albumArt, null, tmpRect, pFill);
                    pStroke.setColor(bd);
                    pStroke.setStrokeWidth(3f);
                    c.drawRect(tmpRect, pStroke);
                } else {
                    drawVinylFallback(c, ax + sz / 2f, ay + sz / 2f, sz * 0.45f, bd);
                }
            } else if ("weather_icon".equals(type)) {
                String icon = getVar(d, w.optString("source", "w_icon"));
                drawWeatherIcon(c, (float) w.optDouble("cx"), (float) w.optDouble("cy"),
                        (float) w.optDouble("r", 50), icon);
            } else if ("disk_list".equals(type)) {
                drawDiskList(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("w"), w.optInt("max", 3), d.disks);
            } else if ("proc_list".equals(type)) {
                drawProcList(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("w"), w.optInt("max", 10),
                        w.optBoolean("show_bar", true), (float) w.optDouble("row_h", 0), d);
            } else if ("forecast_row".equals(type)) {
                drawForecastRow(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("w"), (float) w.optDouble("h"), w.optInt("max", 3), d.forecast);
            } else if ("macro_grid".equals(type)) {
                drawMacroGrid(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("w"), (float) w.optDouble("h"),
                        w.optInt("cols", 3), w.optBoolean("compact", false),
                        w.optJSONArray("keys"), d.macros);
            } else if ("astur_map".equals(type)) {
                drawAsturMap(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("w"), (float) w.optDouble("h"), d.astur);
            } else if ("app_icon".equals(type)) {
                String ik = getVar(d, w.optString("source", "astur_icon")).toLowerCase(Locale.US);
                drawAppIconBox(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("size", 56), ik);
            } else if ("arcade_demo".equals(type)) {
                if (arcade != null) {
                    arcade.draw(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                            (float) w.optDouble("w"), (float) w.optDouble("h"));
                }
            } else if ("remote_canvas".equals(type)) {
                drawRemoteCanvas(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("w"), (float) w.optDouble("h"),
                        w.optString("app", ""));
            } else if ("timer_card".equals(type)) {
                drawTimerCard(c, (float) w.optDouble("x"), (float) w.optDouble("y"),
                        (float) w.optDouble("w"), (float) w.optDouble("h"));
            }
        }
    }

    private void drawRemoteCanvas(Canvas c, float x, float y, float w, float h, String app) {
        drawCard(c, x, y, w, h, 14, 0xFF070B14, C_BORDER);
        if (canvasFrameCmds == null || canvasFrameApp == null || !canvasFrameApp.equals(app)) {
            drawText(c, I18n.t("canvas_conn"), x + w / 2f, y + h / 2f - 10, 20, C_CYAN, Paint.Align.CENTER, true, false);
            drawText(c, "STREAM: " + app, x + w / 2f, y + h / 2f + 22, 15, C_MUTED, Paint.Align.CENTER, false, true);
            return;
        }
        c.save();
        c.translate(x, y);
        c.clipRect(0, 0, w, h);
        JSONArray cmds = canvasFrameCmds;
        for (int i = 0; i < cmds.length(); i++) {
            JSONArray cmd = cmds.optJSONArray(i);
            if (cmd == null || cmd.length() < 2) continue;
            String op = cmd.optString(0, "");
            if ("bg".equals(op)) {
                pFill.setColor(parseColorSafe(cmd.optString(1, "#060910"), C_BG));
                c.drawRect(0, 0, w, h, pFill);
            } else if ("g".equals(op) && cmd.length() >= 7) {
                float gx = (float) cmd.optDouble(1), gy = (float) cmd.optDouble(2);
                float gw = (float) cmd.optDouble(3), gh = (float) cmd.optDouble(4);
                float step = Math.max(8f, (float) cmd.optDouble(5, 24));
                pStroke.setColor(parseColorSafe(cmd.optString(6, "#101A2E"), 0xFF101A2E));
                pStroke.setStrokeWidth(1f);
                for (float xx = gx; xx <= gx + gw; xx += step) c.drawLine(xx, gy, xx, gy + gh, pStroke);
                for (float yy = gy; yy <= gy + gh; yy += step) c.drawLine(gx, yy, gx + gw, yy, pStroke);
            } else if ("r".equals(op) && cmd.length() >= 6) {
                float rx = (float) cmd.optDouble(1), ry = (float) cmd.optDouble(2);
                float rw = (float) cmd.optDouble(3), rh = (float) cmd.optDouble(4);
                pFill.setColor(parseColorSafe(cmd.optString(5, "#00E5FF"), C_CYAN));
                c.drawRect(rx, ry, rx + rw, ry + rh, pFill);
            } else if ("rr".equals(op) && cmd.length() >= 7) {
                float rx = (float) cmd.optDouble(1), ry = (float) cmd.optDouble(2);
                float rw = (float) cmd.optDouble(3), rh = (float) cmd.optDouble(4);
                float rad = (float) cmd.optDouble(5, 6);
                int fill = parseColorSafe(cmd.optString(6, "#101624"), C_CARD);
                String stStr = cmd.length() >= 8 ? cmd.optString(7, "") : "";
                int stroke = stStr.isEmpty() ? fill : parseColorSafe(stStr, fill);
                drawCard(c, rx, ry, rw, rh, rad, fill, stroke);
            } else if ("c".equals(op) && cmd.length() >= 5) {
                float cx = (float) cmd.optDouble(1), cy = (float) cmd.optDouble(2);
                float rad = (float) cmd.optDouble(3);
                pFill.setColor(parseColorSafe(cmd.optString(4, "#00E5FF"), C_CYAN));
                c.drawCircle(cx, cy, rad, pFill);
            } else if ("l".equals(op) && cmd.length() >= 7) {
                pStroke.setColor(parseColorSafe(cmd.optString(6, "#00E5FF"), C_CYAN));
                pStroke.setStrokeWidth((float) cmd.optDouble(5, 2));
                c.drawLine((float) cmd.optDouble(1), (float) cmd.optDouble(2),
                        (float) cmd.optDouble(3), (float) cmd.optDouble(4), pStroke);
            } else if ("t".equals(op) && cmd.length() >= 7) {
                float tx = (float) cmd.optDouble(1), ty = (float) cmd.optDouble(2);
                float sz = (float) cmd.optDouble(3, 18);
                int col = parseColorSafe(cmd.optString(4, "#F4F7FF"), C_WHITE);
                String al = cmd.optString(5, "L");
                Paint.Align align = "C".equals(al) ? Paint.Align.CENTER : ("R".equals(al) ? Paint.Align.RIGHT : Paint.Align.LEFT);
                drawText(c, cmd.optString(6, ""), tx, ty, sz, col, align, true, true);
            }
        }
        c.restore();
    }

    // -----------------------------------------------------------------------
    // Template & Color Resolution
    // -----------------------------------------------------------------------
    private String getVar(DeskData d, String key) {
        if ("conn_badge".equals(key)) {
            return (connected ? "● " : "○ ") + endpoint + " " + latencyMs + "ms";
        }
        if ("proc_title".equals(key)) {
            int maxN = 10;
            if (layouts != null && layouts.length() > 0) {
                JSONObject spec = layouts.optJSONObject(Math.min(Math.max(0, page - 1), layouts.length() - 1));
                if (spec != null) {
                    JSONArray ws = spec.optJSONArray("widgets");
                    if (ws != null) {
                        for (int i = 0; i < ws.length(); i++) {
                            JSONObject w = ws.optJSONObject(i);
                            if (w != null && "proc_list".equals(w.optString("type"))) {
                                maxN = w.optInt("max", 10);
                                break;
                            }
                        }
                    }
                }
            }
            return I18n.procTitle(maxN, procRamMode);
        }
        if ("proc_accent".equals(key)) {
            return procRamMode ? "#30D158" : "#00E5FF";
        }
        String v = d.vars.get(key);
        return v != null ? v : "";
    }

    private double getNum(DeskData d, String key) {
        Double v = d.nums.get(key);
        return v != null ? v : 0.0;
    }

    private String evalTemplate(String tpl, DeskData d) {
        if (tpl == null || tpl.indexOf('{') < 0) return tpl == null ? "" : tpl;
        StringBuilder sb = new StringBuilder();
        int i = 0, n = tpl.length();
        while (i < n) {
            int open = tpl.indexOf('{', i);
            if (open < 0) {
                sb.append(tpl, i, n);
                break;
            }
            sb.append(tpl, i, open);
            int close = tpl.indexOf('}', open + 1);
            if (close < 0) {
                sb.append(tpl, open, n);
                break;
            }
            String key = tpl.substring(open + 1, close);
            sb.append(getVar(d, key));
            i = close + 1;
        }
        return sb.toString();
    }

    private int resolveColor(String spec, DeskData d, int fallback) {
        if (spec == null || spec.isEmpty()) return fallback;
        if (spec.startsWith("ref:")) {
            return parseColorSafe(getVar(d, spec.substring(4)), fallback);
        }
        if (spec.startsWith("auto:")) {
            String key = spec.substring(5);
            double v = getNum(d, key);
            if (key.contains("temp")) return autoTempColor(v);
            return autoLoadColor(v, key.contains("cpu") || key.contains("gpu"));
        }
        return parseColorSafe(spec, fallback);
    }

    private static Paint.Align parseAlign(String s) {
        if ("center".equalsIgnoreCase(s)) return Paint.Align.CENTER;
        if ("right".equalsIgnoreCase(s)) return Paint.Align.RIGHT;
        return Paint.Align.LEFT;
    }

    // -----------------------------------------------------------------------
    // Composite Widgets
    // -----------------------------------------------------------------------
    private void drawCoreBars(Canvas c, float x, float y, float w, float h, int[] cores) {
        if (cores == null || cores.length == 0) return;
        int n = cores.length;
        float gap = 4f;
        float bw = (w - gap * (n - 1)) / n;
        for (int i = 0; i < n; i++) {
            int v = Math.max(0, Math.min(100, cores[i]));
            float bx = x + i * (bw + gap);
            pFill.setColor(C_TRACK);
            c.drawRoundRect(bx, y, bx + bw, y + h, 3, 3, pFill);
            float fh = Math.max(3f, h * v / 100f);
            pFill.setColor(autoLoadColor(v, true));
            c.drawRoundRect(bx, y + h - fh, bx + bw, y + h, 3, 3, pFill);
        }
    }

    private void drawDiskList(Canvas c, float x, float y, float w, int max, List<DeskData.DiskInfo> disks) {
        int shown = Math.min(max, disks.size());
        float dy = y;
        for (int i = 0; i < shown; i++) {
            DeskData.DiskInfo dk = disks.get(i);
            int dCol = autoLoadColor(dk.pct, false);
            drawText(c, dk.drive, x, dy + 12, 16, C_WHITE, Paint.Align.LEFT, true, true);
            drawText(c, String.format(Locale.US, "%.0f%% (%.0fG)", dk.pct, dk.free), x + w, dy + 12, 14, C_MUTED, Paint.Align.RIGHT, true, true);
            drawBar(c, x, dy + 19, w, 9, dk.pct, dCol, C_TRACK);
            dy += 34f;
        }
        if (shown == 0) {
            drawText(c, "Scanning disks...", x + w / 2f, y + 40, 16, C_MUTED, Paint.Align.CENTER, false, false);
        }
    }

    private void drawProcList(Canvas c, float x, float y, float w, int max, boolean widgetShowBar, float customRowH, DeskData d) {
        int accent = procRamMode ? C_GREEN : C_CYAN;
        List<DeskData.ProcInfo> list = procRamMode ? d.topMem : d.topCpu;
        int n = Math.min(max, list.size());
        boolean barOn = procShowBar && widgetShowBar;
        float rowStep = (customRowH > 18f) ? customRowH
                : ((max <= 6) ? (barOn ? 62f : 56f) : (barOn ? 69f : 62f));
        float textOffY = Math.min(26f, rowStep * 0.62f);
        float barOffY = Math.min(38f, rowStep - 16f);
        float divOffY = Math.min(40f, rowStep - 4f);
        float pctRightX = x + w - 96f;
        float memRightX = x + w;
        float py = y;
        for (int i = 0; i < n; i++) {
            DeskData.ProcInfo p = list.get(i);
            drawText(c, String.format(Locale.US, "%2d", i + 1), x, py + textOffY, 19, i < 3 ? accent : C_MUTED, Paint.Align.LEFT, true, true);
            drawText(c, trimText(p.name, 13), x + 36, py + textOffY, 20, C_WHITE, Paint.Align.LEFT, false, false);

            String pctStr = String.format(Locale.US, "%.1f%%", procRamMode ? p.memPct : p.cpu);
            String memStr = String.format(Locale.US, "%dM", p.memMb);
            int pctCol = procRamMode ? C_MUTED : accent;
            int memCol = procRamMode ? accent : C_MUTED;
            drawText(c, pctStr, pctRightX, py + textOffY, 18, pctCol, Paint.Align.RIGHT, !procRamMode, true);
            drawText(c, memStr, memRightX, py + textOffY, 18, memCol, Paint.Align.RIGHT, procRamMode, true);

            if (barOn) {
                double barPct = procRamMode ? Math.min(100.0, p.memPct * 3.0) : Math.min(100.0, p.cpu * 2.0);
                drawBar(c, x + 36, py + barOffY, w - 36, 11, barPct, i == 0 ? C_AMBER : accent, C_TRACK);
            } else {
                pFill.setColor(0xFF18243A);
                c.drawRect(x, py + divOffY, x + w, py + divOffY + 1.5f, pFill);
            }
            py += rowStep;
        }
        if (n == 0) {
            drawText(c, "正在采集进程数据...", x + w / 2f, y + 200, 22, C_MUTED, Paint.Align.CENTER, false, false);
        }
    }

    private void drawForecastRow(Canvas c, float x, float y, float w, float h, int max, List<DeskData.ForecastDay> list) {
        int nf = Math.min(max, list.size());
        if (nf == 0) {
            drawText(c, "等待天气数据更新...", x + w / 2f, y + h / 2f + 6, 18, C_MUTED, Paint.Align.CENTER, false, false);
            return;
        }
        float gap = 10f;
        float cw = (w - gap * (nf - 1)) / nf;
        for (int i = 0; i < nf; i++) {
            DeskData.ForecastDay fd = list.get(i);
            float fx = x + i * (cw + gap);
            drawCard(c, fx, y, cw, h, 12, C_CARD_ALT, C_BORDER);
            drawText(c, fd.label + " " + fd.date, fx + cw / 2f, y + 24, 15, C_CYAN, Paint.Align.CENTER, false, false);
            drawText(c, fd.hi + "° / " + fd.lo + "°", fx + cw / 2f, y + 54, 20, C_WHITE, Paint.Align.CENTER, true, true);
            drawText(c, trimText(fd.desc, 11), fx + cw / 2f, y + 78, 13, C_MUTED, Paint.Align.CENTER, false, false);
        }
    }

    private void drawMacroGrid(Canvas c, float x, float y, float w, float h, int cols, boolean compact,
                               JSONArray keysArr, Map<String, DeskData.MacroInfo> macros) {
        if (keysArr == null || keysArr.length() == 0 || cols <= 0) return;
        int n = keysArr.length();
        int rows = (n + cols - 1) / cols;
        float gapX = compact ? 8f : 12f;
        float gapY = compact ? 8f : 12f;
        float cellW = (w - gapX * (cols - 1)) / cols;
        float cellH = (h - gapY * (rows - 1)) / rows;
        long now = System.currentTimeMillis();

        for (int i = 0; i < n; i++) {
            int r = i / cols;
            int colIdx = i % cols;
            float cx = x + colIdx * (cellW + gapX);
            float cy = y + r * (cellH + gapY);
            String keyId = keysArr.optString(i, "");
            String badge = KEY_BADGES.containsKey(keyId) ? KEY_BADGES.get(keyId) : keyId;
            DeskData.MacroInfo mi = macros.get(keyId);
            int accent = parseColorSafe(mi != null ? mi.color : "#00E5FF", C_CYAN);
            boolean flashing = keyId.equals(flashKey) && now < flashUntil;

            if (compact) {
                drawCard(c, cx, cy, cellW, cellH, 10, flashing ? accent : C_CARD_ALT, accent);
                drawText(c, badge, cx + 8, cy + 17, 13, flashing ? C_BG : accent, Paint.Align.LEFT, true, true);
                String lbl = mi != null ? mi.label : keyId;
                drawFitText(c, lbl, cx + cellW / 2f, cy + cellH - 7, cellW - 12f, 15f, 11f, flashing ? C_BG : C_WHITE, Paint.Align.CENTER, false, false);
            } else {
                drawCard(c, cx, cy, cellW, cellH, 16, flashing ? accent : C_CARD, accent);
                drawCard(c, cx + 12, cy + 14, 72, 32, 8, flashing ? C_BG : C_CARD_ALT, accent);
                drawText(c, badge, cx + 48, cy + 36, 17, accent, Paint.Align.CENTER, true, true);
                String typeTag = mi != null ? mi.type.toUpperCase(Locale.US) : "--";
                drawText(c, typeTag, cx + cellW - 12, cy + 36, 12, flashing ? C_BG : C_MUTED, Paint.Align.RIGHT, true, true);
                String label = mi != null ? mi.label : keyId;
                drawFitText(c, label, cx + cellW / 2f, cy + cellH * 0.56f, cellW - 16f, 24f, 14f, flashing ? C_BG : C_WHITE, Paint.Align.CENTER, true, false);
                String desc = mi != null ? mi.desc : "";
                if (!desc.isEmpty()) {
                    drawFitText(c, desc, cx + cellW / 2f, cy + cellH * 0.80f, cellW - 16f, 14f, 11f, flashing ? C_BG : C_MUTED, Paint.Align.CENTER, false, false);
                }
            }
        }
    }

    private void drawFitText(Canvas c, String text, float x, float y, float maxW,
                             float maxSz, float minSz, int color, Paint.Align align, boolean bold, boolean mono) {
        if (text == null || text.isEmpty()) return;
        Paint p = mono ? pMono : pText;
        p.setFakeBoldText(bold);
        p.setTextSize(maxSz);
        float tw = p.measureText(text);
        float sz = maxSz;
        if (tw > maxW && tw > 0f) {
            sz = Math.max(minSz, maxSz * (maxW / tw));
            p.setTextSize(sz);
            tw = p.measureText(text);
        }
        String out = text;
        if (tw > maxW) {
            int end = out.length();
            while (end > 1 && p.measureText(out.substring(0, end) + "…") > maxW) {
                end--;
            }
            out = out.substring(0, end) + "…";
        }
        drawText(c, out, x, y, sz, color, align, bold, mono);
    }

    private void drawTimerCard(Canvas c, float x, float y, float w, float h) {
        int accent;
        String status;
        String sub;
        if (timerFinished) {
            accent = C_RED;
            status = "⏰ 时间到！";
            sub = "按 OK 清零";
        } else if (timerCountUp) {
            if (timerRunning) {
                accent = C_PURPLE;
                status = "▶ 正计时中";
                sub = "秒表模式";
            } else if (timerSec > 0) {
                accent = C_AMBER;
                status = "❚❚ 正计时暂停";
                sub = "长按 OK 清零";
            } else {
                accent = C_CYAN;
                status = "⏱ 已清零";
                sub = "按 OK 开始正计时";
            }
        } else if (timerRunning) {
            accent = C_GREEN;
            status = "▶ 倒计时中";
            sub = String.format(Locale.US, "设定 %d 分钟", timerTotalSec / 60);
        } else if (timerSec < timerTotalSec) {
            accent = C_AMBER;
            status = "❚❚ 倒计时暂停";
            sub = String.format(Locale.US, "设定 %d 分钟", timerTotalSec / 60);
        } else {
            accent = C_CYAN;
            status = "⏱ 倒计时";
            sub = String.format(Locale.US, "设定 %d 分钟", timerTotalSec / 60);
        }
        drawCard(c, x, y, w, h, 16, timerFinished ? 0xFF281018 : C_CARD, accent);

        drawText(c, status, x + 18, y + 36, 20, accent, Paint.Align.LEFT, true, false);
        drawText(c, sub, x + 18, y + 66, 16, C_MUTED, Paint.Align.LEFT, false, false);
        drawText(c, "[↑/↓] 倒计时 · [OK] 启停 · 长按清零", x + 18, y + 94, 13, 0xFF7D8EAE, Paint.Align.LEFT, false, false);

        int mm = timerSec / 60;
        int ss = timerSec % 60;
        String timeStr = String.format(Locale.US, "%02d:%02d", mm, ss);
        drawText(c, timeStr, x + w - 18, y + 78, 58, timerFinished ? C_RED : C_WHITE, Paint.Align.RIGHT, true, true);

        double pct;
        if (timerCountUp) {
            pct = (timerSec == 0) ? 0.0 : ((timerSec % 60 == 0 ? 60 : timerSec % 60) * 100.0 / 60.0);
        } else {
            pct = timerTotalSec > 0 ? (timerSec * 100.0 / timerTotalSec) : 0.0;
        }
        drawBar(c, x + 18, y + h - 22, w - 36, 10, pct, accent, C_TRACK);
    }

    private void drawAppIconBox(Canvas c, float x, float y, float sz, String iconKey) {
        drawCard(c, x, y, sz, sz, 12, C_CARD_ALT, C_BORDER);
        Bitmap bmp = (appIcons != null && iconKey != null) ? appIcons.get(iconKey) : null;
        if (bmp != null) {
            float pad = sz * 0.12f;
            tmpRect.set(x + pad, y + pad, x + sz - pad, y + sz - pad);
            c.drawBitmap(bmp, null, tmpRect, pFill);
        } else {
            String ch = (iconKey != null && !iconKey.isEmpty()) ? iconKey.substring(0, 1).toUpperCase(Locale.US) : "W";
            drawText(c, ch, x + sz / 2f, y + sz * 0.68f, sz * 0.48f, C_CYAN, Paint.Align.CENTER, true, true);
        }
    }

    private void drawAsturMap(Canvas c, float x, float y, float w, float h, DeskData.AsturInfo ast) {
        // 1. Workspace Pills Bar (top 52px)
        drawCard(c, x, y, w, 52, 12, C_CARD, C_BORDER);
        List<DeskData.AsturWs> wss = ast.workspaces;
        int nWs = wss.size();
        if (nWs > 0) {
            float gap = 6f;
            float pw = Math.min(52f, (w - 20f - gap * (nWs - 1)) / nWs);
            float px = x + 10f;
            for (int i = 0; i < nWs; i++) {
                DeskData.AsturWs ws = wss.get(i);
                int fc, bc, tc;
                if (ws.active) {
                    fc = C_CYAN; bc = C_CYAN; tc = C_BG;
                } else if (ws.occupied) {
                    fc = 0xFF1C2E4A; bc = 0xFF4A78B8; tc = C_WHITE;
                } else {
                    fc = 0xFF121724; bc = 0xFF283248; tc = C_MUTED;
                }
                drawCard(c, px, y + 8, pw, 36, 9, fc, bc);
                String lbl = ws.label + (ws.count > 0 && !ws.active ? "·" + ws.count : "");
                drawText(c, lbl, px + pw / 2f, y + 32, 16, tc, Paint.Align.CENTER, true, true);
                px += pw + gap;
            }
        } else {
            drawText(c, ast.connected ? "NO WORKSPACES" : "ASTUR 未连接 (仅显示当前活动窗口)",
                    x + w / 2f, y + 32, 16, C_MUTED, Paint.Align.CENTER, false, false);
        }

        // 2. Live Desktop Minimap Bezel (remaining height)
        float my = y + 60f;
        float mh = h - 60f;
        drawCard(c, x, my, w, mh, 16, 0xFF090D16, 0xFF2B3C5E);

        float ix = x + 10f, iy = my + 10f, iw = w - 20f, ih = mh - 20f;
        List<DeskData.AsturWin> wins = ast.windows;
        if (wins.isEmpty()) {
            drawText(c, "EMPTY WORKSPACE", ix + iw / 2f, iy + ih / 2f + 8, 22, C_MUTED, Paint.Align.CENTER, true, true);
        } else {
            for (int i = 0; i < wins.size(); i++) {
                DeskData.AsturWin wi = wins.get(i);
                float rx = ix + wi.x * iw + 3f;
                float ry = iy + wi.y * ih + 3f;
                float rw = Math.max(28f, wi.w * iw - 6f);
                float rh = Math.max(28f, wi.h * ih - 6f);
                if (rx + rw > ix + iw) rw = Math.max(20f, ix + iw - rx);
                if (ry + rh > iy + ih) rh = Math.max(20f, iy + ih - ry);

                int fc, bc, tc;
                if (wi.floating) {
                    fc = wi.focused ? 0xFF3D260C : 0xFF2B1C0B;
                    bc = C_ORANGE;
                    tc = wi.focused ? C_WHITE : C_ORANGE;
                } else if (wi.focused) {
                    fc = 0xFF14355C; bc = C_CYAN; tc = C_WHITE;
                } else {
                    fc = 0xFF151C2D; bc = 0xFF3E5072; tc = 0xFFA5B7D6;
                }
                drawCard(c, rx, ry, rw, rh, 10, fc, bc);

                Bitmap icon = (appIcons != null && wi.iconKey != null) ? appIcons.get(wi.iconKey) : null;
                boolean canShowIcon = (icon != null && rw >= 40f && rh >= 40f);
                boolean canShowLabel = (rw >= 46f && rh >= 26f);

                if (canShowIcon && canShowLabel && rh >= 74f) {
                    float isz = Math.min(48f, Math.min(rw * 0.45f, rh * 0.45f));
                    float icx = rx + (rw - isz) / 2f;
                    float icy = ry + (rh - isz - 22f) / 2f;
                    tmpRect.set(icx, icy, icx + isz, icy + isz);
                    c.drawBitmap(icon, null, tmpRect, pFill);
                    int maxCh = Math.max(3, (int) ((rw - 12f) / 10f));
                    drawText(c, trimText(wi.app, maxCh), rx + rw / 2f, icy + isz + 20f, 15, tc, Paint.Align.CENTER, wi.focused, true);
                } else if (canShowIcon) {
                    float isz = Math.min(44f, Math.min(rw - 10f, rh - 10f));
                    float icx = rx + (rw - isz) / 2f;
                    float icy = ry + (rh - isz) / 2f;
                    tmpRect.set(icx, icy, icx + isz, icy + isz);
                    c.drawBitmap(icon, null, tmpRect, pFill);
                } else if (canShowLabel) {
                    int maxCh = Math.max(3, (int) ((rw - 10f) / 10f));
                    drawText(c, trimText(wi.app, maxCh), rx + rw / 2f, ry + rh / 2f + 6f, 15, tc, Paint.Align.CENTER, wi.focused, true);
                }
            }
        }
        if (ast.hasLeft) {
            drawText(c, "◀", x + 10, my + mh / 2f + 8, 22, C_AMBER, Paint.Align.LEFT, true, false);
        }
        if (ast.hasRight) {
            drawText(c, "▶", x + w - 10, my + mh / 2f + 8, 22, C_AMBER, Paint.Align.RIGHT, true, false);
        }
    }

    private void drawSettingsMenu(Canvas c) {
        pFill.setColor(0xE6050810);
        c.drawRect(0, 0, VW, VH, pFill);

        drawCard(c, 22, 62, 436, 710, 20, C_CARD, C_CYAN);
        drawText(c, I18n.t("menu_title"), 240, 110, 25, C_CYAN, Paint.Align.CENTER, true, false);
        drawText(c, I18n.t("menu_hint"), 240, 140, 14, C_MUTED, Paint.Align.CENTER, false, false);

        String gameLabel = (arcade != null) ? arcade.getModeName() : "AUTO";
        String[][] items = {
                {I18n.t("menu_lang"), "◀ " + I18n.t("lang_name") + " ▶"},
                {I18n.t("menu_cycle"), autoCycle ? I18n.t("on") : I18n.t("off")},
                {I18n.t("menu_cycle_sec"), cycleSec + I18n.t("sec_suffix")},
                {I18n.t("menu_bright"), brightnessPct + "%"},
                {I18n.t("menu_proc_sort"), procRamMode ? I18n.t("ram_first") : I18n.t("cpu_first")},
                {I18n.t("menu_proc_bar"), procShowBar ? I18n.t("shown") : I18n.t("hidden")},
                {I18n.t("menu_arcade"), gameLabel},
                {I18n.t("menu_reload"), I18n.t("tap_ok")},
                {I18n.t("menu_help"), I18n.t("tap_ok")},
                {I18n.t("menu_exit"), I18n.t("tap_ok")}
        };

        float ry = 166f;
        for (int i = 0; i < items.length; i++) {
            boolean sel = (i == menuCursor);
            drawCard(c, 40, ry, 400, 50, 10, sel ? 0xFF163252 : C_CARD_ALT, sel ? C_CYAN : C_BORDER);
            drawText(c, (sel ? "▸ " : "  ") + items[i][0], 54, ry + 32, 18, sel ? C_WHITE : 0xFFC5D1EB, Paint.Align.LEFT, sel, false);
            int valCol = (i == 0) ? C_CYAN : (((i == 1 && autoCycle) || (i == 5 && procShowBar)) ? C_GREEN : (sel ? C_AMBER : C_MUTED));
            drawText(c, items[i][1], 426, ry + 32, 17, valCol, Paint.Align.RIGHT, true, false);
            ry += 58f;
        }
    }

    // -----------------------------------------------------------------------
    // Waiting Screen, Bottom Nav Bar, Help Overlay, Toast
    // -----------------------------------------------------------------------
    private void drawWaitingScreen(Canvas c) {
        drawCard(c, 24, 160, 432, 460, 20, C_CARD, C_BORDER);
        drawText(c, "POCKETDESK", 240, 240, 38, C_CYAN, Paint.Align.CENTER, true, true);
        drawText(c, I18n.t("wait_sub"), 240, 282, 18, C_MUTED, Paint.Align.CENTER, false, false);
        drawCard(c, 54, 325, 372, 74, 14, C_CARD_ALT, C_CYAN);
        drawText(c, statusText, 240, 370, 20, C_WHITE, Paint.Align.CENTER, false, false);
        drawText(c, I18n.t("wait_run_pc"), 240, 445, 19, C_MUTED, Paint.Align.CENTER, false, false);
        drawText(c, "python pc/desk_server.py", 240, 480, 20, C_GREEN, Paint.Align.CENTER, true, true);
        drawText(c, I18n.t("wait_proto"), 240, 526, 16, C_MUTED, Paint.Align.CENTER, false, false);
        drawText(c, I18n.t("wait_tip"), 240, 575, 16, C_AMBER, Paint.Align.CENTER, false, false);
    }

    private void drawBottomNavBar(Canvas c) {
        pFill.setColor(0xFF0A0F1A);
        c.drawRect(0, 810, VW, VH, pFill);
        pFill.setColor(C_BORDER);
        c.drawRect(0, 810, VW, 812, pFill);

        int count = (layouts != null && layouts.length() > 0) ? Math.min(10, layouts.length()) : 10;
        float gap = 4f;
        float totalW = 456f;
        float pillW = (totalW - gap * (count - 1)) / count;
        float startX = 12f;
        for (int i = 1; i <= count; i++) {
            float px = startX + (i - 1) * (pillW + gap);
            boolean active = (i == page);
            drawCard(c, px, 817, pillW, 30, 7, active ? C_CYAN : C_CARD, active ? C_CYAN : C_BORDER);
            String label = (i == 10) ? "0" : String.valueOf(i);
            drawText(c, label, px + pillW / 2f, 839, 17, active ? C_BG : C_MUTED, Paint.Align.CENTER, true, true);
        }
    }

    private void drawHelpOverlay(Canvas c) {
        pFill.setColor(0xE6050810);
        c.drawRect(0, 0, VW, VH, pFill);
        drawCard(c, 22, 60, 436, 720, 20, C_CARD, C_CYAN);
        drawText(c, I18n.t("help_title"), 240, 112, 25, C_CYAN, Paint.Align.CENTER, true, false);
        drawCard(c, 42, 134, 396, 94, 14, C_CARD_ALT, connected ? C_GREEN : C_RED);
        drawText(c, connected ? (I18n.t("help_conn") + " (" + latencyMs + "ms)") : I18n.t("help_disc"), 60, 168, 19, connected ? C_GREEN : C_RED, Paint.Align.LEFT, true, false);
        drawText(c, I18n.t("help_addr") + endpoint, 60, 204, 17, C_WHITE, Paint.Align.LEFT, false, true);

        String[][] rows = {
                {"1~9 / 0", I18n.t("help_r1")},
                {"MENU", I18n.t("help_r2")},
                {"◀ / ▶", I18n.t("help_r3")},
                {"▲ / ▼", I18n.t("help_r4")},
                {"OK", I18n.t("help_r5")},
                {"F1~F4", I18n.t("help_r6")},
                {"JSON", I18n.t("help_r7")},
                {"STREAM", I18n.t("help_r8")}
        };
        float ry = 276f;
        for (String[] r : rows) {
            drawText(c, r[0], 50, ry, 18, C_AMBER, Paint.Align.LEFT, true, true);
            drawText(c, r[1], 150, ry, 17, C_WHITE, Paint.Align.LEFT, false, false);
            ry += 50f;
        }
        drawText(c, I18n.t("help_foot"), 240, 748, 16, C_MUTED, Paint.Align.CENTER, false, false);
    }

    private void drawToast(Canvas c, String msg, boolean ok) {
        int col = ok ? C_GREEN : C_RED;
        drawCard(c, 40, 28, 400, 56, 16, 0xEE101A2C, col);
        drawText(c, msg, 240, 64, 21, C_WHITE, Paint.Align.CENTER, true, false);
    }

    // -----------------------------------------------------------------------
    // Drawing Primitives
    // -----------------------------------------------------------------------
    private void drawCard(Canvas c, float x, float y, float w, float h, float r, int fill, int border) {
        tmpRect.set(x, y, x + w, y + h);
        pFill.setColor(fill);
        c.drawRoundRect(tmpRect, r, r, pFill);
        if (border != fill) {
            pStroke.setColor(border);
            pStroke.setStrokeWidth(2f);
            c.drawRoundRect(tmpRect, r, r, pStroke);
        }
    }

    private void drawBar(Canvas c, float x, float y, float w, float h, double pct, int fg, int bg) {
        float r = h / 2f;
        pFill.setColor(bg);
        c.drawRoundRect(x, y, x + w, y + h, r, r, pFill);
        float fw = (float) (w * Math.max(0.0, Math.min(100.0, pct)) / 100.0);
        if (fw > 2f) {
            pFill.setColor(fg);
            c.drawRoundRect(x, y, x + Math.max(h, fw), y + h, r, r, pFill);
        }
    }

    private void drawRingGauge(Canvas c, float cx, float cy, float radius, float strokeW, double pct, int fg, int bg) {
        tmpRect.set(cx - radius, cy - radius, cx + radius, cy + radius);
        pStroke.setStrokeWidth(strokeW);
        pStroke.setStrokeCap(Paint.Cap.ROUND);
        pStroke.setColor(bg);
        c.drawArc(tmpRect, 0, 360, false, pStroke);
        float sweep = (float) (360.0 * Math.max(0.0, Math.min(100.0, pct)) / 100.0);
        if (sweep > 1f) {
            pStroke.setColor(fg);
            c.drawArc(tmpRect, -90, sweep, false, pStroke);
        }
        pStroke.setStrokeCap(Paint.Cap.BUTT);
    }

    private void drawSparkline(Canvas c, float x, float y, float w, float h, int[] hist, int fg, int bg, int fillAlpha) {
        drawCard(c, x, y, w, h, 8, bg, 0xFF1A253B);
        pStroke.setColor(0xFF152033);
        pStroke.setStrokeWidth(1f);
        c.drawLine(x + 2, y + h * 0.33f, x + w - 2, y + h * 0.33f, pStroke);
        c.drawLine(x + 2, y + h * 0.66f, x + w - 2, y + h * 0.66f, pStroke);
        if (hist == null || hist.length < 2) return;

        int n = hist.length;
        float stepX = (w - 6f) / (n - 1);
        tmpPath.reset();
        Path linePath = new Path();
        for (int i = 0; i < n; i++) {
            float px = x + 3f + i * stepX;
            float v = Math.max(0, Math.min(100, hist[i]));
            float py = y + h - 3f - (h - 6f) * (v / 100f);
            if (i == 0) {
                tmpPath.moveTo(px, y + h - 3f);
                tmpPath.lineTo(px, py);
                linePath.moveTo(px, py);
            } else {
                tmpPath.lineTo(px, py);
                linePath.lineTo(px, py);
            }
        }
        tmpPath.lineTo(x + 3f + (n - 1) * stepX, y + h - 3f);
        tmpPath.close();

        pFill.setColor((fg & 0x00FFFFFF) | (fillAlpha << 24));
        c.drawPath(tmpPath, pFill);
        pStroke.setColor(fg);
        pStroke.setStrokeWidth(2.6f);
        c.drawPath(linePath, pStroke);
    }

    private void drawDualSparkline(Canvas c, float x, float y, float w, float h,
                                   int[] h1, int c1, int[] h2, int c2, int bg) {
        drawSparkline(c, x, y, w, h, h1, c1, bg, 45);
        if (h2 == null || h2.length < 2) return;
        int n = h2.length;
        float stepX = (w - 6f) / (n - 1);
        Path p2 = new Path();
        for (int i = 0; i < n; i++) {
            float px = x + 3f + i * stepX;
            float v = Math.max(0, Math.min(100, h2[i]));
            float py = y + h - 3f - (h - 6f) * (v / 100f);
            if (i == 0) p2.moveTo(px, py);
            else p2.lineTo(px, py);
        }
        pStroke.setColor(c2);
        pStroke.setStrokeWidth(2.4f);
        c.drawPath(p2, pStroke);
    }

    private void drawSpectrum(Canvas c, float x, float y, float w, float h, int[] eq, int[] peaks) {
        int n = Math.min(20, eq.length);
        if (n <= 0) return;
        float gap = (w < 280f) ? 3f : 5f;
        float bw = (w - gap * (n - 1)) / n;
        int segs = 14;
        float segGap = 3f;
        float segH = (h - segGap * (segs - 1)) / segs;

        for (int i = 0; i < n; i++) {
            float bx = x + i * (bw + gap);
            int val = Math.max(0, Math.min(100, eq[i]));
            int lit = (int) Math.round(val * segs / 100.0);
            for (int s = 0; s < segs; s++) {
                float sy = y + h - (s + 1) * segH - s * segGap;
                if (s < lit) {
                    if (s >= segs - 3) pFill.setColor(C_PINK);
                    else if (s >= segs - 7) pFill.setColor(C_AMBER);
                    else pFill.setColor(C_CYAN);
                } else {
                    pFill.setColor(0xFF141B2B);
                }
                c.drawRoundRect(bx, sy, bx + bw, sy + segH, 2, 2, pFill);
            }
            if (peaks != null && i < peaks.length && peaks[i] > 3) {
                float pNorm = Math.max(0f, Math.min(100f, peaks[i])) / 100f;
                float py = y + h - pNorm * (h - 5f) - 5f;
                pFill.setColor(C_WHITE);
                c.drawRoundRect(bx, py, bx + bw, py + 5f, 2, 2, pFill);
            }
        }
    }

    private void drawWeatherIcon(Canvas c, float cx, float cy, float r, String icon) {
        if ("rain".equals(icon)) {
            drawCloudShape(c, cx, cy - 8, r * 0.85f, 0xFF8AB4F8);
            pStroke.setColor(C_CYAN);
            pStroke.setStrokeWidth(4.5f);
            pStroke.setStrokeCap(Paint.Cap.ROUND);
            c.drawLine(cx - 22, cy + 20, cx - 28, cy + 40, pStroke);
            c.drawLine(cx, cy + 22, cx - 6, cy + 42, pStroke);
            c.drawLine(cx + 22, cy + 20, cx + 16, cy + 40, pStroke);
            pStroke.setStrokeCap(Paint.Cap.BUTT);
        } else if ("cloud".equals(icon)) {
            pFill.setColor(C_AMBER);
            c.drawCircle(cx - 18, cy - 16, r * 0.42f, pFill);
            drawCloudShape(c, cx + 6, cy + 4, r * 0.88f, 0xFFD6E4FF);
        } else if ("moon".equals(icon)) {
            pFill.setColor(C_AMBER);
            c.drawCircle(cx, cy, r * 0.78f, pFill);
            pFill.setColor(C_CARD);
            c.drawCircle(cx + r * 0.34f, cy - r * 0.22f, r * 0.68f, pFill);
        } else {
            pFill.setColor(C_AMBER);
            c.drawCircle(cx, cy, r * 0.56f, pFill);
            pStroke.setColor(C_ORANGE);
            pStroke.setStrokeWidth(5f);
            pStroke.setStrokeCap(Paint.Cap.ROUND);
            for (int i = 0; i < 8; i++) {
                double ang = i * Math.PI / 4.0;
                c.drawLine(cx + (float) Math.cos(ang) * (r * 0.72f), cy + (float) Math.sin(ang) * (r * 0.72f),
                        cx + (float) Math.cos(ang) * (r * 0.96f), cy + (float) Math.sin(ang) * (r * 0.96f), pStroke);
            }
            pStroke.setStrokeCap(Paint.Cap.BUTT);
        }
    }

    private void drawCloudShape(Canvas c, float cx, float cy, float r, int color) {
        pFill.setColor(color);
        c.drawCircle(cx - r * 0.38f, cy + r * 0.12f, r * 0.38f, pFill);
        c.drawCircle(cx, cy - r * 0.12f, r * 0.48f, pFill);
        c.drawCircle(cx + r * 0.42f, cy + r * 0.14f, r * 0.34f, pFill);
        c.drawRoundRect(cx - r * 0.72f, cy + r * 0.08f, cx + r * 0.74f, cy + r * 0.50f, 16, 16, pFill);
    }

    private void drawVinylFallback(Canvas c, float cx, float cy, float r, int accent) {
        pFill.setColor(0xFF141824);
        c.drawCircle(cx, cy, r, pFill);
        pStroke.setColor(0xFF28324A);
        pStroke.setStrokeWidth(2f);
        c.drawCircle(cx, cy, r * 0.82f, pStroke);
        c.drawCircle(cx, cy, r * 0.64f, pStroke);
        pFill.setColor(accent);
        c.drawCircle(cx, cy, r * 0.34f, pFill);
        pFill.setColor(C_BG);
        c.drawCircle(cx, cy, r * 0.10f, pFill);
    }

    private void drawText(Canvas c, String text, float x, float y, float size, int color,
                          Paint.Align align, boolean bold, boolean mono) {
        if (text == null) return;
        Paint p = mono ? pMono : pText;
        p.setColor(color);
        p.setTextSize(size);
        p.setTextAlign(align);
        p.setFakeBoldText(bold);
        c.drawText(text, x, y, p);
    }

    private void drawWrappedText(Canvas c, String text, float x, float y, float maxW,
                                 float size, float lineHeight, int maxLines, int color,
                                 Paint.Align align, boolean bold) {
        if (text == null || text.isEmpty()) return;
        pText.setColor(color);
        pText.setTextSize(size);
        pText.setTextAlign(align);
        pText.setFakeBoldText(bold);

        int len = text.length();
        int start = 0;
        for (int line = 0; line < maxLines && start < len; line++) {
            int count = pText.breakText(text, start, len, true, maxW, null);
            if (count <= 0) break;
            String seg = text.substring(start, start + count).trim();
            if (line == maxLines - 1 && start + count < len && seg.length() > 1) {
                seg = seg.substring(0, seg.length() - 1) + "…";
            }
            c.drawText(seg, x, y + line * lineHeight, pText);
            start += count;
        }
    }

    private static int autoLoadColor(double pct, boolean cpuOrGpu) {
        if (pct >= 80.0) return C_RED;
        if (pct >= 55.0) return C_AMBER;
        return cpuOrGpu ? C_CYAN : C_GREEN;
    }

    private static int autoTempColor(double temp) {
        if (temp >= 82.0) return C_RED;
        if (temp >= 68.0) return C_AMBER;
        return C_GREEN;
    }

    private static int parseColorSafe(String hex, int fallback) {
        try {
            return Color.parseColor(hex);
        } catch (Exception e) {
            return fallback;
        }
    }

    private static String trimText(String s, int maxChars) {
        if (s == null) return "";
        if (s.length() <= maxChars) return s;
        return s.substring(0, Math.max(1, maxChars - 1)) + "…";
    }
}
