#!/usr/bin/env python3
"""Email when a tracked institution has a NEW 13F. Reads data/13f_new.json (written by fetch_13f.py).
Env: SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, MAIL_TO. --dry prints instead of sending."""
import json, os, smtplib, sys, html
from email.message import EmailMessage
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def money(v):
    a = abs(v); s = "-" if v < 0 else ""
    return f"{s}${a/1e9:.2f}B" if a >= 1e9 else f"{s}${a/1e6:.1f}M" if a >= 1e6 else f"{s}${a/1e3:.0f}K"

def main():
    f = ROOT / "data/13f_new.json"
    new = json.loads(f.read_text())["new"] if f.exists() else []
    if not new:
        print("no new 13F, no email"); return
    L, R = [], []
    for i in new:
        c = i["counts"]; d = (i["total"] - i["prev_total"]) / i["prev_total"] * 100
        L.append(f"\n【{i['name']}】{i['period']} 报告期，{i['filed']} 提交  总值 {money(i['total'])}（{d:+.1f}% vs 上期）")
        L.append(f"新建仓 {c['new']} / 清仓 {c['exited']} / 增持 {c['increased']} / 减持 {c['decreased']}")
        R.append(f"<h3>{html.escape(i['name'])} · {i['period']}</h3><p>{i['filed']} 提交，总值 {money(i['total'])}（{d:+.1f}%）。新建仓 {c['new']} / 清仓 {c['exited']} / 增持 {c['increased']} / 减持 {c['decreased']}</p><ul>")
        for title, key, amt in (("新建仓", "new", 2), ("清仓", "exited", 2), ("增持", "increased", 2), ("减持", "decreased", 2)):
            for r in i[key][:4]:
                L.append(f"  {title}：{r[0]} {money(r[amt])}")
                R.append(f"<li>{title}：{html.escape(r[0])} {money(r[amt])}</li>")
        L.append(f"  原文：{i['edgar_url']}"); R.append(f'</ul><p><a href="{html.escape(i["edgar_url"])}">SEC 原文</a></p>')
    msg = EmailMessage(); msg["Subject"] = "13F 新申报：" + "、".join(i["name"] for i in new)
    msg["From"] = os.environ.get("SMTP_USER", "dashboard"); msg["To"] = os.environ.get("MAIL_TO", "")
    msg.set_content("\n".join(L) + "\n\n数据来自 SEC EDGAR。金额变化为按股数变化×季末均价的估算。")
    msg.add_alternative("<html><body>" + "".join(R) + "<p>数据来自 SEC EDGAR。金额变化为按股数变化×季末均价的估算。</p></body></html>", subtype="html")
    if "--dry" in sys.argv:
        print(msg["Subject"]); print("\n".join(L)); return
    if not os.environ.get("SMTP_HOST") or not os.environ.get("SMTP_PASS"):
        print("[warn] SMTP secrets not set; skipping email"); return
    with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", 465))) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"]); s.send_message(msg)
    print("sent", msg["Subject"])

if __name__ == "__main__":
    main()
