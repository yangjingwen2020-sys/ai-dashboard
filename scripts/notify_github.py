#!/usr/bin/env python3
"""Weekly email of the GitHub top-10. Env: SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, MAIL_TO. --dry prints."""
import json, os, smtplib, sys, html
from email.message import EmailMessage
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def main():
    f = ROOT / "data/github_new.json"
    d = json.loads(f.read_text()) if f.exists() else {"items": []}
    if not d["items"]:
        print("no new weekly list, no email"); return
    L, R = [], []
    for i in d["items"]:
        chg = "" if i.get("prev_rank") is None and "prev_rank" not in i else (" 新上榜" if i.get("prev_rank") is None else f" (上周第{i['prev_rank']})")
        warn = ("  ⚠ " + "、".join(i["flags"])) if i.get("flags") else ""
        L.append(f"{i['rank']:>2}. {i['name']}  本周 +{i['week_gain']:,} ⭐ / 总 {i.get('stars') or i.get('api_stars') or '?'}{chg}{warn}\n    {i['url']}")
        R.append(f'<li><a href="{i["url"]}">{html.escape(i["name"])}</a> 本周 +{i["week_gain"]:,}{html.escape(chg)}{" ⚠ " + html.escape("、".join(i["flags"])) if i.get("flags") else ""}<br><small>{html.escape(i.get("description",""))}</small></li>')
    msg = EmailMessage(); msg["Subject"] = f"GitHub 周榜 {d['week']}：本周新增星标前十"
    msg["From"] = os.environ.get("SMTP_USER", "dashboard"); msg["To"] = os.environ.get("MAIL_TO", "")
    msg.set_content("\n".join(L) + "\n\n来源：github.com/trending?since=weekly，已用 GitHub API 核对总星标。")
    msg.add_alternative("<html><body><ol>" + "".join(R) + "</ol><p>来源：GitHub Trending 周榜，已用 GitHub API 核对总星标。</p></body></html>", subtype="html")
    if "--dry" in sys.argv:
        print(msg["Subject"]); print("\n".join(L)); return
    if not os.environ.get("SMTP_HOST") or not os.environ.get("SMTP_PASS"):
        print("[warn] SMTP secrets not set; skipping email"); return
    with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", 465))) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"]); s.send_message(msg)
    print("sent", msg["Subject"])

if __name__ == "__main__":
    main()
