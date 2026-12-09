#!/usr/bin/env python3
"""Weekly GitHub top-10 by stars gained this week.

Source: GitHub's own Trending page (https://github.com/trending?since=weekly), which prints
"N stars this week" per repo. We take every repo on that page, sort by that number, keep the top 10,
then cross-check each one against the official REST API (current total stars, archived flag).
Also keeps a history file so the page can show week-over-week rank changes and a self-measured
star delta (this week's API star count minus last week's).

Writes: data/github.json, data/github_history.json, site/data/github.js, data/github_new.json (for email)
Env: GITHUB_TOKEN (optional but recommended; provided automatically in GitHub Actions)
"""
import json, os, re, sys, html, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = json.loads((ROOT / "config/sources.json").read_text())["user_agent"]
URL = "https://github.com/trending?since=weekly"

def get(url, api=False):
    h = {"User-Agent": UA}
    if api:
        h["Accept"] = "application/vnd.github+json"
        if os.environ.get("GITHUB_TOKEN"):
            h["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r:
        return r.read().decode("utf-8", "replace")

def num(s):
    return int(re.sub(r"[^\d]", "", s) or 0)

def clean(s):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()

def parse_trending(page):
    out = []
    for art in re.findall(r"<article[^>]*class=\"[^\"]*Box-row[^\"]*\"[^>]*>(.*?)</article>", page, re.S):
        m = re.search(r"<h2[^>]*>.*?<a[^>]+href=\"/([^\"/]+/[^\"/]+)\"", art, re.S)
        w = re.search(r"([\d,]+)\s+stars?\s+this\s+week", clean(art))
        if not (m and w):
            continue
        name = m.group(1)
        desc = re.search(r"<p[^>]*>(.*?)</p>", art, re.S)
        lang = re.search(r"itemprop=\"programmingLanguage\"[^>]*>(.*?)</span>", art, re.S)
        st = re.search(r"href=\"/" + re.escape(name) + r"/(?:stargazers|stargazers/)\"[^>]*>(.*?)</a>", art, re.S)
        fk = re.search(r"href=\"/" + re.escape(name) + r"/forks\"[^>]*>(.*?)</a>", art, re.S)
        out.append({"name": name, "url": "https://github.com/" + name,
                    "description": clean(desc.group(1)) if desc else "",
                    "language": clean(lang.group(1)) if lang else "",
                    "stars": num(clean(st.group(1))) if st else None,
                    "forks": num(clean(fk.group(1))) if fk else None,
                    "week_gain": num(w.group(1))})
    return out

def verify(item):
    try:
        d = json.loads(get("https://api.github.com/repos/" + item["name"], api=True))
        item["api_stars"] = d["stargazers_count"]; item["archived"] = d.get("archived", False)
        item["created_at"] = d.get("created_at")
        if not item["description"] and d.get("description"):
            item["description"] = d["description"]
        s = item["stars"] or item["api_stars"]
        item["verified"] = abs(item["api_stars"] - s) <= max(50, 0.05 * s)
    except Exception as e:
        item["api_stars"] = None; item["verified"] = None; item["verify_error"] = str(e)[:120]
    return item

def flags(it):
    f = []
    if it.get("forks") and it.get("stars") and it["forks"] > it["stars"]:
        f.append("fork 数高于星标数")
    if it.get("verified") is False:
        f.append("页面星标数与官方 API 不一致")
    if it.get("archived"):
        f.append("仓库已归档")
    return f

def build(items, pool_size, fetched_at, seed_note=None, health=None):
    hist_f = ROOT / "data/github_history.json"
    hist = json.loads(hist_f.read_text()) if hist_f.exists() else {"weeks": []}
    wk = "%d-W%02d" % datetime.fromisoformat(fetched_at.replace("Z", "+00:00")).isocalendar()[:2]
    prev = next((w for w in reversed(hist["weeks"]) if w["week"] != wk), None)
    prev_rank = {i["name"]: n for n, i in enumerate(prev["items"], 1)} if prev else {}
    prev_stars = {i["name"]: i.get("api_stars") or i.get("stars") for i in prev["items"]} if prev else {}
    for n, it in enumerate(items, 1):
        it["rank"] = n
        it["flags"] = flags(it)
        if prev:
            it["prev_rank"] = prev_rank.get(it["name"])
            ps, cs = prev_stars.get(it["name"]), it.get("api_stars") or it.get("stars")
            it["self_check_gain"] = (cs - ps) if (ps and cs) else None
    hist["weeks"] = [w for w in hist["weeks"] if w["week"] != wk] + [{"week": wk, "fetched_at": fetched_at, "items": items}]
    hist["weeks"] = hist["weeks"][-26:]
    hist_f.write_text(json.dumps(hist, ensure_ascii=False, indent=1))
    out = {"week": wk, "fetched_at": fetched_at, "source": URL, "pool_size": pool_size, "items": items,
           "has_prev": bool(prev), "seed_note": seed_note, "health": health or {"ok": True}}
    (ROOT / "data/github.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    (ROOT / "site/data").mkdir(parents=True, exist_ok=True)
    (ROOT / "site/data/github.js").write_text("window.GH = " + json.dumps(out, ensure_ascii=False) + ";")
    return out

def main():
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        pool = parse_trending(get(URL))
        if len(pool) < 10:
            raise ValueError(f"parsed only {len(pool)} repos (page format may have changed)")
        top = sorted(pool, key=lambda x: x["week_gain"], reverse=True)[:10]
        top = [verify(i) for i in top]
        out = build(top, len(pool), now)
        (ROOT / "data/github_new.json").write_text(json.dumps({"week": out["week"], "items": top}, ensure_ascii=False))
        print("ok", out["week"], [i["name"] for i in top])
    except Exception as e:
        print("[warn]", e, file=sys.stderr)
        f = ROOT / "data/github.json"
        if f.exists():                      # keep last good data, mark failure so the page shows it
            d = json.loads(f.read_text()); d["health"] = {"ok": False, "error": str(e)[:200], "checked": now}
            f.write_text(json.dumps(d, ensure_ascii=False, indent=1))
            (ROOT / "site/data/github.js").write_text("window.GH = " + json.dumps(d, ensure_ascii=False) + ";")
        (ROOT / "data/github_new.json").write_text(json.dumps({"week": None, "items": []}))
        sys.exit(1)

if __name__ == "__main__":
    main()
