#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从递归盘点结果生成独立精选预览；不修改任何原始仓、all.json 或正式订阅。"""
import json, os, re, hashlib
from collections import defaultdict, Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORTS = os.path.join(ROOT, "reports")
OUTPUT = os.path.join(ROOT, "output")
os.makedirs(REPORTS, exist_ok=True)
os.makedirs(OUTPUT, exist_ok=True)

RULES = [
    ("儿童内容", r"儿童|少儿|宝宝|儿歌|亲子|绘本|幼教|贝乐虎|小猪佩奇|汪汪队|奥特曼|动画片"),
    ("动漫番剧", r"动漫|番剧|新番|漫画|二次元|acg|anime"),
    ("4K高清", r"4k|超清|蓝光|高清|uhd|杜比|hdr"),
    ("网盘搜索", r"网盘|夸克|阿里云盘|百度网盘|uc网盘|迅雷云盘|盘搜|资源搜索"),
    ("短剧短视频", r"短剧|短视频|微短剧|抖音|快手|小视频"),
    ("直播体育", r"直播|体育|电视台|卫视|cctv|赛事|球赛"),
    ("音乐", r"音乐|歌曲|mv|电台|听歌"),
]
VALID_TYPES = {0, 1, 3, 4}

def category(s):
    text = " ".join(str(s.get(k, "")) for k in ("name", "key", "api", "ext")).lower()
    for label, pattern in RULES:
        if re.search(pattern, text, re.I):
            return label
    if re.search(r"电影|电视剧|影视|视频|片库|影院|搜索|采集|资源站|cms", text, re.I):
        return "影视综合"
    return "待人工分类"

def norm_type(v):
    try:
        n = int(v)
        return n if n in VALID_TYPES else None
    except Exception:
        return None

def truth(v):
    return str(v).strip().lower() in ("1", "true", "yes", "是")

def main():
    src = os.path.join(REPORTS, "recursive-inventory.json")
    with open(src, encoding="utf-8") as f:
        inv = json.load(f)
    raw = inv.get("sites", [])
    groups = defaultdict(list)
    rejected = []
    for s in raw:
        typ = norm_type(s.get("type"))
        api = str(s.get("api", "")).strip()
        if typ is None or not api:
            rejected.append({"source": s, "reason": "type 不合法或 api 为空"})
            continue
        ext = str(s.get("ext", "")).strip()
        jar = str(s.get("jar", "")).strip()
        sig = (str(typ), api, ext, jar)
        groups[sig].append(s)

    chosen, duplicate_map = [], []
    for sig, entries in groups.items():
        # 选择优先级：自有单仓 > 第三方多仓；功能完整度 > 名称信息量。
        def score(s):
            own = 1 if s.get("rootParent") == "原始单仓" else 0
            features = sum(truth(s.get(k)) for k in ("searchable", "quickSearch", "filterable"))
            name_len = len(str(s.get("name", "")))
            return (own, features, name_len)
        ordered = sorted(entries, key=score, reverse=True)
        chosen.append(ordered[0])
        if len(entries) > 1:
            duplicate_map.append({
                "signature": list(sig),
                "kept": {"name": ordered[0].get("name"), "containerName": ordered[0].get("containerName"), "rootParent": ordered[0].get("rootParent")},
                "allSources": [{"name": x.get("name"), "containerName": x.get("containerName"), "containerUrl": x.get("containerUrl"), "rootParent": x.get("rootParent")} for x in ordered],
                "removedCandidateCount": len(entries) - 1
            })

    sites, manifest_sites = [], []
    for s in chosen:
        cat = category(s)
        name = str(s.get("name") or s.get("key") or "未命名站点").strip()
        site = {"key": str(s.get("key") or name), "name": "【%s】%s" % (cat, name),
                "type": int(s["type"]), "api": str(s["api"]).strip()}
        ext = str(s.get("ext", "")).strip()
        jar = str(s.get("jar", "")).strip()
        if ext:
            try: site["ext"] = json.loads(ext)
            except Exception: site["ext"] = ext
        if jar: site["jar"] = jar
        for field in ("searchable", "quickSearch", "filterable"):
            v = s.get(field)
            if v not in (None, ""):
                site[field] = truth(v)
        sites.append(site)
        manifest_sites.append({
            "key": site["key"], "name": name, "category": cat, "type": site["type"], "api": site["api"],
            "ext": site.get("ext", ""), "jar": site.get("jar", ""),
            "selectedSource": {"containerName": s.get("containerName"), "containerUrl": s.get("containerUrl"), "rootParent": s.get("rootParent")},
            "playbackVerified": False
        })

    # 稳定排序：分类后站点名；原始资源池不受影响。
    sites.sort(key=lambda x: (category({"name": x["name"]}), x["name"].lower()))
    manifest_sites.sort(key=lambda x: (x["category"], x["name"].lower()))
    counts = Counter(x["category"] for x in manifest_sites)
    preview = {
        "warningText": "发哥精选资源预览：由公开单仓递归盘点生成，已按严格配置签名去重并做关键词分类。分类仅为机器初筛；所有站点均未完成客户端真实播放验证。此文件不替代正式订阅。",
        "sites": sites
    }
    summary = {
        "rawSiteRecords": len(raw), "validCandidateRecords": sum(len(v) for v in groups.values()),
        "strictDuplicateGroups": len(duplicate_map), "strictDuplicateRemovedCandidates": sum(x["removedCandidateCount"] for x in duplicate_map),
        "previewSiteCount": len(sites), "rejectedRecords": len(rejected),
        "categoryCounts": dict(sorted(counts.items())),
        "playbackVerified": 0, "status": "preview_only",
        "notes": ["仅按 type+api+ext+jar 完全一致进行配置级去重，不代表内容重复。", "分类依据名称、key、api、ext 关键词自动初筛，待人工复核。", "未执行客户端播放验证。", "不修改 all.json、馨馨精选或任何原始单仓。"]
    }
    with open(os.path.join(OUTPUT, "发哥精选-资源预览.json"), "w", encoding="utf-8") as f:
        json.dump(preview, f, ensure_ascii=False, indent=2)
    with open(os.path.join(REPORTS, "curation-manifest-2026-12-18.json"), "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "sites": manifest_sites, "duplicateSourceMap": duplicate_map, "rejected": rejected}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(REPORTS, "curation-summary-2026-12-18.md"), "w", encoding="utf-8") as f:
        f.write("# 发哥精选资源预览整理报告\n\n")
        f.write("## 处理结果\n\n")
        for k, v in summary.items():
            if k != "categoryCounts" and k != "notes": f.write(f"- **{k}**：{v}\n")
        f.write("\n## 分类统计\n\n")
        for k, v in sorted(counts.items()): f.write(f"- {k}：{v}\n")
        f.write("\n## 处理边界\n\n" + "".join(f"- {x}\n" for x in summary["notes"]))
    # Structural validation: fail the job if preview is malformed.
    with open(os.path.join(OUTPUT, "发哥精选-资源预览.json"), encoding="utf-8") as f:
        check = json.load(f)
    assert isinstance(check.get("sites"), list) and len(check["sites"]) == len(sites)
    assert all(set(("key", "type", "api")).issubset(x) and x["type"] in VALID_TYPES and x["api"] for x in check["sites"])
    print(json.dumps(summary, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
