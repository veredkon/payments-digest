"""
Payments Innovation Weekly Digest Agent
Runs via GitHub Actions every Saturday morning.
Requires env vars: ANTHROPIC_API_KEY, RESEND_API_KEY, RECIPIENT_EMAIL
"""

import os
import json
import re
import smtplib
import urllib.request
import urllib.error
from datetime import datetime, timedelta


ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
RESEND_API_KEY = os.environ["RESEND_API_KEY"]
RECIPIENT_EMAIL = os.environ["RECIPIENT_EMAIL"]
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "digest@yourdomain.com")


def call_claude(messages, use_search=False):
    payload = {
        "model": "claude-sonnet-4-20250514",
        "max_tokens": 4096,
        "messages": messages,
    }
    if use_search:
        payload["tools"] = [{"type": "web_search_20250305", "name": "web_search"}]

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=data,
        headers={
            "Content-Type": "application/json",
            "x-api-key": ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


def extract_text(response):
    return "\n\n".join(
        block["text"]
        for block in response.get("content", [])
        if block.get("type") == "text"
    ).strip()


def safe_parse_json(text):
    text = re.sub(r"```json\s*", "", text)
    text = re.sub(r"```\s*", "", text).strip()

    start = text.find("{")
    if start == -1:
        raise ValueError("No JSON object found in response")

    depth, end = 0, -1
    for i, ch in enumerate(text[start:], start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i
                break

    if end == -1:
        raise ValueError("JSON object appears truncated")

    json_str = text[start:end + 1]
    json_str = re.sub(r",(\s*[}\]])", r"\1", json_str)  # trailing commas
    return json.loads(json_str)


def get_week_range():
    now = datetime.now()
    week_ago = now - timedelta(days=7)
    fmt = lambda d: d.strftime("%-d %B")
    return f"{fmt(week_ago)} – {fmt(now)}, {now.year}"


def generate_digest():
    print("Step 1: Searching for APAC payments innovation content...")

    search_prompt = """You are a payments innovation analyst based in Singapore covering Asia-Pacific. Search for the most important payments and fintech news from the past 7 days relevant to an APAC audience.

Focus on TWO types of content:

TYPE 1 - APAC-SPECIFIC: developments in Singapore, India, China, Hong Kong, Australia, Japan, South Korea, Indonesia, Thailand, Vietnam, Philippines, Malaysia, and the broader APAC region.

TYPE 2 - GLOBAL innovations that matter for APAC: major trends, platform updates, infrastructure changes from global players (Visa, Mastercard, Stripe, Adyen) that will shape APAC payments.

EXCLUDE: country-specific news from Canada, Latin America, or European markets with no APAC relevance.

Search across: PYMNTS APAC, Finextra Asia, The Paypers, Payments Dive, Visa blog, Mastercard newsroom, Stripe blog, Adyen blog, Fintech Futures Asia, MAS newsroom, NPCI India, Fintechnews Singapore, Techinasia, KrAsia, Australian Payments Network.

Priority topics: real-time payment interoperability (Project Nexus, PayNow linkages, UPI international), digital wallets and super-apps, cross-border payments in APAC, open banking in Asia, payment security and fraud, CBDC pilots (digital SGD, digital yuan, e-Rupee), BNPL in APAC, QR payments, AI in payments, APAC regulatory developments.

Run at least 6 searches. Then write a numbered plain-text list of 8 to 12 articles. For each item: title, source, date, 2-3 sentence description of why it matters for APAC, and 2-3 key insights. No JSON, no markdown headers. Plain numbered list only."""

    search_response = call_claude(
        [{"role": "user", "content": search_prompt}],
        use_search=True
    )
    findings = extract_text(search_response)

    if not findings or len(findings) < 100:
        raise ValueError("Agent couldn't find enough content this week.")

    print(f"Step 1 complete. Found {len(findings)} chars of content.")
    print("Step 2: Structuring into digest format...")

    week_range = get_week_range()
    structure_prompt = f"""Convert the following payments research findings into a JSON object. Output ONLY valid JSON — no markdown, no backticks, no commentary.

Required structure:
{{
  "week_range": "{week_range}",
  "items": [
    {{
      "topic_area": "one of: Real-time payments, Digital wallets, Cross-border payments, Open banking, Payment security, CBDC & digital currencies, BNPL, Merchant acquiring, Payment infrastructure, Regulatory, AI in payments",
      "title": "article title",
      "source": "publication name",
      "date": "date string",
      "summary": "2-3 sentence summary",
      "takeaways": ["takeaway one", "takeaway two"],
      "url": "url or null"
    }}
  ],
  "weekly_theme": "1-2 sentence overarching theme this week"
}}

Research findings:
{findings[:6000]}

Output ONLY the JSON object. Nothing else."""

    structure_response = call_claude(
        [{"role": "user", "content": structure_prompt}],
        use_search=False
    )
    json_text = extract_text(structure_response)
    parsed = safe_parse_json(json_text)

    if not parsed.get("items"):
        raise ValueError("Digest has no items.")

    print(f"Step 2 complete. Digest has {len(parsed['items'])} items.")
    return parsed


TOPIC_COLORS = {
    "Real-time payments":       ("#FFF3E0", "#E65100"),
    "Digital wallets":          ("#E8F5E9", "#2E7D32"),
    "Cross-border payments":    ("#E3F2FD", "#1565C0"),
    "Open banking":             ("#F3E5F5", "#7B1FA2"),
    "Payment security":         ("#FCE4EC", "#C62828"),
    "CBDC & digital currencies":("#FFFDE7", "#F57F17"),
    "BNPL":                     ("#E0F2F1", "#00695C"),
    "Merchant acquiring":       ("#FFF8E1", "#FF8F00"),
    "Payment infrastructure":   ("#ECEFF1", "#37474F"),
    "Regulatory":               ("#EDE7F6", "#4527A0"),
    "AI in payments":           ("#E8EAF6", "#283593"),
}


def get_topic_color(topic):
    for key, (bg, text) in TOPIC_COLORS.items():
        if key.lower() in (topic or "").lower():
            return bg, text
    return "#F5F5F5", "#424242"


def build_html_email(digest):
    now = datetime.now().strftime("%A, %-d %B %Y")
    week_range = digest.get("week_range", "")
    weekly_theme = digest.get("weekly_theme", "")
    items = digest.get("items", [])

    items_html = ""
    for item in items:
        bg, color = get_topic_color(item.get("topic_area", ""))
        takeaways_html = "".join(
            f"<li style='margin-bottom:6px;color:#444;'>{t}</li>"
            for t in (item.get("takeaways") or [])
        )
        url = item.get("url")
        read_more = (
            f'<a href="{url}" style="font-size:12px;color:#1a73e8;text-decoration:none;">Read full article →</a>'
            if url and url != "null" else ""
        )
        items_html += f"""
        <div style="border-bottom:1px solid #eee;padding:18px 0;">
          <span style="display:inline-block;font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:1.5px;color:{color};background:{bg};padding:3px 10px;border-radius:4px;margin-bottom:10px;">{item.get('topic_area','')}</span>
          <h3 style="font-family:Georgia,serif;font-size:17px;font-weight:600;margin:0 0 5px;line-height:1.35;color:#1a1a1a;">{item.get('title','')}</h3>
          <p style="font-family:Arial,sans-serif;font-size:11px;color:#999;margin:0 0 10px;">{item.get('source','')} &middot; {item.get('date','')}</p>
          <p style="font-family:Arial,sans-serif;font-size:14px;color:#333;line-height:1.6;margin:0 0 12px;">{item.get('summary','')}</p>
          <p style="font-family:Arial,sans-serif;font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:1.5px;color:#bbb;margin:0 0 6px;">Key Takeaways</p>
          <ul style="margin:0;padding-left:18px;font-family:Arial,sans-serif;font-size:13px;line-height:1.6;">{takeaways_html}</ul>
          <div style="margin-top:10px;">{read_more}</div>
        </div>"""

    theme_block = ""
    if weekly_theme:
        theme_block = f"""
        <div style="background:#F8F6F1;border-left:4px solid #1a1a1a;padding:14px 18px;margin-bottom:24px;border-radius:0 6px 6px 0;">
          <p style="font-family:Arial,sans-serif;font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:2px;color:#999;margin:0 0 6px;">This Week's Theme</p>
          <p style="font-family:Georgia,serif;font-size:15px;font-style:italic;margin:0;color:#333;">{weekly_theme}</p>
        </div>"""

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#f9f9f7;">
  <div style="max-width:660px;margin:32px auto;background:#fff;border-radius:8px;overflow:hidden;font-family:Arial,sans-serif;">
    <div style="padding:28px 32px;border-bottom:3px solid #1a1a1a;">
      <p style="font-family:Arial,sans-serif;font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:3px;color:#999;margin:0 0 4px;">Weekly Intelligence Brief · APAC Edition</p>
      <h1 style="font-family:Georgia,serif;font-size:28px;font-weight:700;margin:4px 0;letter-spacing:-0.5px;color:#1a1a1a;">Payments Innovation Digest</h1>
      <p style="font-size:12px;color:#999;margin:6px 0 0;">{week_range} &nbsp;·&nbsp; {len(items)} items curated &nbsp;·&nbsp; {now}</p>
    </div>
    <div style="padding:24px 32px;">
      {theme_block}
      {items_html}
      <div style="border-top:2px solid #1a1a1a;margin-top:28px;padding-top:16px;text-align:center;">
        <p style="font-size:11px;color:#bbb;margin:0;">Generated by Payments Innovation Digest Agent &nbsp;·&nbsp; APAC & Global Coverage</p>
      </div>
    </div>
  </div>
</body>
</html>"""


def send_email(subject, html_body):
    payload = json.dumps({
        "from": f"Payments Digest <{SENDER_EMAIL}>",
        "to": [RECIPIENT_EMAIL],
        "subject": subject,
        "html": html_body,
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {RESEND_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        result = json.loads(resp.read())
        print(f"Email sent. ID: {result.get('id')}")


if __name__ == "__main__":
    print(f"Starting Payments Innovation Digest Agent — {datetime.now().strftime('%Y-%m-%d %H:%M')}")

    digest = generate_digest()
    week_range = digest.get("week_range", "")
    html = build_html_email(digest)
    subject = f"Payments Innovation Digest · {week_range}"
    send_email(subject, html)

    print("Done.")
