#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deep-check type=1 MacCMS endpoints from the read-only resource inventory.

This diagnostic never edits or removes source configurations. It distinguishes
API/list/detail/play-URL presence from actual media-stream probing.
"""
import concurrent.futures
import datetime
import ipaddress
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INVENTORY = os.path.join(ROOT, "config", "resource-inventory.json")
OUTPUT = os.path.join(ROOT, "output", "cms-deep-status.json")
TIMEOUT = 10
WORKERS = 8
UA = "Mozilla/5.0 (compatible; FagorSourceCheck/1.0)"
MAX_BODY = 2 * 1024 * 1024

def safe_url(url):
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("unsupported_url")
    host = p.hostname.encode("idna").decode("ascii")
    for info in socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80)):
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise ValueError("non_public_address")
    return url

def request(url, headers=None, byte_range=None):
    safe_url(url)
    h = {"User-Agent": UA, "Accept": "application/json,text/plain,*/*"}
    if headers:
        h.update(headers)
    if byte_range:
        h["Range"] = byte_range
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
        body = res.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise ValueError("response_too_large")
        return res.status, res.headers, body

def make_api_url(api, params):
    p = urllib.parse.urlsplit(api.strip())
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)
         if k.lower() not in params]
    q.extend(params.items())
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(q), p.fragment))

def first_play_url(vod):
    raw = vod.get("vod_play_url") or ""
    # Common MacCMS format: group$$$group2; title$url#title$url
    for group in raw.split("$$$"):
        for item in group.split("#"):
            if "$" not in item:
                continue
            candidate = item.split("$", 1)[1].strip()
            if candidate.startswith(("http://", "https://")):
                return candidate
    return None

def probe_stream(url):
    try:
        status, headers, body = request(url, byte_range="bytes=0-2047")
        ctype = (headers.get("Content-Type") or "").lower()
        head = body[:512].lstrip()
        if b"#EXTM3U" in head:
            return {"status": "manifest_detected", "httpStatus": status, "contentType": ctype}
        if b"ftyp" in body[:64] or "video/mp4" in ctype:
            return {"status": "media_bytes_detected", "httpStatus": status, "contentType": ctype}
        if len(body) > 0 and (body[0] == 0x47 or "mpeg" in ctype or "video" in ctype):
            return {"status": "media_like_response", "httpStatus": status, "contentType": ctype}
        return {"status": "http_ok_unclassified", "httpStatus": status, "contentType": ctype}
    except urllib.error.HTTPError as e:
        return {"status": "http_error", "httpStatus": e.code}
    except Exception as e:
        return {"status": "probe_error", "error": type(e).__name__ + ": " + str(e)[:140]}

def check_one(item):
    out = {k: item.get(k) for k in ("sourceName", "sourcePath", "key", "name", "api")}
    out.update({"apiStatus": "not_checked", "detailStatus": "not_checked",
                "playUrlStatus": "not_checked", "streamProbe": None, "error": None})
    api = (item.get("api") or "").strip()
    try:
        list_url = make_api_url(api, {"ac": "list", "pg": "1"})
        status, headers, body = request(list_url)
        data = json.loads(body.decode("utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("list"), list):
            raise ValueError("invalid_maccms_list_schema")
        videos = data["list"]
        out["apiStatus"] = "ok"
        out["httpStatus"] = status
        out["classCount"] = len(data.get("class") or []) if isinstance(data.get("class"), list) else 0
        out["videoCount"] = len(videos)
        if not videos:
            out["detailStatus"] = "no_video_for_detail_test"
            out["playUrlStatus"] = "no_video_for_play_test"
            return out
        vod_id = videos[0].get("vod_id")
        if vod_id is None:
            out["detailStatus"] = "missing_vod_id"
            return out
        detail_url = make_api_url(api, {"ac": "detail", "ids": str(vod_id)})
        dstatus, _, dbody = request(detail_url)
        detail = json.loads(dbody.decode("utf-8-sig"))
        dlist = detail.get("list") if isinstance(detail, dict) else None
        if not isinstance(dlist, list) or not dlist:
            out["detailStatus"] = "invalid_detail_schema"
            return out
        out["detailStatus"] = "ok"
        out["detailHttpStatus"] = dstatus
        play = first_play_url(dlist[0])
        if not play:
            out["playUrlStatus"] = "no_http_play_url"
            return out
        out["playUrlStatus"] = "present"
        out["playUrlHost"] = urllib.parse.urlsplit(play).hostname
        out["streamProbe"] = probe_stream(play)
    except urllib.error.HTTPError as e:
        out["error"] = "HTTP " + str(e.code)
        out["apiStatus"] = "http_error"
    except Exception as e:
        out["error"] = type(e).__name__ + ": " + str(e)[:180]
        if out["apiStatus"] == "not_checked":
            out["apiStatus"] = "error"
    return out

def main():
    with open(INVENTORY, encoding="utf-8") as f:
        inv = json.load(f)
    # Only native type=1 CMS endpoints have a standard HTTP API contract.
    candidates = [x for x in inv.get("entries", [])
                  if str(x.get("type")) == "1"
                  and isinstance(x.get("api"), str)
                  and x["api"].startswith(("http://", "https://"))]
    # Deduplicate identical API URLs but preserve all source aliases.
    by_api = {}
    for item in candidates:
        by_api.setdefault(item["api"].rstrip("/"), []).append(item)
    unique = [items[0] for items in by_api.values()]
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(check_one, unique))
    counts = {}
    for x in results:
        key = x["apiStatus"] + "/" + x["detailStatus"] + "/" + x["playUrlStatus"]
        counts[key] = counts.get(key, 0) + 1
    output = {
        "checkedAtUtc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "scope": "unique type=1 HTTP MacCMS endpoints only",
        "inventoryType1Entries": len(candidates),
        "uniqueEndpointsChecked": len(unique),
        "aliasesRepresented": len(candidates),
        "summary": counts,
        "limitations": [
            "Does not execute type=3 Java/DRPY spiders; those require their runtime, JAR and EXT.",
            "A media URL probe is not equivalent to playback in the TVBox client.",
            "Sources are diagnostic only; no source configuration is modified or deleted."
        ],
        "results": results
    }
    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("CMS deep check: {}/{} unique endpoints returned valid list schemas".format(
        sum(1 for x in results if x["apiStatus"] == "ok"), len(results)))

if __name__ == "__main__":
    main()
