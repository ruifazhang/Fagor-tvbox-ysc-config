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
import java.util.List;
import java.util.Map;
import java.util.LinkedHashMap;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

/**
 * Fagor CMS aggregator. Original implementation for Fagor's curated TVBox config.
 * ext JSON: {"sites":[{"name":"source name","api":"https://host/api.php/provide/vod/"}]}
 */
public class Fagor extends Spider {
    private static class Source {
        String name, api;
        Source(String n, String a) { name=n; api=a; }
    }
    private final List<Source> sources = new ArrayList<>();
    private final Map<String, List<String>> categoryMap = new HashMap<>();
    private static final String[][] MAIN_CATEGORIES = {{"movie","电影"},{"series","电视剧"},{"anime","动漫"},{"variety","综艺"},{"documentary","纪录片"},{"short","短剧"}};

    @Override public void init(Context context, String extend) {
        try {
            String raw = extend == null ? "" : extend.trim();
            if (raw.startsWith("http://") || raw.startsWith("https://")) raw = get(raw);
            JSONObject cfg = new JSONObject(raw);
            JSONArray arr = cfg.optJSONArray("sites");
            if (arr == null) return;
            for (int i=0;i<arr.length();i++) {
                JSONObject o=arr.optJSONObject(i);
                if (o==null) continue;
                String api=o.optString("api","").trim();
                if (!api.isEmpty()) sources.add(new Source(o.optString("name","源"+(i+1)),api));
            }
        } catch (Exception ignored) { }
    }

    @Override public String homeContent(boolean filter) throws Exception {
        JSONArray classes=new JSONArray();
        JSONObject filters=new JSONObject();
        categoryMap.clear();
        for(String[] c:MAIN_CATEGORIES) {
            classes.put(new JSONObject().put("type_id",c[0]).put("type_name",c[1]));
            categoryMap.put(c[0],new ArrayList<String>());
            if(filter) filters.put(c[0], commonFilters());
        }
        ExecutorService pool=Executors.newFixedThreadPool(8);
        try {
            List<Callable<JSONObject>> tasks=new ArrayList<>();
            for(int i=0;i<sources.size();i++) {
                final int index=i;
                tasks.add(() -> new JSONObject(get(action(sources.get(index).api,"ac=list&pg=1"))));
            }
            List<Future<JSONObject>> results=pool.invokeAll(tasks,15,TimeUnit.SECONDS);
            for(int i=0;i<results.size();i++) {
                Future<JSONObject> future=results.get(i);
                if(future.isCancelled()) continue;
                try {
                    JSONObject data=future.get();
                    JSONArray cls=data.optJSONArray("class");
                    if(cls==null) continue;
                    for(int j=0;j<cls.length();j++) {
                        JSONObject item=cls.optJSONObject(j); if(item==null) continue;
                        String tid=item.optString("type_id",item.optString("type_id_1",""));
                        String typeName=item.optString("type_name","");
                        String target=mapCategory(typeName);
                        if(target!=null && !tid.isEmpty()) {
                            String ref=i+"|"+tid;
                            List<String> refs=categoryMap.get(target);
                            if(!refs.contains(ref)) refs.add(ref);
                        }
                    }
                } catch(Exception ignored) { }
            }
        } finally { pool.shutdownNow(); }
        JSONObject result=new JSONObject().put("class",classes);
        if(filter) result.put("filters",filters);
        return result.toString();
    }

    private JSONArray commonFilters() throws Exception {
        JSONArray rows=new JSONArray();
        rows.put(filter("area","地区",new String[]{"全部","大陆","香港","台湾","美国","韩国","日本","英国","法国","其他"}));
        rows.put(filter("year","年份",new String[]{"全部","2026","2025","2024","2023","2022","2021","2020","2019","2018","2017","2016","2015","更早"}));
        rows.put(filter("class","类型",new String[]{"全部","动作","喜剧","爱情","科幻","悬疑","恐怖","剧情","战争","冒险","犯罪","动画"}));
        return rows;
    }
    private JSONObject filter(String key,String name,String[] values) throws Exception {
        JSONArray arr=new JSONArray();
        for(String value:values) arr.put(new JSONObject().put("n",value).put("v",value.equals("全部")?"":value));
        return new JSONObject().put("key",key).put("name",name).put("init","全部").put("value",arr);
    }
    private String mapCategory(String name) {
        String n=name==null?"":name.toLowerCase();
        if(n.contains("短剧") || n.contains("微短剧")) return "short";
        if(n.contains("纪录") || n.contains("纪实")) return "documentary";
        if(n.contains("综艺") || n.contains("真人秀") || n.contains("脱口秀")) return "variety";
        if(n.contains("动漫") || n.contains("动画") || n.contains("番剧")) return "anime";
        if(n.contains("电视剧") || n.contains("连续剧") || n.contains("剧集") || n.contains("网剧") || n.contains("国产剧") || n.contains("港台剧") || n.contains("日韩剧") || n.contains("欧美剧")) return "series";
        if(n.contains("电影") || n.contains("动作") || n.contains("喜剧") || n.contains("爱情") || n.contains("科幻") || n.contains("悬疑") || n.contains("恐怖") || n.contains("剧情片") || n.contains("战争片") || n.contains("犯罪片") || n.contains("冒险片") || n.contains("动画片")) return "movie";
        return null;
    }

    @Override public String homeVideoContent() throws Exception { return new JSONObject().put("list",new JSONArray()).toString(); }

    @Override public String categoryContent(String tid,String pg,boolean filter,HashMap<String,String> extend) throws Exception {
        JSONArray out=new JSONArray();
        List<String> refs=categoryMap.get(tid);
        if(refs==null || refs.isEmpty()) return new JSONObject().put("list",out).put("page",pg).put("pagecount",1).toString();
        ExecutorService pool=Executors.newFixedThreadPool(8);
        try {
            List<Callable<JSONObject>> tasks=new ArrayList<>();
            for(String ref:refs) {
                final String[] p=ref.split("\\|",2);
                final int idx=Integer.parseInt(p[0]);
                final String typeId=p.length>1?p[1]:"";
                tasks.add(() -> {
                    StringBuilder q=new StringBuilder("ac=list&t=").append(enc(typeId)).append("&pg=").append(enc(pg==null?"1":pg));
                    if(extend!=null) for(String k:new String[]{"area","year","class","by"}) {
                        String v=extend.get(k);
                        if(!TextUtils.isEmpty(v) && !v.equals("全部")) q.append("&").append(k).append("=").append(enc(v));
                    }
                    return new JSONObject(get(action(sources.get(idx).api,q.toString())));
                });
            }
            List<Future<JSONObject>> results=pool.invokeAll(tasks,18,TimeUnit.SECONDS);
            Map<String,JSONObject> seen=new LinkedHashMap<>();
            for(int i=0;i<results.size();i++) {
                Future<JSONObject> future=results.get(i);
                if(future.isCancelled()) continue;
                try {
                    JSONObject data=future.get();
                    String ref=refs.get(i); int idx=Integer.parseInt(ref.split("\\|",2)[0]);
                    JSONArray arr=data.optJSONArray("list");
                    if(arr==null) continue;
                    for(int j=0;j<arr.length();j++) {
                        JSONObject v=arr.optJSONObject(j); if(v==null) continue;
                        String name=v.optString("vod_name","").trim();
                        String year=v.optString("vod_year","");
                        String key=(name+"|"+year).toLowerCase();
                        if(name.isEmpty()) continue;
                        String sourceId=idx+"|"+v.optString("vod_id","");
                        JSONObject prior=seen.get(key);
                        if(prior!=null) {
                            String old=prior.optString("vod_id","");
                            if(!old.startsWith("mix|")) old="mix|"+old;
                            if(!old.contains(sourceId)) prior.put("vod_id",old+";"+sourceId);
                            continue;
                        }
                        JSONObject n=new JSONObject(v.toString());
                        n.put("vod_id",sourceId);
                        seen.put(key,n);
                        out.put(n);
                    }
                } catch(Exception ignored) { }
            }
        } finally { pool.shutdownNow(); }
        return new JSONObject().put("list",out).put("page",pg==null?"1":pg).put("pagecount",9999).put("limit",out.length()).put("total",out.length()).toString();
    }

    @Override public String detailContent(List<String> ids) throws Exception {
        JSONArray out=new JSONArray();
        if(ids==null) return new JSONObject().put("list",out).toString();
        for(String packed:ids) try {
            String[] refs=packed.startsWith("mix|")?packed.substring(4).split(";"):new String[]{packed};
            JSONObject merged=null;
            StringBuilder playFrom=new StringBuilder(), playUrl=new StringBuilder();
            for(String ref:refs) try {
                String[] p=ref.split("\\|",2); int idx=Integer.parseInt(p[0]);
                if(idx<0 || idx>=sources.size()) continue;
                String url=action(sources.get(idx).api,"ac=detail&ids="+enc(p.length>1?p[1]:""));
                JSONObject data=new JSONObject(get(url)); JSONArray arr=data.optJSONArray("list");
                if(arr==null || arr.length()==0) continue;
                JSONObject item=arr.optJSONObject(0); if(item==null) continue;
                if(merged==null) {
                    merged=new JSONObject(item.toString());
                    merged.put("vod_id",packed);
                }
                String from=item.optString("vod_play_from","");
                String urls=item.optString("vod_play_url","");
                if(!from.isEmpty() && !urls.isEmpty()) {
                    if(playFrom.length()>0) { playFrom.append("$$$"); playUrl.append("$$$"); }
                    playFrom.append(sources.get(idx).name).append(" · ").append(from.replace("$$$","/"));
                    playUrl.append(urls);
                }
            } catch(Exception ignored) { }
            if(merged!=null) {
                if(playFrom.length()>0) {
                    merged.put("vod_play_from",playFrom.toString());
                    merged.put("vod_play_url",playUrl.toString());
                }
                out.put(merged);
            }
        } catch(Exception ignored) { }
        return new JSONObject().put("list",out).toString();
    }

    @Override public String searchContent(String key,boolean quick) throws Exception { return searchContent(key,quick,"1"); }

    @Override public String searchContent(String key,boolean quick,String pg) throws Exception {
        JSONArray out=new JSONArray();
        if(TextUtils.isEmpty(key)) return new JSONObject().put("list",out).toString();
        ExecutorService pool=Executors.newFixedThreadPool(8);
        try {
            List<Callable<JSONObject>> tasks=new ArrayList<>();
            for(int i=0;i<sources.size();i++) {
                final int index=i;
                tasks.add(() -> new JSONObject(get(action(sources.get(index).api,
                    "ac=list&wd="+enc(key)+"&pg="+enc(pg==null?"1":pg)))));
            }
            List<Future<JSONObject>> results=pool.invokeAll(tasks,15,TimeUnit.SECONDS);
            for(int i=0;i<results.size();i++) {
                Future<JSONObject> future=results.get(i);
                if(future.isCancelled()) continue;
                try {
                    JSONObject data=future.get();
                    appendVideos(out,data.optJSONArray("list"),i,sources.get(i).name);
                } catch(Exception ignored) { }
            }
        } finally { pool.shutdownNow(); }
        return new JSONObject().put("list",out).toString();
    }

    @Override public String playerContent(String flag,String id,List<String> vipFlags) throws Exception {
        return new JSONObject().put("parse",0).put("playUrl","").put("url",id).put("header",new JSONObject()).toString();
    }

    private void appendVideos(JSONArray out,JSONArray arr,int idx,String source) throws Exception {
        if(arr==null) return;
        for(int i=0;i<arr.length();i++) {
            JSONObject v=arr.optJSONObject(i); if(v==null) continue;
            String name=v.optString("vod_name","").trim();
            String year=v.optString("vod_year","");
            String key=(name+"|"+year).toLowerCase();
            String sourceId=idx+"|"+v.optString("vod_id","");
            JSONObject prior=null;
            for(int j=0;j<out.length();j++) {
                JSONObject old=out.optJSONObject(j);
                if(old!=null && key.equals((old.optString("vod_name","").trim()+"|"+old.optString("vod_year","")).toLowerCase())) { prior=old; break; }
            }
            if(prior!=null) {
                String oldId=prior.optString("vod_id","");
                if(!oldId.startsWith("mix|")) oldId="mix|"+oldId;
                if(!oldId.contains(sourceId)) prior.put("vod_id",oldId+";"+sourceId);
                continue;
            }
            JSONObject n=new JSONObject(v.toString());
            n.put("vod_id",sourceId);
            if(TextUtils.isEmpty(n.optString("vod_name"))) n.put("vod_name",source);
            out.put(n);
        }
    }
    private String action(String api,String query) {
        String[] parts=api.split("\\?",2);
        String base=parts[0];
        String oldQuery=parts.length>1?parts[1]:"";
        StringBuilder merged=new StringBuilder();
        for(String item:oldQuery.split("&")) {
            if(item.isEmpty() || item.startsWith("ac=")) continue;
            if(merged.length()>0) merged.append("&");
            merged.append(item);
        }
        if(merged.length()>0) merged.append("&");
        merged.append(query);
        return base+"?"+merged.toString();
    }
    private String enc(String s) { try { return URLEncoder.encode(s==null?"":s,"UTF-8"); } catch(Exception e) { return ""; } }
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
    private String empty() { return "{\"list\":[]}"; }
}
