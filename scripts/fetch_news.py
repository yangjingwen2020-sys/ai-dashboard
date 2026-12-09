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

def http_get(url, tries=3):
    """GET with retries; some sites intermittently answer cloud IPs with a non-feed page."""
    import time
    last = None
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": CFG["user_agent"],
                "Accept": "application/rss+xml, application/xml, text/xml, text/html;q=0.8, */*;q=0.5"})
            with urllib.request.urlopen(req, timeout=30) as r:
                text = r.read().decode("utf-8", "replace").lstrip("\ufeff \t\r\n")
            if url.endswith(".xml") and not text.startswith("<"):
                raise ValueError("not XML, starts with: " + repr(text[:60]))
            return text
        except Exception as e:
            last = e
            time.sleep(4 * (n + 1))
    raise last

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

def _txt(x):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()

def parse_anthropic(page, lab="anthropic"):
    """Best-effort: anthropic.com has no RSS. Every newsroom tile has a <time>Mon D, YYYY</time>
    followed (within a few KB) by <a href=...><h2|h3>Title</h3></a>; category is the link text just before <time>.
    Markup changes will break this -> health check flags 0 items."""
    items, seen = [], set()
    for t in re.finditer(r"<time[^>]*>\s*([A-Z][a-z]{2}) (\d{1,2}), (\d{4})\s*</time>", page):
        if t.group(1) not in MONTHS:
            continue
        tail = page[t.end(): t.end() + 4000]
        h = re.search(r'<a[^>]+href="([^"#?]+)"[^>]*>(?:(?!</a>).)*?<h\d[^>]*>(.*?)</h\d>', tail, re.S)
        if not h:
            continue
        href = h.group(1)
        url = href if href.startswith("http") else "https://www.anthropic.com" + href
        title = _txt(h.group(2))
        if not title or url in seen:
            continue
        c = re.findall(r"<a[^>]*>([^<]*)</a>", page[max(0, t.start() - 400): t.start()])
        seen.add(url)
        items.append({"lab": lab, "title": title, "url": url,
                      "published": f"{t.group(3)}-{MONTHS[t.group(1)]:02d}-{int(t.group(2)):02d}T12:00:00Z",
                      "date_precision": "day", "category": _txt(c[-1]) if c else ""})
    return items

def main():
    old = json.loads(RAW.read_text()) if RAW.exists() else {"items": [], "health": {}}
    by_lab = {}
    for it in old["items"]:
        by_lab.setdefault(it["lab"], []).append(it)
    health, now = {}, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    known = {i["url"] for i in old["items"]}
    new_found = []
    recent = (datetime.now(timezone.utc) - timedelta(days=CFG.get("feed_days", 7))).strftime("%Y-%m-%dT%H:%M:%SZ")
    for lab, src in CFG["labs"].items():
        try:
            text = http_get(src["url"])
            new = parse_rss(text, lab) if src["type"] == "rss" else parse_anthropic(text, lab)
            if not new:
                raise ValueError("parsed 0 items (source format may have changed)")
            new_found += [i for i in new if i["url"] not in known and i["published"] >= recent]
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
