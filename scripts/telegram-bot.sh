#!/usr/bin/env bash
# Look at and control the Telegram bot.
#
# The logs include the inbox sorter, since that decides what happens to a film
# after the bot has saved it.
set -euo pipefail

both=(-u telegram-ingest -u inbox-import -o short-iso)

case "${1:-status}" in
  status)
    systemctl --no-pager --lines=0 status telegram-ingest || true
    echo
    journalctl --no-pager -n 15 "${both[@]}"
    echo
    echo "More: telegram-bot help"
    ;;
  logs)
    journalctl --no-pager -n "${2:-100}" "${both[@]}"
    ;;
  follow)
    exec journalctl -f -n 30 "${both[@]}"
    ;;
  errors)
    journalctl --no-pager -n "${2:-50}" -p warning -u telegram-ingest -o short-iso
    ;;
  start|stop|restart)
    # Re-exec as root if needed; wheel is passwordless on this box.
    if [ "$(id -u)" -ne 0 ]; then exec sudo -- "$0" "$@"; fi
    systemctl "$1" telegram-ingest
    echo "Now: $(systemctl is-active telegram-ingest || true)"
    ;;
  *)
    echo "telegram-bot            is it running, and what happened last"
    echo "telegram-bot follow     watch live (Ctrl+C to leave)"
    echo "telegram-bot logs 200   the last 200 lines"
    echo "telegram-bot errors     only the bot's warnings and errors"
    echo "telegram-bot restart    also: start, stop"
    echo "telegram-setup          change the token or the owner"
    ;;
esac
