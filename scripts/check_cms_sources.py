#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check candidate CMS VOD endpoints without modifying the source pool."""
import concurrent.futures
import datetime
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE_FILE = os.path.join(ROOT, "config", "fagor-cms.json")
OUTPUT_FILE = os.path.join(ROOT, "output", "cms-source-status.json")
TIMEOUT = 8
WORKERS = 8


def build_list_url(api):
    parts = urllib.parse.urlsplit(api.strip())
    hostname = parts.hostname or ""
    try:
        hostname = hostname.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    if ":" in hostname and not hostname.startswith("["):
        hostname = "[" + hostname + "]"
    netloc = hostname
    if parts.port:
        netloc += ":" + str(parts.port)
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    query = [(k, v) for k, v in query if k.lower() not in ("ac", "pg")]
    query.extend([("ac", "list"), ("pg", "1")])
    return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path,
                                    urllib.parse.urlencode(query), parts.fragment))


def check_one(item):
    name = item.get("name", "unnamed")
    api = item.get("api", "").strip()
    started = time.monotonic()
    result = {
        "name": name,
        "api": api,
        "status": "error",
        "latencyMs": None,
        "httpStatus": None,
        "classCount": 0,
        "videoCount": 0,
        "error": None,
    }
    if not api:
        result["error"] = "empty_api"
        return result
    req = urllib.request.Request(
        build_list_url(api),
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json,text/plain,*/*",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
            result["httpStatus"] = response.status
            body = response.read(4 * 1024 * 1024 + 1)
        if len(body) > 4 * 1024 * 1024:
            result["error"] = "response_too_large"
            return result
        data = json.loads(body.decode("utf-8-sig"))
        if not isinstance(data, dict):
            result["error"] = "json_root_not_object"
            return result
        videos = data.get("list")
        classes = data.get("class")
        if not isinstance(videos, list):
            result["error"] = "missing_list_array"
            return result
        result["classCount"] = len(classes) if isinstance(classes, list) else 0
        result["videoCount"] = len(videos)
        result["status"] = "ok"
    except urllib.error.HTTPError as exc:
        result["httpStatus"] = exc.code
        result["error"] = "http_error"
    except Exception as exc:
        result["error"] = type(exc).__name__ + ": " + str(exc)[:180]
    finally:
        result["latencyMs"] = round((time.monotonic() - started) * 1000)
    return result


def main():
    with open(SOURCE_FILE, "r", encoding="utf-8") as handle:
        config = json.load(handle)
    sources = config.get("sites", [])
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(check_one, sources))
    ok = sum(1 for item in results if item["status"] == "ok")
    output = {
        "checkedAtUtc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "total": len(results),
        "available": ok,
        "unavailable": len(results) - ok,
        "policy": "diagnostic_only_never_removes_sources",
        "results": results,
    }
    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as handle:
        json.dump(output, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print("CMS endpoint check: {}/{} available".format(ok, len(results)))


if __name__ == "__main__":
    main()
