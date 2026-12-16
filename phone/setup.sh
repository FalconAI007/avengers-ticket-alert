#!/data/data/com.termux/files/usr/bin/bash
# One-time setup of the Avengers ticket monitor in Termux.
# Run inside Termux:
#   curl -fsSL https://raw.githubusercontent.com/FalconAI007/avengers-ticket-alert/main/phone/setup.sh -o setup.sh && bash setup.sh
set -e
REPO_RAW="https://raw.githubusercontent.com/FalconAI007/avengers-ticket-alert/main/phone"
APP="$HOME/avengers"

echo "== Installing Python and Termux:API tools"
pkg install -y python termux-api

echo "== Downloading the checker"
mkdir -p "$APP"
curl -fsSL "$REPO_RAW/ticket_check.py" -o "$APP/ticket_check.py"

if [ ! -s "$HOME/.ntfy_topic" ]; then
  printf "Your ntfy topic name (exactly as in the ntfy app): "
  read -r TOPIC < /dev/tty
  printf '%s' "$TOPIC" > "$HOME/.ntfy_topic"
  chmod 600 "$HOME/.ntfy_topic"
fi

# Wrapper the scheduler runs every 15 min (Android's minimum). It checks now and
# again ~7.5 min later, holding a wake lock in between so the phone doesn't sleep
# through the wait -> a check roughly every 7-8 minutes. Keeps the last ~600 log lines.
cat > "$APP/run.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
cd "$APP"
termux-wake-lock
python ticket_check.py >> log.txt 2>&1
sleep 450
python ticket_check.py >> log.txt 2>&1
termux-wake-unlock
tail -n 600 log.txt > log.tmp && mv log.tmp log.txt
EOF
chmod +x "$APP/run.sh"

# 'tickets' command: check right now and show/send the status.
cat > "$PREFIX/bin/tickets" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
cd "$APP" && python ticket_check.py --status 2>&1 | tee -a log.txt
EOF
chmod +x "$PREFIX/bin/tickets"

echo "== First run (sends a test notification)"
python "$APP/ticket_check.py" --test

echo "== Scheduling: job every 15 min, 2 checks per job (survives reboots)"
termux-job-scheduler --job-id 4242 --script "$APP/run.sh" \
  --period-ms 900000 --persisted true --network any
termux-job-scheduler --pending

echo
echo "Done. Look above: the PVR/District lines should say 'ok'."
echo "Status any time: type  tickets  here, or send the message  status  to your topic in the ntfy app."
echo "Log of later runs: cat ~/avengers/log.txt"
echo "To stop it after 25 Dec: termux-job-scheduler --cancel --job-id 4242"
