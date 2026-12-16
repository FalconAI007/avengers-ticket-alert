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

# Wrapper the scheduler runs; keeps the last ~500 log lines.
cat > "$APP/run.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
cd "$APP"
python ticket_check.py >> log.txt 2>&1
tail -n 500 log.txt > log.tmp && mv log.tmp log.txt
EOF
chmod +x "$APP/run.sh"

echo "== First run (sends a test notification)"
python "$APP/ticket_check.py" --test

echo "== Scheduling a check every 15 minutes (survives reboots)"
termux-job-scheduler --job-id 4242 --script "$APP/run.sh" \
  --period-ms 900000 --persisted true --network any
termux-job-scheduler --pending

echo
echo "Done. Look above: the PVR/District lines should say 'ok'."
echo "Log of later runs: cat ~/avengers/log.txt"
echo "To stop it after 25 Dec: termux-job-scheduler --cancel --job-id 4242"
