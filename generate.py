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
STATE_PATH = os.path.join(HERE, "state.json")


def http_get(url):
    # 用系统 curl 而非 urllib：macOS 自装 Python 没有 CA 证书链；
    # --http1.1 + 重试：本地网络对 HTTP/2 偶发 framing 错误
    cmd = ["curl", "-sSL", "--http1.1", "--max-time", "120", "-H", "User-Agent: lc-source-generator"]
    if TOKEN and "api.github.com" in url:
        cmd += ["-H", f"Authorization: Bearer {TOKEN}"]
    cmd.append(url)
    last_err = ""
    for attempt in range(3):
        r = subprocess.run(cmd, capture_output=True)
        if r.returncode == 0:
            return r.stdout
        last_err = r.stderr.decode(errors="replace")[:200]
    raise RuntimeError(f"curl 失败(重试3次): {last_err}")


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_date(date):
    # AltStore/SideStore 的日期解析要完整 ISO8601，纯日期补 T00:00:00Z
    if date and "T" not in date:
        return date + "T00:00:00Z"
    return date


def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(state):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1, sort_keys=True)


def stateful_date(bundle_id, version):
    # 「版本 → 首次发现时间」缓存：保证同一版本输出稳定，避免每次运行都变
    state = load_state()
    key = f"{bundle_id}:{version}"
    if key not in state:
        state[key] = now_iso()
        save_state(state)
    return state[key]


def content_length(url):
    head = subprocess.run(["curl", "-sIL", "--max-time", "60", url], capture_output=True, text=True).stdout
    m = re.search(r"(?i)content-length:\s*(\d+)", head)
    return int(m.group(1)) if m else 0


def build_app(name, bundle_id, version, date, url, size=None, icon=None, developer=None, description=None, app_id=None):
    date = normalize_date(date) or now_iso()
    v = {"version": version, "date": date, "downloadURL": url, "size": size or 0}
    app = {
        "name": name,
        "bundleIdentifier": bundle_id,
        "appID": app_id or bundle_id,
        "developerName": developer or "unknown",
        "localizedDescription": description or "",
        "version": version,
        "versionDate": date,
        "downloadURL": url,
        "size": size or 0,
        "versions": [v],
    }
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
        developer = entry.get("developer") or entry["repo"].split("/")[0]
        return build_app(entry["name"], entry["bundleIdentifier"], version,
                         rel.get("published_at"), a["browser_download_url"], a.get("size"),
                         developer=developer, description=entry.get("note"),
                         app_id=entry.get("appID"))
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
    version = vm.group(1)
    return build_app(entry["name"], entry["bundleIdentifier"], version,
                     stateful_date(entry["bundleIdentifier"], version), url,
                     content_length(url),
                     developer=entry.get("developer") or "unknown", description=entry.get("note"))


def from_upstream_json(entry):
    d = json.loads(http_get(entry["url"]))
    v = d["versions"][0]
    return build_app(entry["name"], entry["bundleIdentifier"], v["version"], v.get("date"),
                     v["downloadURL"], v.get("size"),
                     developer=entry.get("developer") or "unknown", description=entry.get("note"))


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
                                  m.get("size"), m.get("iconURL"),
                                  m.get("developerName"), m.get("localizedDescription")))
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
