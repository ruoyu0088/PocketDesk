package com.pocketdesk.app;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;

public class DeskData {
    public String layoutVer = "";
    public int remotePage = 0;
    public int remotePageSeq = 0;
    public Map<String, String> vars = new HashMap<String, String>();
    public Map<String, Double> nums = new HashMap<String, Double>();
    public Map<String, int[]> arrays = new HashMap<String, int[]>();

    public List<DiskInfo> disks = new ArrayList<DiskInfo>();
    public List<ForecastDay> forecast = new ArrayList<ForecastDay>();
    public List<ProcInfo> topCpu = new ArrayList<ProcInfo>();
    public List<ProcInfo> topMem = new ArrayList<ProcInfo>();
    public Map<String, MacroInfo> macros = new HashMap<String, MacroInfo>();
    public AsturInfo astur = new AsturInfo();

    public static class AsturWs {
        public String label = "1";
        public boolean active = false;
        public boolean occupied = false;
        public int count = 0;
    }

    public static class AsturWin {
        public float x, y, w, h;
        public String app = "Win";
        public String iconKey = "";
        public boolean focused = false;
        public boolean floating = false;
    }

    public static class AsturInfo {
        public boolean connected = false;
        public String layout = "ASTUR";
        public boolean hasLeft = false;
        public boolean hasRight = false;
        public List<AsturWs> workspaces = new ArrayList<AsturWs>();
        public List<AsturWin> windows = new ArrayList<AsturWin>();
    }

    public int mediaArtVer = 0;
    public boolean mediaHasArt = false;
    public int[] eq = new int[20];
    public int[] eqPeaks = new int[20];

    public static class DiskInfo {
        public String drive = "C:";
        public double pct = 0;
        public double free = 0;
    }

    public static class ForecastDay {
        public String label = "";
        public String date = "";
        public String hi = "--";
        public String lo = "--";
        public String desc = "";
    }

    public static class ProcInfo {
        public String name = "--";
        public double cpu = 0;
        public double memPct = 0;
        public int memMb = 0;
    }

    public static class MacroInfo {
        public String key = "";
        public String label = "";
        public String desc = "";
        public String color = "#00E5FF";
        public String type = "app";
    }

    private static int[] parseIntArray(JSONArray arr) {
        if (arr == null) return new int[0];
        int n = arr.length();
        int[] out = new int[n];
        for (int i = 0; i < n; i++) out[i] = arr.optInt(i, 0);
        return out;
    }

    private static List<ProcInfo> parseProcs(JSONArray arr) {
        List<ProcInfo> list = new ArrayList<ProcInfo>();
        if (arr == null) return list;
        for (int i = 0; i < arr.length(); i++) {
            JSONObject o = arr.optJSONObject(i);
            if (o == null) continue;
            ProcInfo p = new ProcInfo();
            p.name = o.optString("name", "--");
            p.cpu = o.optDouble("cpu", 0);
            p.memPct = o.optDouble("mem_pct", 0);
            p.memMb = o.optInt("mem_mb", 0);
            list.add(p);
        }
        return list;
    }

    public static DeskData fromJson(String raw) throws Exception {
        JSONObject j = new JSONObject(raw);
        DeskData d = new DeskData();
        d.layoutVer = j.optString("layout_ver", "");
        d.remotePage = j.optInt("remote_page", 0);
        d.remotePageSeq = j.optInt("remote_page_seq", 0);

        JSONObject vo = j.optJSONObject("vars");
        if (vo != null) {
            Iterator<String> it = vo.keys();
            while (it.hasNext()) {
                String k = it.next();
                d.vars.put(k, vo.optString(k, ""));
            }
        }
        JSONObject no = j.optJSONObject("nums");
        if (no != null) {
            Iterator<String> it = no.keys();
            while (it.hasNext()) {
                String k = it.next();
                d.nums.put(k, no.optDouble(k, 0.0));
            }
        }

        d.arrays.put("cpu_cores", parseIntArray(j.optJSONArray("cpu_cores")));
        d.arrays.put("cpu_hist", parseIntArray(j.optJSONArray("cpu_hist")));
        d.arrays.put("ram_hist", parseIntArray(j.optJSONArray("ram_hist")));
        d.arrays.put("gpu_hist", parseIntArray(j.optJSONArray("gpu_hist")));
        d.arrays.put("net_dn_hist", parseIntArray(j.optJSONArray("net_dn_hist")));
        d.arrays.put("net_up_hist", parseIntArray(j.optJSONArray("net_up_hist")));

        JSONArray dArr = j.optJSONArray("disks");
        if (dArr != null) {
            for (int i = 0; i < dArr.length(); i++) {
                JSONObject o = dArr.optJSONObject(i);
                if (o == null) continue;
                DiskInfo di = new DiskInfo();
                di.drive = o.optString("drive", "C:");
                di.pct = o.optDouble("pct", 0);
                di.free = o.optDouble("free", 0);
                d.disks.add(di);
            }
        }

        JSONArray fArr = j.optJSONArray("forecast");
        if (fArr != null) {
            for (int i = 0; i < fArr.length(); i++) {
                JSONObject fo = fArr.optJSONObject(i);
                if (fo == null) continue;
                ForecastDay fd = new ForecastDay();
                fd.label = fo.optString("label", "");
                fd.date = fo.optString("date", "");
                fd.hi = fo.optString("hi", "--");
                fd.lo = fo.optString("lo", "--");
                fd.desc = fo.optString("desc", "");
                d.forecast.add(fd);
            }
        }

        d.mediaArtVer = j.optInt("media_art_ver", 0);
        d.mediaHasArt = j.optBoolean("media_has_art", false);
        int[] eqArr = parseIntArray(j.optJSONArray("eq"));
        if (eqArr.length > 0) d.eq = eqArr;
        int[] eqP = parseIntArray(j.optJSONArray("eq_peaks"));
        if (eqP.length > 0) d.eqPeaks = eqP;

        d.topCpu = parseProcs(j.optJSONArray("top_cpu"));
        d.topMem = parseProcs(j.optJSONArray("top_mem"));

        JSONObject mac = j.optJSONObject("macros");
        if (mac != null) {
            Iterator<String> it = mac.keys();
            while (it.hasNext()) {
                String k = it.next();
                JSONObject mo = mac.optJSONObject(k);
                if (mo == null) continue;
                MacroInfo mi = new MacroInfo();
                mi.key = k;
                mi.label = mo.optString("label", k);
                mi.desc = mo.optString("desc", "");
                mi.color = mo.optString("color", "#00E5FF");
                mi.type = mo.optString("type", "app");
                d.macros.put(k, mi);
            }
        }

        JSONObject ao = j.optJSONObject("astur");
        if (ao != null) {
            d.astur.connected = ao.optBoolean("connected", false);
            d.astur.layout = ao.optString("layout", "ASTUR");
            d.astur.hasLeft = ao.optBoolean("has_left", false);
            d.astur.hasRight = ao.optBoolean("has_right", false);
            JSONArray wsArr = ao.optJSONArray("workspaces");
            if (wsArr != null) {
                for (int i = 0; i < wsArr.length(); i++) {
                    JSONObject wo = wsArr.optJSONObject(i);
                    if (wo == null) continue;
                    AsturWs ws = new AsturWs();
                    ws.label = wo.optString("label", String.valueOf(i + 1));
                    ws.active = wo.optBoolean("active", false);
                    ws.occupied = wo.optBoolean("occupied", false);
                    ws.count = wo.optInt("count", 0);
                    d.astur.workspaces.add(ws);
                }
            }
            JSONArray winArr = ao.optJSONArray("windows");
            if (winArr != null) {
                for (int i = 0; i < winArr.length(); i++) {
                    JSONObject wo = winArr.optJSONObject(i);
                    if (wo == null) continue;
                    AsturWin wi = new AsturWin();
                    wi.x = (float) wo.optDouble("x", 0);
                    wi.y = (float) wo.optDouble("y", 0);
                    wi.w = (float) wo.optDouble("w", 0.2);
                    wi.h = (float) wo.optDouble("h", 0.2);
                    wi.app = wo.optString("app", "Win");
                    wi.iconKey = wo.optString("icon_key", "");
                    wi.focused = wo.optBoolean("focused", false);
                    wi.floating = wo.optBoolean("floating", false);
                    d.astur.windows.add(wi);
                }
            }
        }
        return d;
    }
}
