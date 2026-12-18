#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读递归盘点公开 TVBox/影视仓订阅，不修改原始配置和正式入口。\n由 GitHub Actions 独立运行并生成 CSV/JSON 报告。"""
import csv, json, os, re, time, urllib.parse
from collections import defaultdict
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INV_PATH = os.path.join(ROOT, "config", "resource-inventory.json")
OUT_DIR = os.path.join(ROOT, "reports")
os.makedirs(OUT_DIR, exist_ok=True)
TIMEOUT = 12
MAX_DEPTH = 4
MAX_URLS = 500
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json,text/plain,*/*"}

def norm_url(url):
    u = urllib.parse.urlsplit(str(url).strip())
    if not u.scheme or not u.netloc: return str(url).strip()
    host = (u.hostname or "").encode("idna").decode("ascii").lower()
    netloc = host + ((":" + str(u.port)) if u.port else "")
    path = u.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((u.scheme.lower(), netloc, path, u.query, ""))

def fetch(url):
    target = str(url).strip()
    p = urllib.parse.urlsplit(target)
    if p.hostname:
        host = p.hostname.encode("idna").decode("ascii")
        target = urllib.parse.urlunsplit((p.scheme, host + ((":" + str(p.port)) if p.port else ""), p.path, p.query, p.fragment))
    r = requests.get(target, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
    r.raise_for_status()
    text = r.text.lstrip("\ufeff").strip()
    try: return r.url, r.status_code, json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.S)
        if m: return r.url, r.status_code, json.loads(m.group(0))
        raise ValueError("响应不是JSON对象")

def main():
    with open(INV_PATH, encoding="utf-8") as f: inv = json.load(f)
    roots = []
    for x in inv.get("multiRepoSources", []):
        roots.append({"name": x.get("name"), "parent": x.get("parent"), "url": x.get("url"), "depth": 0})
    # 同时将原始配置单仓作为根，避免只盘点多仓子链
    for s in inv.get("scope", {}).get("includedSources", []):
        roots.append({"name": s.get("name"), "parent": "原始单仓", "url": "https://raw.githubusercontent.com/ruifazhang/Fagor-tvbox-ysc-config/main/" + s.get("path",""), "depth": 0})
    queue = roots[:]
    visited = set()
    urls_report, sites_report, errors = [], [], []
    while queue and len(visited) < MAX_URLS:
        item = queue.pop(0)
        raw = item.get("url") or ""
        key = norm_url(raw)
        if not raw or key in visited: continue
        visited.add(key)
        row = {"url": raw, "normalizedUrl": key, "name": item.get("name",""), "parent": item.get("parent",""), "depth": item.get("depth",0)}
        try:
            final_url, status, data = fetch(raw)
            row.update({"status":"ok","httpStatus":status,"finalUrl":final_url,"topKeys":list(data.keys()) if isinstance(data,dict) else []})
            if isinstance(data,dict) and isinstance(data.get("urls"),list):
                row["kind"]="multi"
                children=0
                for child in data["urls"]:
                    if not isinstance(child,dict): continue
                    child_url=child.get("url") or child.get("link")
                    if not child_url: continue
                    child_url=urllib.parse.urljoin(final_url, str(child_url))
                    queue.append({"name":child.get("name",""),"parent":row["name"] or row["parent"],"url":child_url,"depth":row["depth"]+1})
                    children+=1
                row["childCount"]=children
            elif isinstance(data,dict) and isinstance(data.get("sites"),list):
                row["kind"]="single"; row["siteCount"]=len(data["sites"])
                for s in data["sites"]:
                    if not isinstance(s,dict): continue
                    sites_report.append({
                        "rootParent":row["parent"],"containerName":row["name"],"containerUrl":raw,
                        "key":s.get("key",""),"name":s.get("name",""),"type":s.get("type",""),
                        "api":s.get("api",""),"ext":json.dumps(s.get("ext",""),ensure_ascii=False,sort_keys=True) if isinstance(s.get("ext"),(dict,list)) else str(s.get("ext","")),
                        "jar":str(s.get("jar","")),"searchable":s.get("searchable",""),"quickSearch":s.get("quickSearch",""),"filterable":s.get("filterable","")
                    })
            else:
                row["kind"]="other"
            urls_report.append(row)
        except Exception as e:
            row.update({"status":"error","error":str(e)[:300]})
            urls_report.append(row); errors.append(row)
        time.sleep(0.15)
    # duplicates: exact config and API-only candidates
    def groups(fields):
        d=defaultdict(list)
        for s in sites_report:
            k=tuple(s.get(f,"") for f in fields)
            d[k].append(s)
        return [{"count":len(v),"signature":list(k),"entries":v} for k,v in d.items() if len(v)>1]
    exact=groups(["type","api","ext","jar"])
    api=groups(["type","api"])
    summary={
        "visitedUrls":len(visited),"queuedRemaining":len(queue),"urlSuccess":sum(x["status"]=="ok" for x in urls_report),
        "urlErrors":len(errors),"singleConfigs":sum(x.get("kind")=="single" for x in urls_report),
        "multiConfigs":sum(x.get("kind")=="multi" for x in urls_report),"siteRecords":len(sites_report),
        "exactDuplicateGroups":len(exact),"apiDuplicateGroups":len(api),
        "limits":{"maxDepth":MAX_DEPTH,"maxUrls":MAX_URLS},
        "note":"只读递归抓取；配置重复是候选，不等于内容或播放重复。"
    }
    with open(os.path.join(OUT_DIR,"recursive-inventory.json"),"w",encoding="utf-8") as f:
        json.dump({"summary":summary,"urls":urls_report,"sites":sites_report,"exactDuplicateCandidates":exact,"apiDuplicateCandidates":api},f,ensure_ascii=False,indent=2)
    with open(os.path.join(OUT_DIR,"recursive-sites.csv"),"w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(sites_report[0].keys()) if sites_report else ["name"])
        w.writeheader(); w.writerows(sites_report)
    with open(os.path.join(OUT_DIR,"recursive-summary.json"),"w",encoding="utf-8") as f:
        json.dump(summary,f,ensure_ascii=False,indent=2)
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return 0

if __name__=="__main__": raise SystemExit(main())
