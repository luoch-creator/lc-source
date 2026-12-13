#!/usr/bin/env python3
"""lc 个人源生成器：track.json（自动跟踪）+ manual.json（手动条目）→ apps.json（AltStore 格式）"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""


def http_get(url):
    # 用系统 curl 而非 urllib：macOS 自装 Python 没有 CA 证书链
    cmd = ["curl", "-sSL", "--max-time", "120", "-H", "User-Agent: lc-source-generator"]
    if TOKEN and "api.github.com" in url:
        cmd += ["-H", f"Authorization: Bearer {TOKEN}"]
    cmd.append(url)
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"curl 失败: {r.stderr.decode(errors='replace')[:200]}")
    return r.stdout


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_app(name, bundle_id, version, date, url, size=None, icon=None):
    # date=None 时不写 versionDate：避免「生成时刻」这类非确定值造成每次运行都变更
    v = {"version": version, "downloadURL": url}
    if date:
        v["date"] = date
    if size:
        v["size"] = size
    app = {
        "name": name,
        "bundleIdentifier": bundle_id,
        "appID": bundle_id,
        "version": version,
        "downloadURL": url,
        "versions": [v],
    }
    if date:
        app["versionDate"] = date
    if size:
        app["size"] = size
    if icon:
        app["iconURL"] = icon
    return app


def from_github(entry):
    # releases 倒序返回，从新到旧找第一个带匹配 ipa 的 release，
    # 天然实现「新 release 没传 ipa 就回退上一个」
    rels = json.loads(http_get(f"https://api.github.com/repos/{entry['repo']}/releases?per_page=30"))
    pat = re.compile(entry.get("assetRegex", r"\.ipa$"), re.I)
    for rel in rels:
        hits = [a for a in rel.get("assets", []) if pat.search(a["name"])]
        if not hits:
            continue
        if len(hits) > 1:
            print(f"  ! {entry['name']}: 多个匹配资产 {[h['name'] for h in hits]}，取第一个", file=sys.stderr)
        a = hits[0]
        if entry.get("versionFromFileRegex"):
            m = re.search(entry["versionFromFileRegex"], a["name"])
            if not m:
                raise ValueError(f"文件名 {a['name']} 提取不到版本号")
            version = m.group(1)
        elif entry.get("tagRegex"):
            m = re.search(entry["tagRegex"], rel.get("tag_name", ""))
            if not m:
                raise ValueError(f"tag {rel.get('tag_name')} 提取不到版本号")
            version = m.group(1)
        else:
            version = rel.get("tag_name", "").lstrip("v")
        return build_app(entry["name"], entry["bundleIdentifier"], version,
                         rel.get("published_at") or now_iso(), a["browser_download_url"], a.get("size"))
    raise ValueError(f"近 30 个 release 都没有匹配 {pat.pattern} 的 ipa")


def from_html_url(entry):
    html = http_get(entry["url"]).decode("utf-8", "replace")
    m = re.search(entry["urlRegex"], html)
    if not m:
        raise ValueError("页面里抓不到 ipa 直链")
    url = m.group(0)
    vm = re.search(entry["versionFromUrlRegex"], url)
    if not vm:
        raise ValueError(f"直链 {url} 提取不到版本号")
    return build_app(entry["name"], entry["bundleIdentifier"], vm.group(1), None, url)


def from_upstream_json(entry):
    d = json.loads(http_get(entry["url"]))
    v = d["versions"][0]
    return build_app(entry["name"], entry["bundleIdentifier"], v["version"],
                     v.get("date") or now_iso(), v["downloadURL"], v.get("size"))


HANDLERS = {"github": from_github, "html-url": from_html_url, "upstream-json": from_upstream_json}


def main():
    with open(os.path.join(HERE, "track.json"), encoding="utf-8") as f:
        track = json.load(f)
    apps = []
    prefix = track.get("iconURLPrefix", "").rstrip("/")
    for entry in track["apps"]:
        try:
            app = HANDLERS[entry.get("type", "github")](entry)
            if entry.get("icon") and prefix:
                app["iconURL"] = f"{prefix}/{entry['icon']}"
            apps.append(app)
            print(f"  + {entry['name']}")
        except Exception as ex:
            print(f"  ! 跳过 {entry['name']}: {ex}", file=sys.stderr)
    if len(apps) < len(track["apps"]) / 2:
        sys.exit(f"超过一半的 app 生成失败（{len(apps)}/{len(track['apps'])}），中止以免清空源")
    manual_path = os.path.join(HERE, "manual.json")
    if os.path.exists(manual_path):
        with open(manual_path, encoding="utf-8") as f:
            manual = json.load(f)
        for m in manual.get("apps", []):
            apps.append(build_app(m["name"], m["bundleIdentifier"], m["version"],
                                  m.get("versionDate") or now_iso(), m["downloadURL"],
                                  m.get("size"), m.get("iconURL")))
    source = {
        "name": track.get("sourceName", "lc-source"),
        "subtitle": track.get("sourceSubtitle", ""),
        "tintColor": track.get("tintColor", "025EB9"),
        "apps": apps,
    }
    out = os.path.join(HERE, "apps.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(source, f, ensure_ascii=False, indent=1)
    print(f"生成 {out}: {len(apps)} 个 app")


if __name__ == "__main__":
    main()
