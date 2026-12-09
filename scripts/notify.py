#!/usr/bin/env python3
"""Email a digest ONLY when fetch_news.py found new items. Uses plain SMTP (stdlib).
Env: SMTP_HOST, SMTP_PORT(465), SMTP_USER, SMTP_PASS, MAIL_TO.  `--dry` prints instead of sending."""
import json, os, smtplib, sys, html
from email.message import EmailMessage
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
LAB = {"anthropic": "Anthropic", "openai": "OpenAI", "deepmind": "Google DeepMind"}

def main():
    f = ROOT / "data/new_items.json"
    new = json.loads(f.read_text())["new"] if f.exists() else []
    if not new:
        print("no new items, no email"); return
    data = json.loads((ROOT / "data/news.json").read_text())
    urls = {n["url"] for n in new}
    by_id = {i["id"]: i for i in data["items"]}
    lines, rows = [], []
    for lab in LAB:
        mine = [n for n in new if n["lab"] == lab]
        if not mine: continue
        lines.append(f"\n【{LAB[lab]}】")
        rows.append(f"<h3>{LAB[lab]}</h3><ul>")
        for n in sorted(mine, key=lambda x: x["published"], reverse=True):
            lines.append(f"- {n['published'][:10]}  {n['title']}\n  {n['url']}")
            rows.append(f'<li>{n["published"][:10]} <a href="{html.escape(n["url"])}">{html.escape(n["title"])}</a></li>')
        rows.append("</ul>")
    rel = [c for c in data["clusters"] if any(by_id[i]["url"] in urls for i in c["ids"])]
    if rel:
        lines.append("\n【关联】")
        rows.append("<h3>关联</h3><ul>")
        for c in rel:
            t = " / ".join(c["topics"]) or "同一事件"
            lines.append(f"- {t}（{len(c['ids'])} 篇" + ("，跨公司" if c["cross_lab"] else "") + "）")
            rows.append(f"<li>{html.escape(t)}（{len(c['ids'])} 篇{'，跨公司' if c['cross_lab'] else ''}）</li>")
        rows.append("</ul>")
    msg = EmailMessage()
    msg["Subject"] = f"AI 官方新闻日报：{len(new)} 条新内容（{new[0]['published'][:10]}）"
    msg["From"] = os.environ.get("SMTP_USER", "dashboard"); msg["To"] = os.environ.get("MAIL_TO", "")
    msg.set_content("\n".join(lines)); msg.add_alternative("<html><body>" + "".join(rows) + "</body></html>", subtype="html")
    if "--dry" in sys.argv:
        print(msg["Subject"]); print("\n".join(lines)); return
    if not os.environ.get("SMTP_HOST") or not os.environ.get("SMTP_PASS"):
        print("[warn] SMTP secrets not set; skipping email (dashboard still updates)"); return
    with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", 465))) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"]); s.send_message(msg)
    print("sent", msg["Subject"])

if __name__ == "__main__":
    main()
