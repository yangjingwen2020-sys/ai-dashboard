#!/usr/bin/env python3
"""Track 13F-HR filings from SEC EDGAR for the institutions in config/institutions.json.

For each institution: find the latest reporting period and the one before it, download both
information tables, and compute what changed (new / exited / increased / decreased positions).
Amendments are applied: RESTATEMENT replaces the period, NEW HOLDINGS adds to it.
Sanity check: our summed value must equal the filing's own tableValueTotal.

Cheap to run often: it only downloads holdings when an institution has a filing we have not processed.
Writes: data/13f.json, data/13f_new.json (for email), site/data/f13.js
SEC fair-access: descriptive User-Agent (config/sources.json) and <10 requests/second.
"""
import json, re, sys, time, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = json.loads((ROOT / "config/sources.json").read_text())["user_agent"]
CFG = json.loads((ROOT / "config/institutions.json").read_text())
OUT_F = ROOT / "data/13f.json"

def get(url):
    time.sleep(0.2)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")

def local(tag):
    return tag.rsplit("}", 1)[-1]

def text_of(el, name):
    for c in el.iter():
        if local(c.tag) == name:
            return (c.text or "").strip()
    return ""

def parse_info_table(xml_text):
    """-> {cusip|putCall: {name,cusip,putCall,value,shares,type}} (rows of the same security are summed)."""
    root = ET.fromstring(xml_text)
    out, rows = {}, 0
    for e in root.iter():
        if local(e.tag) != "infoTable":
            continue
        rows += 1
        cusip, pc = text_of(e, "cusip"), text_of(e, "putCall")
        h = out.setdefault(cusip + "|" + pc, {"name": text_of(e, "nameOfIssuer"), "cusip": cusip, "putCall": pc,
                                               "value": 0, "shares": 0, "type": text_of(e, "sshPrnamtType")})
        h["value"] += int(float(text_of(e, "value") or 0)); h["shares"] += int(float(text_of(e, "sshPrnamt") or 0))
    return out, rows

def primary_info(xml_text):
    g = lambda n: (re.search(r"<(?:\w+:)?%s>([^<]*)<" % n, xml_text) or [None, None])[1]
    return {"amendmentType": g("amendmentType"), "tableValueTotal": g("tableValueTotal"), "tableEntryTotal": g("tableEntryTotal"),
            "reportType": g("reportType")}

def filing_base(cik, acc):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/"

def load_filing(cik, acc):
    base = filing_base(cik, acc)
    idx = json.loads(get(base + "index.json"))
    xmls = [f for f in idx["directory"]["item"] if f["name"].lower().endswith(".xml") and "primary_doc" not in f["name"].lower()]
    xmls.sort(key=lambda f: int(f.get("size") or 0), reverse=True)
    prim = primary_info(get(base + "primary_doc.xml"))
    holdings, rows = parse_info_table(get(base + xmls[0]["name"])) if xmls else ({}, 0)
    return {"acc": acc, "prim": prim, "holdings": holdings, "rows": rows}

def submissions(cik):
    j = json.loads(get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json"))
    r = j["filings"]["recent"]
    return j["name"], [dict(form=r["form"][i], acc=r["accessionNumber"][i], filed=r["filingDate"][i], period=r["reportDate"][i])
                       for i in range(len(r["form"]))]

def period_filings(rows, period):
    """Original 13F-HR (latest filed) + amendments after it, oldest first."""
    orig = [x for x in rows if x["form"] == "13F-HR" and x["period"] == period]
    amend = [x for x in rows if x["form"] == "13F-HR/A" and x["period"] == period]
    orig.sort(key=lambda x: x["filed"]); amend.sort(key=lambda x: x["filed"])
    return orig[-1:] , amend

def load_period(cik, rows, period):
    orig, amend = period_filings(rows, period)
    hold, accs, total_check = {}, [], None
    if orig:
        f = load_filing(cik, orig[0]["acc"]); hold = dict(f["holdings"]); accs.append(f["acc"]); total_check = f["prim"]["tableValueTotal"]
    for a in amend:
        f = load_filing(cik, a["acc"]); accs.append(f["acc"])
        if (f["prim"]["amendmentType"] or "").upper().startswith("RESTATE"):
            hold = dict(f["holdings"]); total_check = f["prim"]["tableValueTotal"]
        else:                                           # NEW HOLDINGS: add to what was reported
            for k, h in f["holdings"].items():
                if k in hold:
                    hold[k] = {**hold[k], "value": hold[k]["value"] + h["value"], "shares": hold[k]["shares"] + h["shares"]}
                else:
                    hold[k] = h
            total_check = None                           # combined total has no single filed figure
    return hold, accs, total_check, (orig[0]["filed"] if orig else None)

def label(h):
    return h["name"] + (f" ({h['putCall']})" if h["putCall"] else "")

def summarize(cur, prev, n=8):
    tc = sum(h["value"] for h in cur.values())
    top = [[label(h), h["cusip"], h["value"], h["shares"], round(h["value"] / tc * 100, 2)]
           for h in sorted(cur.values(), key=lambda h: -h["value"])[:10]]
    new, inc, dec, ex = [], [], [], []
    for k, h in cur.items():
        p = prev.get(k)
        if not p:
            new.append([label(h), h["cusip"], h["value"], h["shares"]]); continue
        d = h["shares"] - p["shares"]
        if d == 0: continue
        px = h["value"] / h["shares"] if h["shares"] else p["value"] / max(1, p["shares"])
        (inc if d > 0 else dec).append([label(h), h["cusip"], round(d * px), d, round(d / max(1, p["shares"]) * 100, 1)])
    for k, p in prev.items():
        if k not in cur: ex.append([label(p), p["cusip"], p["value"], p["shares"]])
    by = lambda a, i: sorted(a, key=lambda x: -abs(x[i]))[:n]
    return {"total": tc, "n": len(cur), "prev_total": sum(h["value"] for h in prev.values()), "prev_n": len(prev),
            "counts": {"new": len(new), "exited": len(ex), "increased": len(inc), "decreased": len(dec),
                       "unchanged": len(cur) - len(new) - len(inc) - len(dec)},
            "top": top, "new": by(new, 2), "exited": by(ex, 2), "increased": by(inc, 2), "decreased": by(dec, 2)}

def option_share(top):
    t = sum(r[2] for r in top)
    return round(sum(r[2] for r in top if r[0].endswith("(Put)") or r[0].endswith("(Call)")) / t * 100) if t else 0

def write_outputs(result):
    for inst in result["institutions"]:
        inst["top10_option_share"] = option_share(inst["top"]) if inst.get("top") else 0
    OUT_F.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    (ROOT / "site/data").mkdir(parents=True, exist_ok=True)
    (ROOT / "site/data/f13.js").write_text("window.F13 = " + json.dumps(result, ensure_ascii=False) + ";")

def process(inst, old_res):
    """Returns (result, is_new_filing). Downloads holdings only if the set of filings changed."""
    rep = inst.get("reporting_cik") or inst["cik"]
    name, rows = submissions(rep)
    hr = sorted({x["period"] for x in rows if x["form"] in ("13F-HR", "13F-HR/A") and x["period"]}, reverse=True)
    if len(hr) < 2:
        raise ValueError("fewer than 2 reporting periods found")
    cur_p, prev_p = hr[0], hr[1]
    accs = lambda p: [x["acc"] for x in sorted(rows, key=lambda x: x["filed"]) if x["form"].startswith("13F-HR") and x["period"] == p]
    refresh_seed = bool(old_res and old_res.get("seed"))   # first real run replaces the hand-made seed once, without sending email
    if old_res and not refresh_seed and old_res.get("period") == cur_p and sorted(old_res["accessions"]) == sorted(accs(cur_p)) \
            and sorted(old_res.get("prev_accessions", [])) == sorted(accs(prev_p)):
        return old_res, False
    cur, cur_accs, chk, filed = load_period(rep, rows, cur_p)
    prev, prev_accs, _, prev_filed = load_period(rep, rows, prev_p)
    s = summarize(cur, prev)
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(cur_p + "T00:00:00+00:00")).days
    res = {"key": inst["key"], "name": inst["name"], "cik": inst["cik"], "reporting_cik": rep, "sec_name": name,
           "period": cur_p, "prev_period": prev_p, "filed": filed, "prev_filed": prev_filed,
           "accessions": cur_accs, "prev_accessions": prev_accs, "edgar_url": filing_base(rep, cur_accs[0]),
           "value_check": (None if chk is None else int(chk) == s["total"]),
           "status": "stale" if age > CFG["stale_after_days"] else "ok",
           "status_note": (f"最新一份 13F 的报告期是 {cur_p}，此后 EDGAR 上没有新的 13F 申报。" if age > CFG["stale_after_days"] else ""),
           "redirect_note": inst.get("redirect_note", ""), **s}
    return res, not refresh_seed

def main():
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    old = json.loads(OUT_F.read_text()) if OUT_F.exists() else {"institutions": []}
    old_by = {i["key"]: i for i in old["institutions"]}
    results, new_filings, health = [], [], {}
    for inst in CFG["institutions"]:
        try:
            res, is_new = process(inst, old_by.get(inst["key"]))
            if is_new:
                new_filings.append(res)
            results.append(res); health[inst["key"]] = {"ok": True, "checked": now}
        except Exception as e:                      # keep last good data, flag the failure on the page
            print(f"[warn] {inst['key']}: {e}", file=sys.stderr)
            if inst["key"] in old_by: results.append(old_by[inst["key"]])
            health[inst["key"]] = {"ok": False, "checked": now, "error": str(e)[:200]}
    if not new_filings and all(h["ok"] for h in health.values()) and OUT_F.exists() and not any(i.get("seed") for i in old["institutions"]):
        (ROOT / "data/13f_new.json").write_text(json.dumps({"new": []}))
        print("no changes"); return
    write_outputs({"generated_at": now, "source": "SEC EDGAR (data.sec.gov / www.sec.gov/Archives)", "institutions": results,
                   "health": health, "seed_note": None})
    (ROOT / "data/13f_new.json").write_text(json.dumps({"new": new_filings}, ensure_ascii=False))
    print(f"{len(results)} institutions, {len(new_filings)} with new filings")

if __name__ == "__main__":
    main()
