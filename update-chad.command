#!/bin/bash
# Double-click this on the Mac to update Chad: it gets the latest code from
# GitHub, sends your commits there, then logs in to the Pi, pulls them and restarts Chad.
# (Type your Pi password if it asks. Nothing shows while you type it.)

PI="ephemera@chad.local"
cd "$(dirname "$0")" || exit 1

echo "== Getting the latest code from GitHub =="
git pull --no-rebase --no-edit || echo "(Couldn't pull. Read the message above.)"

echo
echo "== Sending your Mac changes to GitHub =="
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Note: you have changes that aren't committed yet. They won't go to Chad:"
  git status --short --untracked-files=no
fi
git push || echo "(Couldn't push. Carrying on with what's already on GitHub.)"

echo
echo "== Updating Chad on the Pi =="
ssh -t "$PI" '
  cd ~/chad &&
  git pull --no-rebase --no-edit &&
  echo "Checking Python packages and tools..." &&
  .venv/bin/pip install -q -r requirements.txt &&
  { command -v ffmpeg >/dev/null || sudo apt-get install -y -q ffmpeg; } &&
  sudo systemctl restart chad &&
  echo "Restarted. Waiting for him to start up..." &&
  sleep 15 &&
  journalctl -u chad -n 12 --no-pager
'
if [ $? -eq 0 ]; then
  echo
  echo "Done! Chad is updated. Listen for the chime."
else
  echo
  echo "Something went wrong. Read the messages above."
fi

echo
read -r -p "Press Return to close this window."
