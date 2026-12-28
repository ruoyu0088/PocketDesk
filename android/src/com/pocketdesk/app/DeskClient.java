package com.pocketdesk.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class DeskClient {
    public interface Listener {
        void onLayouts(JSONArray pages);
        void onData(DeskData data, Bitmap albumArt, String endpoint, int latencyMs);
        void onEq(int[] eq, int[] peaks);
        void onCanvasFrame(String app, JSONArray cmds);
        void onRemotePage(int page);
        void onStatus(boolean connected, String statusText, String endpoint);
    }

    public interface MacroCallback {
        void onResult(boolean ok, String key, String msg);
    }

    private static final String PREF_NAME = "ky42c_desk";
    private static final String KEY_LAST_HOST = "last_host";
    private static final int DEFAULT_PORT = 5789;
    private static final byte[] DISCOVER_MSG = "KY42C_DESK_DISCOVER".getBytes(StandardCharsets.UTF_8);

    private final SharedPreferences prefs;
    private final Listener listener;
    private final ExecutorService macroExec = Executors.newSingleThreadExecutor();

    private volatile boolean running = false;
    private volatile int activePage = 1;
    private volatile boolean immediatePoll = false;
    private volatile boolean eqStreamNeeded = false;
    private volatile long pollIntervalMs = 500L;
    private volatile String canvasStreamApp = null;
    private volatile int canvasStreamFps = 30;
    private volatile String activeHost = null;
    private volatile int activePort = DEFAULT_PORT;
    private volatile boolean forceRediscover = false;

    private String cachedLayoutVer = "";
    private int lastRemotePageSeq = -1;
    private int cachedArtVer = -1;
    private Bitmap cachedArt = null;
    private final ConcurrentHashMap<String, Bitmap> appIcons = new ConcurrentHashMap<String, Bitmap>();
    private final ConcurrentHashMap<String, Boolean> iconAttempted = new ConcurrentHashMap<String, Boolean>();
    private Thread pollThread;
    private Thread eqThread;
    private Thread canvasThread;

    public Map<String, Bitmap> getAppIcons() {
        return appIcons;
    }

    public DeskClient(Context ctx, Listener listener) {
        this.prefs = ctx.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE);
        this.listener = listener;
    }

    public void setActivePage(int page, boolean needsEq, long pollMs, String canvasApp, int canvasFps) {
        boolean pageChanged = (this.activePage != page);
        boolean canvasChanged = (canvasApp == null ? this.canvasStreamApp != null : !canvasApp.equals(this.canvasStreamApp))
                || (this.canvasStreamFps != canvasFps);
        this.activePage = page;
        this.eqStreamNeeded = needsEq;
        this.pollIntervalMs = Math.max(150L, Math.min(5000L, pollMs));
        this.canvasStreamApp = (canvasApp != null && !canvasApp.isEmpty()) ? canvasApp : null;
        this.canvasStreamFps = Math.max(5, Math.min(60, canvasFps > 0 ? canvasFps : 30));
        if (pageChanged) {
            this.immediatePoll = true;
            if (pollThread != null) pollThread.interrupt();
        }
        if (canvasChanged && canvasThread != null) {
            canvasThread.interrupt();
        }
    }

    public void triggerRediscover() {
        this.cachedLayoutVer = "";
        this.forceRediscover = true;
    }

    public String getActiveEndpoint() {
        if (activeHost == null) return I18n.t("disconnected");
        String mode = "127.0.0.1".equals(activeHost) ? "USB" : "Wi-Fi";
        return mode + " " + activeHost + ":" + activePort;
    }

    public void start() {
        if (running) return;
        running = true;
        pollThread = new Thread(new Runnable() {
            @Override
            public void run() {
                pollLoop();
            }
        }, "DeskPoll");
        pollThread.start();
        eqThread = new Thread(new Runnable() {
            @Override
            public void run() {
                eqLoop();
            }
        }, "DeskEq");
        eqThread.start();
        canvasThread = new Thread(new Runnable() {
            @Override
            public void run() {
                canvasLoop();
            }
        }, "DeskCanvas");
        canvasThread.start();
    }

    public void stop() {
        running = false;
        if (pollThread != null) pollThread.interrupt();
        if (eqThread != null) eqThread.interrupt();
        if (canvasThread != null) canvasThread.interrupt();
    }

    public void sendCanvasInput(final String app, final String action) {
        if (app == null || app.isEmpty() || action == null) return;
        macroExec.execute(new Runnable() {
            @Override
            public void run() {
                String host = activeHost;
                int port = activePort;
                if (host == null) return;
                HttpURLConnection conn = null;
                try {
                    URL url = new URL("http://" + host + ":" + port + "/api/canvas_input");
                    conn = (HttpURLConnection) url.openConnection();
                    conn.setRequestMethod("POST");
                    conn.setConnectTimeout(1000);
                    conn.setReadTimeout(1000);
                    conn.setDoOutput(true);
                    conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                    byte[] payload = ("{\"app\":\"" + app + "\",\"action\":\"" + action + "\"}").getBytes(StandardCharsets.UTF_8);
                    OutputStream os = conn.getOutputStream();
                    os.write(payload);
                    os.flush();
                    os.close();
                    conn.getResponseCode();
                } catch (Exception ignored) {
                } finally {
                    if (conn != null) conn.disconnect();
                }
            }
        });
    }

    public void triggerMacro(final String keyName, final MacroCallback cb) {
        macroExec.execute(new Runnable() {
            @Override
            public void run() {
                String host = activeHost;
                int port = activePort;
                if (host == null) {
                    if (cb != null) cb.onResult(false, keyName, "未连接到电脑");
                    return;
                }
                HttpURLConnection conn = null;
                try {
                    URL url = new URL("http://" + host + ":" + port + "/api/macro");
                    conn = (HttpURLConnection) url.openConnection();
                    conn.setRequestMethod("POST");
                    conn.setConnectTimeout(1500);
                    conn.setReadTimeout(2500);
                    conn.setDoOutput(true);
                    conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                    byte[] payload = ("{\"key\":\"" + keyName + "\"}").getBytes(StandardCharsets.UTF_8);
                    OutputStream os = conn.getOutputStream();
                    os.write(payload);
                    os.flush();
                    os.close();

                    int code = conn.getResponseCode();
                    String resp = readStream(code >= 200 && code < 300 ? conn.getInputStream() : conn.getErrorStream());
                    JSONObject j = new JSONObject(resp);
                    boolean ok = j.optBoolean("ok", code == 200);
                    String msg = j.optString("msg", keyName);
                    if (cb != null) cb.onResult(ok, keyName, msg);
                } catch (Exception e) {
                    if (cb != null) cb.onResult(false, keyName, "发送失败");
                } finally {
                    if (conn != null) conn.disconnect();
                }
            }
        });
    }

    private void pollLoop() {
        int failCount = 0;
        while (running) {
            if (activeHost == null || forceRediscover) {
                forceRediscover = false;
                activeHost = null;
                listener.onStatus(false, I18n.t("wait_search"), I18n.t("disconnected"));
                if (!discoverServer()) {
                    sleepQuiet(1200);
                    continue;
                }
                cachedLayoutVer = "";
                failCount = 0;
            }

            long t0 = System.currentTimeMillis();
            try {
                String urlStr = "http://" + activeHost + ":" + activePort + "/api/state?page=" + activePage;
                String json = httpGetString(urlStr, 1500, 2000);
                int latency = (int) Math.max(1, System.currentTimeMillis() - t0);
                DeskData data = DeskData.fromJson(json);

                // Hot-reload declarative JSON layouts whenever pc/dashboards/*.json changes!
                if (data.layoutVer != null && !data.layoutVer.equals(cachedLayoutVer)) {
                    String layRaw = httpGetString("http://" + activeHost + ":" + activePort + "/api/layouts", 2000, 2500);
                    JSONObject layObj = new JSONObject(layRaw);
                    JSONArray pages = layObj.optJSONArray("pages");
                    if (pages != null && pages.length() > 0) {
                        cachedLayoutVer = layObj.optString("version", data.layoutVer);
                        listener.onLayouts(pages);
                    }
                }

                if (data.mediaArtVer != cachedArtVer) {
                    cachedArtVer = data.mediaArtVer;
                    if (data.mediaHasArt) {
                        cachedArt = fetchBitmap("http://" + activeHost + ":" + activePort + "/api/art");
                    } else {
                        cachedArt = null;
                    }
                }

                // Fetch real Windows app icons for Astur windows (cached once per app!)
                String focIcon = data.vars.get("astur_icon");
                if (focIcon != null && !focIcon.isEmpty()) {
                    ensureAppIcon(focIcon);
                }
                for (DeskData.AsturWin w : data.astur.windows) {
                    if (w.iconKey != null && !w.iconKey.isEmpty()) {
                        ensureAppIcon(w.iconKey);
                    }
                }

                failCount = 0;
                listener.onData(data, cachedArt, getActiveEndpoint(), latency);
                if (lastRemotePageSeq < 0) {
                    lastRemotePageSeq = data.remotePageSeq;
                } else if (data.remotePageSeq != lastRemotePageSeq) {
                    lastRemotePageSeq = data.remotePageSeq;
                    if (data.remotePage >= 1 && data.remotePage <= 10) {
                        listener.onRemotePage(data.remotePage);
                    }
                }
                if (immediatePoll) {
                    immediatePoll = false;
                } else {
                    sleepQuiet(pollIntervalMs);
                }
            } catch (Exception e) {
                failCount++;
                if (failCount >= 3) {
                    activeHost = null;
                    listener.onStatus(false, I18n.t("reconnecting"), I18n.t("disconnected"));
                    sleepQuiet(800);
                } else {
                    sleepQuiet(400);
                }
            }
        }
    }

    private void eqLoop() {
        while (running) {
            if (!eqStreamNeeded || activeHost == null) {
                sleepQuiet(120);
                continue;
            }
            HttpURLConnection conn = null;
            try {
                URL url = new URL("http://" + activeHost + ":" + activePort + "/api/eq_stream");
                conn = (HttpURLConnection) url.openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(1200);
                conn.setReadTimeout(2000);
                if (conn.getResponseCode() != 200) {
                    sleepQuiet(300);
                    continue;
                }
                BufferedReader br = new BufferedReader(
                        new InputStreamReader(conn.getInputStream(), StandardCharsets.US_ASCII), 512);
                String line;
                while (running && eqStreamNeeded && (line = br.readLine()) != null) {
                    int bar = line.indexOf('|');
                    if (bar <= 0) continue;
                    int[] eq = parseCsvInts(line, 0, bar, 20);
                    int[] pk = parseCsvInts(line, bar + 1, line.length(), 20);
                    listener.onEq(eq, pk);
                }
                br.close();
            } catch (Exception ignored) {
                sleepQuiet(250);
            } finally {
                if (conn != null) conn.disconnect();
            }
        }
    }

    private void canvasLoop() {
        while (running) {
            String app = canvasStreamApp;
            int fps = canvasStreamFps;
            if (app == null || activeHost == null) {
                sleepQuiet(120);
                continue;
            }
            HttpURLConnection conn = null;
            try {
                URL url = new URL("http://" + activeHost + ":" + activePort
                        + "/api/canvas_stream?app=" + URLEncoder.encode(app, "UTF-8") + "&fps=" + fps);
                conn = (HttpURLConnection) url.openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(1500);
                conn.setReadTimeout(2500);
                if (conn.getResponseCode() != 200) {
                    sleepQuiet(350);
                    continue;
                }
                BufferedReader br = new BufferedReader(
                        new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8), 8192);
                String line;
                while (running && app.equals(canvasStreamApp) && (line = br.readLine()) != null) {
                    if (line.isEmpty() || line.charAt(0) != '[') continue;
                    try {
                        JSONArray cmds = new JSONArray(line);
                        listener.onCanvasFrame(app, cmds);
                    } catch (Exception ignored) {
                    }
                }
                br.close();
            } catch (Exception ignored) {
                sleepQuiet(250);
            } finally {
                if (conn != null) conn.disconnect();
            }
        }
    }

    private static int[] parseCsvInts(String s, int start, int end, int maxN) {
        int[] out = new int[maxN];
        int idx = 0;
        int val = 0;
        boolean hasDigit = false;
        for (int i = start; i <= end && idx < maxN; i++) {
            char ch = (i < end) ? s.charAt(i) : ',';
            if (ch >= '0' && ch <= '9') {
                val = val * 10 + (ch - '0');
                hasDigit = true;
            } else if (ch == ',') {
                if (hasDigit) {
                    out[idx++] = val;
                    val = 0;
                    hasDigit = false;
                }
            }
        }
        return out;
    }

    private boolean discoverServer() {
        if (pingHost("127.0.0.1", DEFAULT_PORT)) {
            activeHost = "127.0.0.1";
            activePort = DEFAULT_PORT;
            listener.onStatus(true, "已通过 USB 隧道连接", getActiveEndpoint());
            return true;
        }
        String last = prefs.getString(KEY_LAST_HOST, null);
        if (last != null && !last.isEmpty() && !"127.0.0.1".equals(last)) {
            if (pingHost(last, DEFAULT_PORT)) {
                activeHost = last;
                activePort = DEFAULT_PORT;
                listener.onStatus(true, "已连接上次电脑", getActiveEndpoint());
                return true;
            }
        }
        DatagramSocket sock = null;
        try {
            sock = new DatagramSocket();
            sock.setBroadcast(true);
            sock.setSoTimeout(900);
            DatagramPacket pkt = new DatagramPacket(
                    DISCOVER_MSG, DISCOVER_MSG.length,
                    InetAddress.getByName("255.255.255.255"), DEFAULT_PORT);
            sock.send(pkt);

            byte[] buf = new byte[256];
            DatagramPacket resp = new DatagramPacket(buf, buf.length);
            sock.receive(resp);
            String msg = new String(resp.getData(), 0, resp.getLength(), StandardCharsets.UTF_8).trim();
            if (msg.startsWith("KY42C_DESK_HOST:")) {
                String[] parts = msg.split(":");
                int port = parts.length >= 2 ? Integer.parseInt(parts[1]) : DEFAULT_PORT;
                String ip = resp.getAddress().getHostAddress();
                activeHost = ip;
                activePort = port;
                prefs.edit().putString(KEY_LAST_HOST, ip).apply();
                listener.onStatus(true, "局域网已发现电脑", getActiveEndpoint());
                return true;
            }
        } catch (Exception ignored) {
        } finally {
            if (sock != null) sock.close();
        }
        return false;
    }

    private boolean pingHost(String host, int port) {
        try {
            String resp = httpGetString("http://" + host + ":" + port + "/api/ping", 600, 800);
            return resp != null && resp.contains("\"ok\":true");
        } catch (Exception e) {
            return false;
        }
    }

    private void ensureAppIcon(String key) {
        String k = key.toLowerCase();
        if (iconAttempted.putIfAbsent(k, Boolean.TRUE) != null) return;
        try {
            String enc = URLEncoder.encode(k, "UTF-8");
            Bitmap bmp = fetchBitmap("http://" + activeHost + ":" + activePort + "/api/icon?key=" + enc);
            if (bmp != null) {
                appIcons.put(k, bmp);
            }
        } catch (Exception ignored) {
        }
    }

    private Bitmap fetchBitmap(String urlStr) {
        HttpURLConnection conn = null;
        try {
            conn = (HttpURLConnection) new URL(urlStr).openConnection();
            conn.setConnectTimeout(1500);
            conn.setReadTimeout(2000);
            if (conn.getResponseCode() == 200) {
                InputStream is = conn.getInputStream();
                Bitmap bmp = BitmapFactory.decodeStream(is);
                is.close();
                return bmp;
            }
        } catch (Exception ignored) {
        } finally {
            if (conn != null) conn.disconnect();
        }
        return null;
    }

    private String httpGetString(String urlStr, int connMs, int readMs) throws Exception {
        HttpURLConnection conn = null;
        try {
            conn = (HttpURLConnection) new URL(urlStr).openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(connMs);
            conn.setReadTimeout(readMs);
            int code = conn.getResponseCode();
            if (code != 200) throw new Exception("HTTP " + code);
            return readStream(conn.getInputStream());
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private static String readStream(InputStream is) throws Exception {
        if (is == null) return "";
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int n;
        while ((n = is.read(buf)) != -1) {
            baos.write(buf, 0, n);
        }
        is.close();
        return new String(baos.toByteArray(), StandardCharsets.UTF_8);
    }

    private static void sleepQuiet(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException ignored) {
        }
    }
}
