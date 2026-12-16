#!/data/data/com.termux/files/usr/bin/bash
# One-time setup (and update) of the Avengers ticket monitor in Termux.
# Run inside Termux:
#   curl -fsSL https://raw.githubusercontent.com/FalconAI007/avengers-ticket-alert/main/phone/setup.sh -o setup.sh && bash setup.sh
set -e
REPO_RAW="https://raw.githubusercontent.com/FalconAI007/avengers-ticket-alert/main/phone"
APP="$HOME/avengers"

echo "== Installing Python and Termux:API tools"
pkg install -y python termux-api

# Stop an older running checker so the new version takes over.
if [ -f "$APP/daemon.pid" ]; then
  kill "$(cat "$APP/daemon.pid")" 2>/dev/null || true
  rm -f "$APP/daemon.pid"
fi

echo "== Downloading the checker"
mkdir -p "$APP"
curl -fsSL "$REPO_RAW/ticket_check.py" -o "$APP/ticket_check.py"

if [ ! -s "$HOME/.ntfy_topic" ]; then
  printf "Your ntfy topic name (exactly as in the ntfy app): "
  read -r TOPIC < /dev/tty
  printf '%s' "$TOPIC" > "$HOME/.ntfy_topic"
  chmod 600 "$HOME/.ntfy_topic"
fi

# Watchdog the scheduler runs every 15 min (Android's minimum): if the always-on
# checker isn't running (first start, reboot, Android killed it), start it.
# The checker itself checks every 10 min and answers 'status' from ntfy right away.
cat > "$APP/run.sh" <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
cd "$HOME/avengers"
if [ -f daemon.pid ] && grep -q ticket_check "/proc/$(cat daemon.pid)/cmdline" 2>/dev/null; then
  exit 0
fi
termux-wake-lock
exec python ticket_check.py --daemon
EOF
chmod +x "$APP/run.sh"

# 'tickets' command: check right now and show/send the status.
cat > "$PREFIX/bin/tickets" <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
cd "$HOME/avengers" && python ticket_check.py --status
EOF
chmod +x "$PREFIX/bin/tickets"

# 'tickets-stop' command: stop everything (after booking / after 25 Dec).
cat > "$PREFIX/bin/tickets-stop" <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
cd "$HOME/avengers"
termux-job-scheduler --cancel --job-id 4242
if [ -f daemon.pid ]; then kill "$(cat daemon.pid)" 2>/dev/null; rm -f daemon.pid; fi
termux-wake-unlock
echo "Ticket monitor stopped."
EOF
chmod +x "$PREFIX/bin/tickets-stop"

echo "== First run (sends a test notification)"
python "$APP/ticket_check.py" --test

echo "== Scheduling the watchdog (every 15 min, survives reboots) and starting the checker"
termux-job-scheduler --job-id 4242 --script "$APP/run.sh" \
  --period-ms 900000 --persisted true --network any
termux-job-scheduler --job-id 4243 --script "$APP/run.sh" --network any
sleep 10
if [ -f "$APP/daemon.pid" ]; then
  echo "Checker is running (pid $(cat "$APP/daemon.pid"))."
else
  echo "Checker not started yet - the watchdog will start it within 15 minutes."
fi

echo
echo "Done. Look above: the PVR/District lines should say 'ok'."
echo "Status any time: send the message  status  to your topic in the ntfy app,"
echo "or type  tickets  here in Termux."
echo "Log: cat ~/avengers/log.txt"
echo "Stop everything after booking / 25 Dec: tickets-stop"
