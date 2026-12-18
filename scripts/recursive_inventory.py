#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读递归盘点公开 TVBox/影视仓配置；原始仓库与 all.json 不做修改。"""
import csv, json, os, re, time, urllib.parse
from collections import defaultdict
import requests
import json5

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INV_PATH = os.path.join(ROOT, "config", "resource-inventory.json")
OUT_DIR = os.path.join(ROOT, "reports")
os.makedirs(OUT_DIR, exist_ok=True)
TIMEOUT, MAX_DEPTH, MAX_URLS = 15, 4, 500  # guarded recursion ceiling
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; FagorInventory/2.0)", "Accept": "application/json,text/plain,*/*"}

def norm_url(url):
    u = urllib.parse.urlsplit(str(url).strip())
    if not u.scheme or not u.netloc: return str(url).strip()
    host = (u.hostname or "").encode("idna").decode("ascii").lower()
    netloc = host + ((":" + str(u.port)) if u.port else "")
    return urllib.parse.urlunsplit((u.scheme.lower(), netloc, u.path.rstrip("/") or "/", u.query, ""))

def parse_payload(text):
    text = text.lstrip("\ufeff").strip()
    try: return json.loads(text)
    except Exception: pass
    # JSON5 supports comments, unquoted keys and trailing commas.
    try: return json5.loads(text)
    except Exception: pass
    # Last fallback: remove illegal control characters and retry strict JSON.
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    return json.loads(cleaned)

def fetch(url):
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
    r.raise_for_status()
    return r.url, r.status_code, parse_payload(r.text)

def main():
    with open(INV_PATH, encoding="utf-8") as f: inv = json.load(f)
    # Start from the two known multi-repository parent configs, not their children.
    roots = []
    for name, path in [("拾光多仓", "output/shiguang.json"), ("挺好分享多仓", "output/tinghao.json")]:
        roots.append({"name": name, "parent": "多仓根配置", "url": "https://raw.githubusercontent.com/ruifazhang/Fagor-tvbox-ysc-config/main/" + path, "depth": 0})
    # Also audit all locally maintained original single repositories independently.
    for s in inv.get("scope", {}).get("includedSources", []):
        roots.append({"name": s.get("name", ""), "parent": "原始单仓", "url": "https://raw.githubusercontent.com/ruifazhang/Fagor-tvbox-ysc-config/main/" + s.get("path", ""), "depth": 0})
    queue, visited, urls_report, sites_report = roots[:], set(), [], []
    while queue and len(visited) < MAX_URLS:
        item = queue.pop(0)
        raw = str(item.get("url") or "").strip()
        depth = int(item.get("depth", 0))
        if not raw or depth > MAX_DEPTH: continue
        key = norm_url(raw)
        if key in visited: continue
        visited.add(key)
        row = {"url": raw, "normalizedUrl": key, "name": item.get("name", ""), "parent": item.get("parent", ""), "depth": depth}
        try:
            final_url, status, data = fetch(raw)
            row.update({"status": "ok", "httpStatus": status, "finalUrl": final_url, "topKeys": list(data.keys()) if isinstance(data, dict) else []})
            if isinstance(data, dict) and isinstance(data.get("urls"), list):
                row["kind"] = "multi"
                children = 0
                if depth < MAX_DEPTH:
                    for child in data["urls"]:
                        if not isinstance(child, dict): continue
                        child_url = child.get("url") or child.get("link")
                        if not child_url: continue
                        child_url = urllib.parse.urljoin(final_url, str(child_url).strip())
                        if norm_url(child_url) in visited: continue
                        queue.append({"name": child.get("name", ""), "parent": row["name"] or row["parent"], "url": child_url, "depth": depth + 1})
                        children += 1
                row["childCount"] = children
            elif isinstance(data, dict) and isinstance(data.get("sites"), list):
                row["kind"] = "single"
                row["siteCount"] = len(data["sites"])
                for s in data["sites"]:
                    if not isinstance(s, dict): continue
                    ext = s.get("ext", "")
                    sites_report.append({"rootParent": row["parent"], "containerName": row["name"], "containerUrl": raw,
                        "key": s.get("key", ""), "name": s.get("name", ""), "type": s.get("type", ""),
                        "api": s.get("api", ""), "ext": json.dumps(ext, ensure_ascii=False, sort_keys=True) if isinstance(ext, (dict, list)) else str(ext),
                        "jar": str(s.get("jar", "")), "searchable": s.get("searchable", ""), "quickSearch": s.get("quickSearch", ""), "filterable": s.get("filterable", "")})
            else: row["kind"] = "other"
        except Exception as e:
            row.update({"status": "error", "error": (str(e) or type(e).__name__)[:500]})
        urls_report.append(row)
        time.sleep(0.12)
    def groups(fields):
        d = defaultdict(list)
        for s in sites_report:
            k = tuple(str(s.get(f, "")) for f in fields)
            if any(k): d[k].append(s)
        return [{"count": len(v), "signature": list(k), "entries": v} for k, v in d.items() if len(v) > 1]
    exact, api = groups(["type", "api", "ext", "jar"]), groups(["type", "api"])
    summary = {"visitedUrls": len(visited), "queuedRemaining": len(queue),
        "urlSuccess": sum(x["status"] == "ok" for x in urls_report), "urlErrors": sum(x["status"] == "error" for x in urls_report),
        "singleConfigs": sum(x.get("kind") == "single" for x in urls_report), "multiConfigs": sum(x.get("kind") == "multi" for x in urls_report),
        "siteRecords": len(sites_report), "exactDuplicateGroups": len(exact), "apiDuplicateGroups": len(api),
        "depthCounts": {str(n): sum(x["depth"] == n for x in urls_report) for n in range(MAX_DEPTH + 1)},
        "limits": {"maxDepth": MAX_DEPTH, "maxUrls": MAX_URLS},
        "note": "只读递归抓取；重复组是配置候选，不等于内容或播放重复。"}
    with open(os.path.join(OUT_DIR, "recursive-inventory.json"), "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "urls": urls_report, "sites": sites_report, "exactDuplicateCandidates": exact, "apiDuplicateCandidates": api}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT_DIR, "recursive-sites.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(sites_report[0].keys()) if sites_report else ["name"])
        w.writeheader(); w.writerows(sites_report)
    with open(os.path.join(OUT_DIR, "recursive-summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__": raise SystemExit(main())
