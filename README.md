# Avengers: Doomsday ticket alert (District → phone)

Checks District every ~10 minutes for **English** shows on **22–25 Dec 2026**, starting **9:00 AM–8:00 PM**:

| Cinema | Formats watched |
|---|---|
| PVR Palazzo, Nexus Vijaya Mall | MS Infinity Vision 3D **and** normal 3D |
| INOX Luxe Phoenix Market City | MS Infinity Vision 3D only |

When a new matching show appears you get a loud push notification; tapping it opens the seat-selection page. You pay and book yourself.

## Setup (about 5 minutes)

1. **Phone app.** Install **ntfy** (Play Store / App Store). Tap **+** and subscribe to a topic name only you know, for example `anirudh-avengers-7f3k9q`. Treat it like a password, because anyone who knows the name can read or send to it. In the topic settings, allow urgent alerts to make sound.
2. **GitHub repo.** Create a new **public** repo (public repos get unlimited free Actions minutes). Upload `monitor.py`, `state.json`, `README.md` and the `.github/workflows/ticket-alert.yml` file, keeping that folder path.
3. **Secret.** Repo → Settings → Secrets and variables → Actions → New repository secret: name `NTFY_TOPIC`, value = your topic name.
4. **Test.** Repo → Actions tab → enable workflows if asked → "Avengers ticket alert" → **Run workflow** → tick *Send a test notification* → Run. Your phone should buzz within about a minute. Open the run log. The 22 Dec line should show something like `2026-12-22: 250 sessions on page, 0 match`. If it shows `0 sessions on page` for every date, or `bad response`, District is blocking GitHub's servers.

From then on it runs on its own every ~10 minutes and stops doing anything after 25 Dec. You can delete the repo after that.

## Optional: more exact timing

GitHub's scheduler often runs late (sometimes 10–20 min under load). For a closer 10-minute interval:

1. GitHub → Settings → Developer settings → Fine-grained tokens → new token, only this repo, permission **Actions: Read and write**.
2. On cron-job.org (free), create a job every 10 min:
   - URL: `https://api.github.com/repos/<you>/<repo>/actions/workflows/ticket-alert.yml/dispatches`
   - Method `POST`, body `{"ref":"main"}`
   - Headers `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`

## Alerts you might get

- **BOOKING OPEN** (urgent): new matching shows, with date, time, cinema, format and seat status.
- **Ticket monitor can't reach District**: 3 runs in a row failed (for example blocked or site changed).
- **Ticket monitor is working again**: it recovered.
