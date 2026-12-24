"""Looks for recent injury, illness and withdrawal headlines about a player (Google News feed). Flags only; it never changes a price."""
import email.utils, html, re, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

BAD = re.compile(r"\b(withdr[ae]ws?|withdrew|withdrawn|withdrawal|pulls? out|pulled out|injur\w*|retires?|retired|retirement|ill|illness|sick|virus|surgery|doubtful|questionable|ruled out|sidelined|scratched|strain\w*|sprain\w*|fracture\w*|concussion|suspended|layoff|comeback)\b", re.I)
used = 0; failed = 0

def check(player, sport, days=10, limit=30, now=None):
    """up to three worrying headlines: [title, link, date]"""
    global used, failed
    if used >= limit or failed >= 3: return None
    used += 1; now = now or datetime.now(timezone.utc)
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(dict(q=f'"{player}" {sport} when:{days}d', hl="en-US", gl="US", ceid="US:en"))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (personal, non-commercial)"}), timeout=20) as r: root = ET.fromstring(r.read())
    except Exception: failed += 1; return None
    parts = [w for w in re.sub(r"\b(jr|sr|ii|iii|iv)\b\.?", "", player.lower()).split()]; first, last = parts[0], parts[-1]; out = []
    for i in root.iter("item"):
        t = html.unescape(i.findtext("title") or ""); link = i.findtext("link") or ""
        try: d = email.utils.parsedate_to_datetime(i.findtext("pubDate") or "")
        except (TypeError, ValueError): continue
        if d.tzinfo is None: d = d.replace(tzinfo=timezone.utc)
        if now-d <= timedelta(days=days) and first in t.lower() and last in t.lower() and BAD.search(t) and link.startswith("https://"): out.append([t[:160], link, d.strftime("%Y-%m-%d")])
    return sorted(out, key=lambda x: x[2], reverse=True)[:3]
