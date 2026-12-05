package com.github.catvod.spider;

import android.content.Context;
import android.text.TextUtils;
import com.github.catvod.crawler.Spider;
import org.json.JSONArray;
import org.json.JSONObject;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

/**
 * Xinxin child-content spider.
 * Only exact whitelist titles are searchable; videos with unknown or <300s
 * duration are excluded. CMS source metadata is supplied by baby/xinxin-catalog.json.
 */
public class Xinxin extends Spider {
    private static class Source {
        String name, api;
        Source(String n,String a) { name=n; api=a; }
    }
    private static class Program {
        String id,title,category,collection,status,preferredLine;
        Program(JSONObject o) {
            id=o.optString("id",""); title=o.optString("title","");
            category=o.optString("category",""); collection=o.optString("collection","");
            status=o.optString("status",""); preferredLine=o.optString("preferredLine","");
        }
    }
    private final List<Source> sources=new ArrayList<>();
    private final List<Program> whitelist=new ArrayList<>();
    private final Map<String,String> categoryNames=new LinkedHashMap<>();
    private final Map<String,String> collectionNames=new LinkedHashMap<>();
    private static final int MIN_DURATION=300;

    @Override public void init(Context context,String extend) {
        try {
            String raw=extend==null?"":extend.trim();
            if(raw.startsWith("http://") || raw.startsWith("https://")) raw=get(raw);
            JSONObject cfg=new JSONObject(raw);
            JSONArray cats=cfg.optJSONArray("categories");
            if(cats!=null) for(int i=0;i<cats.length();i++) {
                JSONObject o=cats.optJSONObject(i);
                if(o!=null) categoryNames.put(o.optString("id",""),o.optString("name",""));
            }
            JSONArray cols=cfg.optJSONArray("collections");
            if(cols!=null) for(int i=0;i<cols.length();i++) {
                JSONObject o=cols.optJSONObject(i);
                if(o!=null) collectionNames.put(o.optString("id",""),o.optString("name",""));
            }
            JSONArray items=cfg.optJSONArray("whitelist");
            if(items!=null) for(int i=0;i<items.length();i++) {
                JSONObject o=items.optJSONObject(i);
                if(o!=null && !o.optString("title","").isEmpty()) whitelist.add(new Program(o));
            }
            JSONArray sites=cfg.optJSONArray("sites");
            if(sites!=null) for(int i=0;i<sites.length();i++) {
                JSONObject o=sites.optJSONObject(i);
                if(o==null) continue;
                String api=o.optString("api","").trim();
                if(!api.isEmpty()) sources.add(new Source(o.optString("name","儿童内容源"),api));
            }
        } catch(Exception ignored) { }
    }

    @Override public String homeContent(boolean filter) throws Exception {
        JSONArray classes=new JSONArray();
        JSONObject filters=new JSONObject();
        for(Map.Entry<String,String> e:categoryNames.entrySet()) {
            classes.put(new JSONObject().put("type_id",e.getKey()).put("type_name",e.getValue()));
            if(filter && "animation".equals(e.getKey())) {
                JSONArray rows=new JSONArray(), vals=new JSONArray();
                vals.put(new JSONObject().put("n","全部").put("v",""));
                for(Map.Entry<String,String> c:collectionNames.entrySet())
                    vals.put(new JSONObject().put("n",c.getValue()).put("v",c.getKey()));
                rows.put(new JSONObject().put("key","collection").put("name","专题").put("init","全部").put("value",vals));
                filters.put(e.getKey(),rows);
            }
        }
        JSONObject result=new JSONObject().put("class",classes);
        if(filter) result.put("filters",filters);
        return result.toString();
    }

    @Override public String homeVideoContent() throws Exception {
        return new JSONObject().put("list",new JSONArray()).toString();
    }

    @Override public String categoryContent(String tid,String pg,boolean filter,HashMap<String,String> extend) throws Exception {
        JSONArray out=new JSONArray();
        String collection=extend==null?"":extend.get("collection");
        List<Program> selected=new ArrayList<>();
        for(Program p:whitelist) {
            if(!p.category.equals(tid)) continue;
            if(!TextUtils.isEmpty(collection) && !collection.equals(p.collection)) continue;
            selected.add(p);
        }
        ExecutorService pool=Executors.newFixedThreadPool(8);
        try {
            List<Callable<JSONArray>> tasks=new ArrayList<>();
            for(Program p:selected) tasks.add(() -> findProgram(p));
            List<Future<JSONArray>> results=pool.invokeAll(tasks,45,TimeUnit.SECONDS);
            for(int i=0;i<results.size();i++) {
                Future<JSONArray> f=results.get(i);
                if(f.isCancelled()) continue;
                try {
                    JSONArray arr=f.get();
                    for(int j=0;j<arr.length();j++) out.put(arr.getJSONObject(j));
                } catch(Exception ignored) { }
            }
        } finally { pool.shutdownNow(); }
        return new JSONObject().put("list",out).put("page",pg==null?"1":pg)
            .put("pagecount",1).put("limit",out.length()).put("total",out.length()).toString();
    }

    private JSONArray findProgram(Program p) throws Exception {
        JSONArray found=new JSONArray();
        ExecutorService pool=Executors.newFixedThreadPool(8);
        try {
            List<Callable<JSONObject>> tasks=new ArrayList<>();
            for(int i=0;i<sources.size();i++) {
                final int idx=i;
                tasks.add(() -> new JSONObject(get(action(sources.get(idx).api,
                    "ac=list&wd="+enc(p.title)+"&pg=1"))));
            }
            List<Future<JSONObject>> results=pool.invokeAll(tasks,25,TimeUnit.SECONDS);
            Map<String,JSONObject> dedup=new LinkedHashMap<>();
            for(int i=0;i<results.size();i++) {
                Future<JSONObject> f=results.get(i);
                if(f.isCancelled()) continue;
                try {
                    JSONArray list=f.get().optJSONArray("list");
                    if(list==null) continue;
                    for(int j=0;j<list.length();j++) {
                        JSONObject v=list.optJSONObject(j); if(v==null) continue;
                        String name=v.optString("vod_name","").trim();
                        if(!isTitleMatch(name,p.title)) continue;
                        int duration=durationSeconds(v);
                        JSONObject full=v;
                        if(duration<0) {
                            try {
                                JSONObject detail=new JSONObject(get(action(sources.get(i).api,
                                    "ac=detail&ids="+enc(v.optString("vod_id","")))));
                                JSONArray details=detail.optJSONArray("list");
                                if(details!=null && details.length()>0) {
                                    JSONObject candidate=details.optJSONObject(0);
                                    if(candidate!=null) { full=candidate; duration=durationSeconds(candidate); }
                                }
                            } catch(Exception ignored) { }
                        }
                        if(duration<MIN_DURATION) continue;
                        String sourceId=i+"|"+v.optString("vod_id","");
                        JSONObject n=new JSONObject(full.toString());
                        n.put("vod_id",sourceId);
                        n.put("vod_name",p.title);
                        n.put("vod_remarks",durationLabel(duration));
                        n.put("vod_tag","馨馨精选");
                        dedup.put(sourceId,n);
                    }
                } catch(Exception ignored) { }
            }
            for(JSONObject v:dedup.values()) found.put(v);
        } finally { pool.shutdownNow(); }
        return found;
    }

    @Override public String detailContent(List<String> ids) throws Exception {
        JSONArray out=new JSONArray();
        if(ids==null) return new JSONObject().put("list",out).toString();
        for(String id:ids) try {
            String[] p=id.split("\\|",2);
            int idx=Integer.parseInt(p[0]);
            if(idx<0 || idx>=sources.size()) continue;
            JSONObject data=new JSONObject(get(action(sources.get(idx).api,"ac=detail&ids="+enc(p.length>1?p[1]:""))));
            JSONArray arr=data.optJSONArray("list");
            if(arr==null || arr.length()==0) continue;
            JSONObject item=arr.optJSONObject(0);
            if(item!=null) {
                JSONObject n=new JSONObject(item.toString());
                n.put("vod_id",id);
                out.put(n);
            }
        } catch(Exception ignored) { }
        return new JSONObject().put("list",out).toString();
    }

    @Override public String searchContent(String key,boolean quick) throws Exception {
        JSONArray out=new JSONArray();
        if(TextUtils.isEmpty(key)) return new JSONObject().put("list",out).toString();
        for(Program p:whitelist) if(p.title.contains(key) || key.contains(p.title)) {
            JSONArray arr=findProgram(p);
            for(int i=0;i<arr.length();i++) out.put(arr.getJSONObject(i));
        }
        return new JSONObject().put("list",out).toString();
    }

    @Override public String playerContent(String flag,String id,List<String> vipFlags) throws Exception {
        return new JSONObject().put("parse",0).put("playUrl","").put("url",id).put("header",new JSONObject()).toString();
    }

    private boolean isTitleMatch(String source,String expected) {
        String a=normalize(source), b=normalize(expected);
        if(a.equals(b)) return true;
        // Allow harmless season suffix/prefix differences, but never merge different season numbers.
        if(a.contains("第一季") && b.contains("第二季") || a.contains("第二季") && b.contains("第一季")) return false;
        if(a.contains("第三季") && !b.contains("第三季") || b.contains("第三季") && !a.contains("第三季")) return false;
        return (a.contains(b) || b.contains(a)) && Math.abs(a.length()-b.length())<=4;
    }
    private int durationSeconds(JSONObject v) {
        String[] keys={"vod_duration","duration","vod_length","vod_runtime","runtime","vod_remarks","vod_content"};
        for(String key:keys) {
            String raw=v.optString(key,"").trim();
            if(raw.isEmpty()) continue;
            java.util.regex.Matcher m=java.util.regex.Pattern.compile("(\\d{1,3})\\s*(?:分钟|min|mins|minute)").matcher(raw.toLowerCase());
            if(m.find()) try { return Integer.parseInt(m.group(1))*60; } catch(Exception ignored) { }
            m=java.util.regex.Pattern.compile("(\\d{1,2}:\\d{2}(?::\\d{2})?)").matcher(raw);
            if(m.find()) try {
                String[] p=m.group(1).split(":"); int total=0;
                for(String part:p) total=total*60+Integer.parseInt(part);
                return total;
            } catch(Exception ignored) { }
            if(key.equals("vod_duration") || key.equals("duration") || key.equals("vod_length") || key.equals("vod_runtime") || key.equals("runtime")) {
                try {
                    if(raw.matches("\\d+")) {
                        int n=Integer.parseInt(raw);
                        if(n>=300) return n;
                        if(n>=5) return n*60;
                    }
                } catch(Exception ignored) { }
            }
        }
        return -1;
    }
    private String durationLabel(int seconds) {
        return String.format("%d分钟",Math.max(1,seconds/60));
    }
    private String normalize(String s) {
        return s==null?"":s.toLowerCase().replace(" ","").replace("　","")
            .replace("：",":").replace("（","(").replace("）",")");
    }
    private String action(String api,String query) {
        String[] parts=api.split("\\?",2);
        String base=parts[0], old=parts.length>1?parts[1]:"";
        StringBuilder b=new StringBuilder();
        for(String item:old.split("&")) if(!item.isEmpty() && !item.startsWith("ac=")) {
            if(b.length()>0)b.append("&"); b.append(item);
        }
        if(b.length()>0)b.append("&");
        return base+"?"+b.toString()+query;
    }
    private String enc(String s) {
        try { return URLEncoder.encode(s==null?"":s,"UTF-8"); } catch(Exception e) { return ""; }
    }
    private String get(String address) throws Exception {
        HttpURLConnection c=(HttpURLConnection)new URL(address).openConnection();
        c.setRequestMethod("GET"); c.setConnectTimeout(8000); c.setReadTimeout(10000);
        c.setRequestProperty("User-Agent","Mozilla/5.0");
        c.setRequestProperty("Accept","application/json,text/plain,*/*");
        try {
            InputStream in=c.getResponseCode()<400?c.getInputStream():c.getErrorStream();
            BufferedReader r=new BufferedReader(new InputStreamReader(in,"UTF-8"));
            StringBuilder b=new StringBuilder(); String line;
            while((line=r.readLine())!=null)b.append(line);
            return b.toString();
        } finally { c.disconnect(); }
    }
}
