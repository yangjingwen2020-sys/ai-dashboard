#!/usr/bin/env python3
"""Turn data/news_raw.json into data/news.json + site/data/news.js (what the page reads).

Relations (deterministic, explainable - no LLM):
  same_event : titles from DIFFERENT labs with token-Jaccard >= threshold within N days
               (e.g. a joint statement published by two labs)
  series     : items sharing an entity from config/entities.json; consecutive events are chained by date
"""
import json, re, hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENT = json.loads((ROOT / "config/entities.json").read_text())
RAW = json.loads((ROOT / "data/news_raw.json").read_text())
SRC = json.loads((ROOT / "config/sources.json").read_text())
STOP = set("a an the of to and in on for with from by at is are its our we new how that this".split())

def toks(t):
    return {w for w in re.findall(r"[a-z0-9\-]+", t.lower()) if w not in STOP}

def day(iso):
    return datetime.strptime(iso[:10], "%Y-%m-%d")

def main():
    now = datetime.now(timezone.utc)
    start = (now - timedelta(days=SRC["graph_days"])).replace(hour=0, minute=0, second=0, microsecond=0)
    feed_start = (now - timedelta(days=SRC["feed_days"])).replace(hour=0, minute=0, second=0, microsecond=0)
    items = [i for i in RAW["items"] if i["published"] >= start.strftime("%Y-%m-%dT%H:%M:%SZ")]  # graph window (30 days); the page filters the feed to feed_days
    for it in items:
        it["id"] = hashlib.sha1(it["url"].encode()).hexdigest()[:10]
        it["entities"] = [n for n, rx in ENT["entities"].items() if re.search(rx, it["title"], re.I)]
    # 1) same-event groups (union-find)
    parent = {i["id"]: i["id"] for i in items}
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    cfg, edges = ENT["same_event"], []
    for a in range(len(items)):
        for b in range(a + 1, len(items)):
            x, y = items[a], items[b]
            if x["lab"] == y["lab"]:
                continue
            if abs((day(x["published"]) - day(y["published"])).days) > cfg["max_days_apart"]:
                continue
            ta, tb = toks(x["title"]), toks(y["title"])
            j = len(ta & tb) / max(1, len(ta | tb))
            if j >= cfg["jaccard_min"]:
                parent[find(x["id"])] = find(y["id"])
                edges.append({"a": x["id"], "b": y["id"], "type": "same_event", "label": f"同一事件（标题相似度 {j:.2f}）"})
    groups = {}
    for it in items:
        groups.setdefault(find(it["id"]), []).append(it)
    # 2) series chains between event groups sharing an entity
    rep = {g: min(m, key=lambda i: i["published"]) for g, m in groups.items()}
    for ent in ENT["entities"]:
        gs = sorted({g for g, m in groups.items() if any(ent in i["entities"] for i in m)},
                    key=lambda g: rep[g]["published"])
        for g1, g2 in zip(gs, gs[1:]):
            edges.append({"a": rep[g1]["id"], "b": rep[g2]["id"], "type": "series", "label": ent})
    # 3) clusters = connected components over all edges
    p2 = {i["id"]: i["id"] for i in items}
    def f2(x):
        while p2[x] != x:
            p2[x] = p2[p2[x]]; x = p2[x]
        return x
    for e in edges:
        p2[f2(e["a"])] = f2(e["b"])
    comp = {}
    for it in items:
        comp.setdefault(f2(it["id"]), []).append(it["id"])
    clusters = []
    for ids in comp.values():
        if len(ids) < 2:
            continue
        ents = sorted({e["label"] for e in edges if e["a"] in ids and e["type"] == "series"})
        has_cross = len({next(i["lab"] for i in items if i["id"] == x) for x in ids}) > 1
        clusters.append({"ids": sorted(ids, key=lambda x: next(i["published"] for i in items if i["id"] == x)),
                         "topics": ents, "cross_lab": has_cross,
                         "same_event": any(e["type"] == "same_event" and e["a"] in ids for e in edges)})
    clusters.sort(key=lambda c: next(i["published"] for i in items if i["id"] == c["ids"][-1]), reverse=True)
    out = {"items": items, "edges": edges, "clusters": clusters, "health": RAW.get("health", {}),
           "fetched_at": RAW.get("fetched_at"), "labs": json.loads((ROOT / "config/sources.json").read_text())["labs"],
           "seed_note": RAW.get("seed_note"),
           "window": {"start": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "end": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "feed_start": feed_start.strftime("%Y-%m-%dT%H:%M:%SZ")}}
    (ROOT / "data/news.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    (ROOT / "site/data").mkdir(parents=True, exist_ok=True)
    (ROOT / "site/data/news.js").write_text("window.NEWS = " + json.dumps(out, ensure_ascii=False) + ";")
    print(f"{len(items)} items, {len(edges)} edges, {len(clusters)} clusters")

if __name__ == "__main__":
    main()
