"""
Avengers: Doomsday ticket alert - phone (Termux) version.

Checks PVR's own API and District for English shows on 22-25 Dec 2026,
start time 09:00-20:00:
  PVR Palazzo (Nexus Vijaya Mall)  -> MS Infinity Vision 3D and normal 3D
  INOX Luxe Phoenix Market City    -> MS Infinity Vision 3D only
New matches are pushed to ntfy.sh. Uses only the Python standard library.

  python ticket_check.py           normal run (Termux job runs this every ~15 min)
  python ticket_check.py --test    also send a test notification
  python ticket_check.py --dates 2026-12-19,2026-12-20 --dry   check other dates, no alerts/state
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path

try:
    import fcntl          # Termux/Linux
except ImportError:       # Windows (testing only)
    fcntl = None

DATES = ["2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25"]
EARLIEST, LATEST = 9 * 60, 20 * 60
BLOCKED_ALERT_AFTER = 3
CHECK_EVERY_MIN = 10       # daemon mode
STATUS_EVERY_MIN = 60      # quiet "still running" summary this often

HOME = Path.home()
DIR = Path(__file__).resolve().parent
STATE_FILE = DIR / "state.json"
TOPIC_FILE = HOME / ".ntfy_topic"
LOG_FILE = DIR / "log.txt"
PID_FILE = DIR / "daemon.pid"
SINCE_FILE = DIR / "ntfy_since.txt"
UA = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Mobile Safari/537.36")

WANT = {
    "palazzo": ("PVR Palazzo", {"IV3D", "3D"}),
    "phoenix": ("INOX Luxe Phoenix", {"IV3D"}),
}
PVR_THEATRES = {"388": "palazzo", "320": "phoenix"}
DISTRICT_CINEMAS = {"1022274": "palazzo", "1020779": "phoenix"}

PVR_URL = "https://api3.pvrcinemas.com/api/v1/booking/content/msessions"
PVR_PAGE = "https://www.pvrcinemas.com/moviesessions/Chennai/AVENGERS-DOOMSDAY/35312"
DISTRICT_MOVIE = "https://www.district.in/movies/avengers-doomsday-movie-tickets-in-chennai-MV176735"
DISTRICT_ENGLISH = "Mm5dpqTqJz"
DISTRICT_COOKIES = "; ".join([
    "location=%7B%22id%22%3A7%2C%22title%22%3A%22Kannappar%20Thidal%22%2C%22subtitle%22%3A%22Park%20Town%2C%20Tiruvallur%22"
    "%2C%22lat%22%3A13.0895%2C%22long%22%3A80.2739%2C%22cityId%22%3A7%2C%22cityName%22%3A%22Chennai%22%2C%22pCityId"
    "%22%3A%2234%22%2C%22pCityKey%22%3A%22chennai%22%2C%22pCityName%22%3A%22Chennai%22%2C%22pStateKey%22%3A%22tamil-nadu"
    "%22%2C%22pStateName%22%3A%22Tamil%20Nadu%22%2C%22placeType%22%3A%22GOOGLE_PLACE%22%2C%22placeId%22%3A%22ChIJP9uxJPllUjoRijFWljyUQfU"
    "%22%2C%22countryId%22%3A%221%22%2C%22subzoneId%22%3A%226008%22%2C%22zoneId%22%3A%226400%22%7D",
    "userLocation=eyJsb2NhdGlvbl9kYXRhIjp7Imdwc19sYXQiOjEzLjA4OTUsImdwc19sbmciOjgwLjI3MzksInVzZXJfbGF0IjoxMy4wODk1LCJ1c2VyX2xuZyI6ODAu"
    "MjczOSwiY2l0eV9pZCI6NywiY2l0eV9uYW1lIjoiQ2hlbm5haSIsImNvdW50cnlfaWQiOiIxIiwiel9zdWJ6b25lX2lkIjoiNjAwOCIsInpfem9uZV9p"
    "ZCI6IjY0MDAiLCJwX2NpdHlfaWQiOiIzNCIsInBfY2l0eV9rZXkiOiJjaGVubmFpIiwicG9pX2lkIjowLCJpc19sb2NhdGlvbl91bnN1cHBvcnRlZCI6"
    "ZmFsc2V9LCJhdmFpbGFibGVfdGFicyI6WyJkaW5pbmciLCJtb3ZpZXMiLCJldmVudHMiLCJzaG9wcGluZyIsImF0dHJhY3Rpb24iLCJwbGF5Il19",
    "x-user-lat=13.089500", "x-user-lng=80.273900", "x-gps-lat=13.089500", "x-gps-lng=80.273900",
    f"{DISTRICT_ENGLISH}=true",
])


# ------------------------------------------------------------------ helpers --
def http(url, data=None, headers=None, timeout=30):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def fmt_key(raw):
    f = (raw or "").upper()
    if "3D" not in f:
        return None
    if "INFINITY" in f:
        return "IV3D"
    return "3D" if f.replace(" ", "") == "3D" else None


def mins_12h(t):
    m = re.search(r"(\d{1,2}):(\d{2})\s*([AP]M)", t or "", re.I)
    if not m:
        return None
    h = int(m.group(1)) % 12 + (12 if m.group(3).upper() == "PM" else 0)
    return h * 60 + int(m.group(2))


def hhmm(mins):
    h, m = divmod(mins, 60)
    return f"{(h + 11) % 12 + 1}:{m:02d} {'PM' if h >= 12 else 'AM'}"


def wanted(cinema, fmt, lang, mins):
    return (cinema is not None and fmt in WANT[cinema][1]
            and (lang or "").strip().lower() == "english"
            and mins is not None and EARLIEST <= mins <= LATEST)


# ---------------------------------------------------------------------- PVR --
def check_pvr(day):
    body = json.dumps({
        "city": "Chennai", "mid": "35312", "experience": "ALL", "specialTag": "ALL",
        "lat": "13.0895", "lng": "80.2739", "lang": "ALL", "format": "ALL", "dated": day,
        "time": "08:00-24:00", "cinetype": "ALL", "hc": "ALL", "adFree": False, "bbt": False,
    }).encode()
    status, text = http(PVR_URL, data=body, headers={
        "Content-Type": "application/json", "Accept": "application/json, text/plain, */*",
        "Authorization": "Bearer ", "chain": "PVR", "city": "Chennai", "appVersion": "1.0",
        "platform": "WEBSITE", "country": "INDIA",
        "Origin": "https://www.pvrcinemas.com", "Referer": "https://www.pvrcinemas.com/",
    })
    try:
        d = json.loads(text)
    except ValueError:
        return False, f"HTTP {status}, not JSON ({len(text)} bytes)", []
    hits, total = [], 0
    for c in (d.get("output") or {}).get("movieCinemaSessions") or []:
        for e in c.get("experienceSessions") or []:
            for s in e.get("shows") or []:
                total += 1
                cinema = PVR_THEATRES.get(str(s.get("theatreId")))
                fmt = fmt_key(s.get("filmFormat") or s.get("movieFormat"))
                mins = mins_12h(s.get("showTime"))
                if s.get("showDate") == day and wanted(cinema, fmt, s.get("language"), mins):
                    hits.append(dict(cinema=cinema, day=day, mins=mins, fmt=fmt,
                                     status=s.get("statusTxt") or "", src="PVR", link=PVR_PAGE))
    return True, f"{d.get('msg', '?')}; {total} shows", hits


# ----------------------------------------------------------------- District --
SID_RE = re.compile(r'\{"sid":\s*"')


def check_district(day):
    status, html = http(f"{DISTRICT_MOVIE}?frmtid={DISTRICT_ENGLISH}&fromdate={day}", headers={
        "Accept": "text/html,application/xhtml+xml", "Accept-Language": "en-IN,en;q=0.9",
        "Cookie": DISTRICT_COOKIES,
    })
    if status != 200 or "Avengers" not in html:
        return False, f"HTTP {status}, {len(html)} bytes", []
    if not SID_RE.search(html) and '\\"sid\\"' in html:
        html = html.replace('\\"', '"')
    dec, sessions = json.JSONDecoder(), {}
    for mt in SID_RE.finditer(html):
        try:
            o, _ = dec.raw_decode(html, mt.start())
        except ValueError:
            continue
        sessions[o.get("encSessionId") or f'{o.get("cid")}-{o.get("sid")}'] = o
    hits = []
    for s in sessions.values():
        cinema = DISTRICT_CINEMAS.get(str(s.get("cid")))
        fmt = fmt_key(s.get("scrnFmt"))
        t = re.search(r"T(\d{2}):(\d{2})", s.get("showTimeLocal") or "")
        mins = int(t.group(1)) * 60 + int(t.group(2)) if t else None
        if s.get("showDate") == day and wanted(cinema, fmt, s.get("lang"), mins):
            enc = s.get("encSessionId")
            link = (f"https://www.district.in/movies/seat-layout/{DISTRICT_ENGLISH}?encsessionid="
                    f"{urllib.parse.quote(enc)}&fromdate={day}&freeseating=false&fromsessions=true"
                    f"&type=MOVIES&contentid=176735") if enc else \
                f"{DISTRICT_MOVIE}?frmtid={DISTRICT_ENGLISH}&fromdate={day}"
            hits.append(dict(cinema=cinema, day=day, mins=mins, fmt=fmt,
                             status=s.get("seatStatus") or "", src="District", link=link))
    return True, f"{len(sessions)} sessions on page", hits


# --------------------------------------------------------------------- core --
def topic():
    return TOPIC_FILE.read_text().strip() if TOPIC_FILE.exists() else ""


def notify(title, message, priority="high", click=None, tags="tickets"):
    print(f"[notify] {title}\n{message}")
    t = topic()
    if not t:
        print("no ntfy topic in ~/.ntfy_topic - skipping push")
        return
    headers = {"Title": title, "Priority": priority, "Tags": tags}
    if click:
        headers["Click"] = click
    http(f"https://ntfy.sh/{t}", data=message.encode("utf-8"), headers=headers, timeout=20)


class _AppendLog:
    """stdout replacement for the daemon: appends to log.txt (safe to trim)."""
    def write(self, s):
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(s)

    def flush(self):
        pass


def trim_log():
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 300_000:
            lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-1500:]
            LOG_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


class _Lock:
    """Stops the daemon and the 'tickets' command from writing state at the same time."""
    def __enter__(self):
        self.f = open(DIR / ".lock", "w")
        if fcntl:
            fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *exc):
        if fcntl:
            fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def run_check(dates=None, dry=False, asked=False):
    print(datetime.now().strftime("== %Y-%m-%d %H:%M:%S") + (" (status requested)" if asked else ""))
    dates = dates or DATES
    if dates is DATES and date.today().isoformat() > DATES[-1]:
        print("All target dates have passed - nothing to do.")
        return

    reachable, hits, day_notes = {"PVR": False, "District": False}, {}, {}
    for day in dates:
        for src, fn in (("PVR", check_pvr), ("District", check_district)):
            try:
                ok, note, found = fn(day)
            except Exception as e:  # network error etc.
                ok, note, found = False, f"error {e}", []
            print(f"{src} {day}: {'ok' if ok else 'FAIL'} - {note}, {len(found)} match")
            reachable[src] |= ok
            if not ok:
                short = "FAILED"
            elif src == "PVR":
                short = f"{len(found)} yours" if "Record found" in note else "not open yet"
            else:
                short = f"{note.split()[0]} shows, {len(found)} yours"
            day_notes.setdefault(day, []).append(f"{src} {short}")
            for h in found:
                key = f"{h['cinema']}|{h['day']}|{h['mins']}|{h['fmt']}"
                if key not in hits or h["src"] == "District":   # prefer District's seat link
                    hits[key] = h

    if dry:
        for h in sorted(hits.values(), key=lambda h: (h["day"], h["mins"])):
            print(f"  match: {h['day']} {hhmm(h['mins'])} {WANT[h['cinema']][0]} {h['fmt']} {h['status']}")
        return

    with _Lock():
        state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else \
            {"seen": [], "fail_streak": 0, "blocked_sent": False}
        seen = set(state["seen"])

        if not any(reachable.values()):
            state["fail_streak"] += 1
            if state["fail_streak"] >= BLOCKED_ALERT_AFTER and not state["blocked_sent"]:
                notify("Ticket monitor can't reach PVR or District",
                       f"{state['fail_streak']} checks in a row failed. Is the phone online?",
                       priority="default", tags="warning")
                state["blocked_sent"] = True
        else:
            if state["blocked_sent"]:
                notify("Ticket monitor is working again", "Sources reachable again.",
                       priority="low", tags="white_check_mark")
            state["fail_streak"], state["blocked_sent"] = 0, False

        fresh = [h for k, h in hits.items() if k not in seen]
        seen.update(hits)
        if fresh:
            fresh.sort(key=lambda h: (h["day"], h["mins"]))
            lines = [f"{datetime.fromisoformat(h['day']).strftime('%a %d %b')} {hhmm(h['mins'])} | "
                     f"{WANT[h['cinema']][0]} | {'IV 3D' if h['fmt'] == 'IV3D' else '3D'} | {h['status']}"
                     for h in fresh]
            notify(f"BOOKING OPEN: Avengers Doomsday ({len(fresh)} new show{'s' if len(fresh) > 1 else ''})",
                   "\n".join(lines[:15]) + ("\n..." if len(lines) > 15 else ""),
                   priority="urgent", click=fresh[0]["link"], tags="rotating_light,tickets")

        # --- hourly status (or on request)
        now = datetime.now()
        state["checks"] = state.get("checks", 0) + 1
        state["failed_checks"] = state.get("failed_checks", 0) + (0 if all(reachable.values()) else 1)
        last = state.get("last_status")
        if asked or not last or (now - datetime.fromisoformat(last)).total_seconds() >= (STATUS_EVERY_MIN - 5) * 60:
            n_found = len(seen)
            title = (f"Ticket monitor: {n_found} matching show{'s' if n_found != 1 else ''} found so far"
                     if n_found else "Ticket monitor OK - no matching shows yet")
            if state["failed_checks"]:
                title = f"Ticket monitor: {state['failed_checks']} of {state['checks']} checks had errors"
            body = [f"{state['checks']} checks since last status, latest {now.strftime('%I:%M %p').lstrip('0')}"]
            body += [f"{datetime.fromisoformat(d).strftime('%d %b')}: " + " | ".join(v) for d, v in day_notes.items()]
            notify(title, "\n".join(body), priority="default" if asked else "low",
                   tags="information_source", click=PVR_PAGE)
            state["last_status"] = now.isoformat(timespec="seconds")
            state["checks"], state["failed_checks"] = 0, 0

        state["seen"] = sorted(seen)
        state["last_run"] = now.isoformat(timespec="seconds")
        STATE_FILE.write_text(json.dumps(state, indent=1) + "\n")


def is_status_request(ev):
    return (ev.get("event") == "message" and not ev.get("title")
            and (ev.get("message") or "").strip().lower() in ("status", "status?", "?"))


def daemon(dates=None, interval=CHECK_EVERY_MIN * 60):
    """Always-on mode: check every 10 min and answer 'status' messages from ntfy immediately."""
    sys.stdout = sys.stderr = _AppendLog()
    PID_FILE.write_text(str(os.getpid()))
    print(datetime.now().strftime("== %Y-%m-%d %H:%M:%S daemon started"))
    t = topic()
    since = SINCE_FILE.read_text().strip() if SINCE_FILE.exists() else str(int(time.time()))
    next_check = time.monotonic()

    def maybe_check():
        nonlocal next_check
        if time.monotonic() >= next_check:
            next_check = time.monotonic() + interval
            run_check(dates)
            trim_log()
            if not dates and date.today().isoformat() > DATES[-1]:
                print("All dates passed - daemon exiting.")
                subprocess.run(["termux-wake-unlock"], check=False)
                sys.exit(0)

    while True:
        maybe_check()
        if not t:
            time.sleep(30)
            continue
        try:
            req = urllib.request.Request(f"https://ntfy.sh/{t}/json?since={since}", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=100) as stream:   # ntfy sends a keepalive every ~45 s
                for raw in stream:
                    try:
                        ev = json.loads(raw)
                    except ValueError:
                        continue
                    if ev.get("event") == "message":
                        since = ev["id"]
                        SINCE_FILE.write_text(since)
                        if is_status_request(ev):
                            run_check(dates, asked=True)
                    maybe_check()
        except Exception as e:
            print(f"ntfy stream dropped ({e}); reconnecting")
            time.sleep(15)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true", help="send a test notification")
    ap.add_argument("--dry", action="store_true", help="no alerts, no state changes")
    ap.add_argument("--status", action="store_true", help="check now and send a status notification")
    ap.add_argument("--daemon", action="store_true", help="run forever: check every 10 min, answer 'status' instantly")
    ap.add_argument("--dates", help="comma-separated dates to check instead of 22-25 Dec")
    ap.add_argument("--interval", type=int, default=CHECK_EVERY_MIN * 60, help=argparse.SUPPRESS)
    a = ap.parse_args()
    dates = a.dates.split(",") if a.dates else None

    if a.daemon:
        daemon(dates, a.interval)
        return 0
    if a.test:
        notify("Test: phone ticket monitor is set up",
               "If you see this, alerts work. Real alerts will look like this.",
               priority="urgent", click=PVR_PAGE, tags="tada")
    run_check(dates, dry=a.dry, asked=a.status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
