#!/usr/bin/env python3
"""Fetch official news from OpenAI / Google DeepMind (RSS) and Anthropic (HTML page).

Writes data/news_raw.json. If a source fails, the previous items for that lab are KEPT
and the failure is recorded in `health` so the dashboard can show it (no silent stale data).
Run:  python scripts/fetch_news.py
"""
import json, re, sys, urllib.request, html
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config/sources.json").read_text())
RAW = ROOT / "data/news_raw.json"

def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": CFG["user_agent"]})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")

def parse_rss(xml_text, lab):
    root = ET.fromstring(xml_text)
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate")
        if not (title and link and pub):
            continue
        dt = parsedate_to_datetime(pub).astimezone(timezone.utc)
        items.append({"lab": lab, "title": html.unescape(title), "url": link,
                      "published": dt.strftime("%Y-%m-%dT%H:%M:%SZ"), "date_precision": "time",
                      "category": (it.findtext("category") or "").strip()})
    return items

MONTHS = {m: i for i, m in enumerate(
    ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"], 1)}

def parse_anthropic(page, lab="anthropic"):
    """Best-effort: anthropic.com has no RSS. Find /news/<slug> links and a nearby 'Mon D, YYYY' date.
    Markup changes will break this -> health check flags 0 items."""
    items, seen = [], set()
    for m in re.finditer(r'<a[^>]+href="((?:https://www\.anthropic\.com)?/news/[^"#?]+)"[^>]*>(.*?)</a>', page, re.S):
        href, inner = m.group(1), m.group(2)
        url = href if href.startswith("http") else "https://www.anthropic.com" + href
        if url in seen:
            continue
        text = re.sub(r"<[^>]+>", "\n", inner)
        parts = [html.unescape(p).strip() for p in text.split("\n") if p.strip()]
        d = re.search(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", " ".join(parts))
        if not d or d.group(1) not in MONTHS:
            continue
        rest = [p for p in parts if not re.fullmatch(r"[A-Z][a-z]{2} \d{1,2}, \d{4}", p)]
        if len(rest) < 1:
            continue
        # title is usually the longest text chunk; the short one is the category label
        title = max(rest, key=len)
        cat = next((p for p in rest if p != title and len(p) < 25), "")
        seen.add(url)
        items.append({"lab": lab, "title": title, "url": url,
                      "published": f"{d.group(3)}-{MONTHS[d.group(1)]:02d}-{int(d.group(2)):02d}T12:00:00Z",
                      "date_precision": "day", "category": cat})
    return items

def main():
    old = json.loads(RAW.read_text()) if RAW.exists() else {"items": [], "health": {}}
    by_lab = {}
    for it in old["items"]:
        by_lab.setdefault(it["lab"], []).append(it)
    health, now = {}, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    known = {i["url"] for i in old["items"]}
    new_found = []
    for lab, src in CFG["labs"].items():
        try:
            text = http_get(src["url"])
            new = parse_rss(text, lab) if src["type"] == "rss" else parse_anthropic(text, lab)
            if not new:
                raise ValueError("parsed 0 items (source format may have changed)")
            new_found += [i for i in new if i["url"] not in known]
            merged = {i["url"]: i for i in by_lab.get(lab, [])}
            for i in new:
                merged[i["url"]] = i          # keep history, refresh known items
            by_lab[lab] = sorted(merged.values(), key=lambda x: x["published"], reverse=True)
            health[lab] = {"ok": True, "checked": now, "items_fetched": len(new)}
        except Exception as e:
            health[lab] = {"ok": False, "checked": now, "error": str(e)[:200]}
            print(f"[warn] {lab}: {e}", file=sys.stderr)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=CFG.get("keep_days", 30))).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = sorted((i for v in by_lab.values() for i in v if i["published"] >= cutoff), key=lambda x: x["published"], reverse=True)
    (ROOT / "data/new_items.json").write_text(json.dumps({"checked": now, "new": new_found}, ensure_ascii=False, indent=1))
    RAW.write_text(json.dumps({"items": items, "health": health, "fetched_at": now}, ensure_ascii=False, indent=1))
    print(f"{len(items)} items, {len(new_found)} new; health:", {k: v["ok"] for k, v in health.items()})

if __name__ == "__main__":
    main()
