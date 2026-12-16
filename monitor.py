"""
Avengers: Doomsday ticket alert - checks District (district.in) and pushes a
phone notification through ntfy.sh when a matching show opens.

Watches (English only, 22-25 Dec 2026, show start 09:00-20:00):
  - PVR Palazzo, The Nexus Vijaya Mall    -> MS Infinity Vision 3D  and  normal 3D
  - INOX Luxe Phoenix Market City          -> MS Infinity Vision 3D  only

Runs once per invocation (GitHub Actions calls it every ~10 min).
State (shows already alerted) is kept in state.json so you only get pinged
for NEW shows.
"""

import json
import os
import re
import sys
from datetime import date, datetime, time
from pathlib import Path

from curl_cffi import requests  # impersonates real Chrome TLS -> fewer bot blocks

# ----------------------------------------------------------------- settings --
MOVIE_URL = "https://www.district.in/movies/avengers-doomsday-movie-tickets-in-chennai-MV176735"
ENGLISH_FMT_ID = "Mm5dpqTqJz"          # District's id for the English version
DATES = [date(2026, 12, d) for d in (22, 23, 24, 25)]
EARLIEST = time(9, 0)
LATEST = time(20, 0)

# District cinema id -> (short name, formats wanted)
CINEMAS = {
    1022274: ("PVR Palazzo", {"MS INFINITY VISION 3D", "3D"}),
    1020779: ("INOX Luxe Phoenix", {"MS INFINITY VISION 3D"}),
}

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
STATE_FILE = Path(__file__).with_name("state.json")
BLOCKED_ALERT_AFTER = 3   # consecutive failed runs before a "monitor is blocked" ping

# Chennai location cookies (without them District shows "No show found")
LOCATION_COOKIE = (
    "%7B%22id%22%3A7%2C%22title%22%3A%22Kannappar%20Thidal%22%2C%22subtitle%22%3A%22Park%20Town%2C%20Tiruvallur%22"
    "%2C%22lat%22%3A13.0895%2C%22long%22%3A80.2739%2C%22cityId%22%3A7%2C%22cityName%22%3A%22Chennai%22%2C%22pCityId"
    "%22%3A%2234%22%2C%22pCityKey%22%3A%22chennai%22%2C%22pCityName%22%3A%22Chennai%22%2C%22pStateKey%22%3A%22tamil-nadu"
    "%22%2C%22pStateName%22%3A%22Tamil%20Nadu%22%2C%22placeType%22%3A%22GOOGLE_PLACE%22%2C%22placeId%22%3A%22ChIJP9uxJPllUjoRijFWljyUQfU"
    "%22%2C%22countryId%22%3A%221%22%2C%22subzoneId%22%3A%226008%22%2C%22zoneId%22%3A%226400%22%7D"
)
USER_LOCATION_COOKIE = (
    "eyJsb2NhdGlvbl9kYXRhIjp7Imdwc19sYXQiOjEzLjA4OTUsImdwc19sbmciOjgwLjI3MzksInVzZXJfbGF0IjoxMy4wODk1LCJ1c2VyX2xuZyI6ODAu"
    "MjczOSwiY2l0eV9pZCI6NywiY2l0eV9uYW1lIjoiQ2hlbm5haSIsImNvdW50cnlfaWQiOiIxIiwiel9zdWJ6b25lX2lkIjoiNjAwOCIsInpfem9uZV9p"
    "ZCI6IjY0MDAiLCJwX2NpdHlfaWQiOiIzNCIsInBfY2l0eV9rZXkiOiJjaGVubmFpIiwicG9pX2lkIjowLCJpc19sb2NhdGlvbl91bnN1cHBvcnRlZCI6"
    "ZmFsc2V9LCJhdmFpbGFibGVfdGFicyI6WyJkaW5pbmciLCJtb3ZpZXMiLCJldmVudHMiLCJzaG9wcGluZyIsImF0dHJhY3Rpb24iLCJwbGF5Il19"
)
COOKIES = {
    "location": LOCATION_COOKIE,
    "userLocation": USER_LOCATION_COOKIE,
    "x-user-lat": "13.089500", "x-user-lng": "80.273900",
    "x-gps-lat": "13.089500", "x-gps-lng": "80.273900",
    ENGLISH_FMT_ID: "true",
}


# ------------------------------------------------------------------ helpers --
def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"seen": [], "fail_streak": 0, "blocked_alert_sent": False}


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def notify(title, message, priority="high", click=None, tags="tickets"):
    print(f"[notify] {title}\n{message}")
    if not NTFY_TOPIC:
        print("NTFY_TOPIC not set - skipping push")
        return
    headers = {"Title": title, "Priority": priority, "Tags": tags}
    if click:
        headers["Click"] = click
    r = requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data=message.encode("utf-8"),
                      headers=headers, timeout=20)
    r.raise_for_status()


SID_RE = re.compile(r'\{"sid":\s*"')


def extract_sessions(html):
    """Pull every {"sid": ...} session object out of District's page data."""
    if not SID_RE.search(html) and '\\"sid\\"' in html:
        html = html.replace('\\"', '"')
    decoder = json.JSONDecoder()
    sessions = {}
    for mt in SID_RE.finditer(html):
        try:
            obj, _ = decoder.raw_decode(html, mt.start())
        except json.JSONDecodeError:
            continue
        key = obj.get("encSessionId") or f'{obj.get("cid")}-{obj.get("sid")}'
        sessions[key] = obj
    return list(sessions.values())


def matches(s, day):
    try:
        cid = int(s.get("cid"))
    except (TypeError, ValueError):
        return False
    if cid not in CINEMAS:
        return False
    _, formats = CINEMAS[cid]
    if (s.get("lang") or "").strip().lower() != "english":
        return False
    if (s.get("scrnFmt") or "").strip().upper() not in formats:
        return False
    if s.get("showDate") != day.isoformat():
        return False
    start = datetime.fromisoformat(s["showTimeLocal"]).time()
    return EARLIEST <= start <= LATEST


def seat_link(s, day):
    enc = s.get("encSessionId")
    if not enc:
        return f"{MOVIE_URL}?frmtid={ENGLISH_FMT_ID}&fromdate={day.isoformat()}"
    return (f"https://www.district.in/movies/seat-layout/{ENGLISH_FMT_ID}?encsessionid={enc}"
            f"&fromdate={day.isoformat()}&freeseating=false&fromsessions=true&type=MOVIES&contentid=176735")


# --------------------------------------------------------------------- main --
def main():
    if os.environ.get("TEST_ALERT") == "true":
        notify("Test: ticket monitor is set up",
               "If you see this, phone alerts work. Real alerts will look like this but louder.",
               priority="urgent", click=MOVIE_URL, tags="tada")
    if date.today() > DATES[-1]:
        print("All target dates have passed - nothing to do.")
        return 0

    state = load_state()
    seen = set(state["seen"])
    session = requests.Session(impersonate="chrome")
    new_hits, pages_ok = [], 0

    for day in DATES:
        url = f"{MOVIE_URL}?frmtid={ENGLISH_FMT_ID}&fromdate={day.isoformat()}"
        try:
            r = session.get(url, cookies=COOKIES, timeout=30,
                            headers={"Accept-Language": "en-IN,en;q=0.9"})
        except Exception as e:  # network error
            print(f"{day}: request failed: {e}")
            continue
        if r.status_code != 200 or "Avengers" not in r.text:
            print(f"{day}: bad response (HTTP {r.status_code}, {len(r.text)} bytes)")
            continue
        pages_ok += 1
        all_sessions = extract_sessions(r.text)
        hits = [s for s in all_sessions if matches(s, day)]
        print(f"{day}: {len(all_sessions)} sessions on page, {len(hits)} match")
        for s in hits:
            key = s.get("encSessionId") or f'{s.get("cid")}-{s.get("sid")}'
            if key not in seen:
                seen.add(key)
                new_hits.append((day, s))

    # --- blocked / broken detection
    if pages_ok == 0:
        state["fail_streak"] = state.get("fail_streak", 0) + 1
        if state["fail_streak"] >= BLOCKED_ALERT_AFTER and not state.get("blocked_alert_sent"):
            notify("Ticket monitor can't reach District",
                   f"{state['fail_streak']} runs in a row failed. Check the GitHub Actions log.",
                   priority="default", tags="warning")
            state["blocked_alert_sent"] = True
    else:
        if state.get("blocked_alert_sent"):
            notify("Ticket monitor is working again", "District is reachable again.",
                   priority="low", tags="white_check_mark")
        state["fail_streak"] = 0
        state["blocked_alert_sent"] = False

    # --- alert on new shows
    if new_hits:
        new_hits.sort(key=lambda x: x[1]["showTimeLocal"])
        lines = []
        for day, s in new_hits:
            name = CINEMAS[int(s["cid"])][0]
            fmt = "IV 3D" if "INFINITY" in s["scrnFmt"].upper() else "3D"
            lines.append(f"{day.strftime('%a %d %b')} {s.get('showTimeText', '')} | {name} | {fmt} | "
                         f"{s.get('seatStatus', '')}")
        first_day, first = new_hits[0]
        notify(f"BOOKING OPEN: Avengers Doomsday ({len(new_hits)} new show{'s' if len(new_hits) > 1 else ''})",
               "\n".join(lines[:15]) + ("\n..." if len(lines) > 15 else ""),
               priority="urgent", click=seat_link(first, first_day), tags="rotating_light,tickets")

    state["seen"] = sorted(seen)
    state["last_run"] = datetime.now().isoformat(timespec="seconds")
    save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
