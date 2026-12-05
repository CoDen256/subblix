#!/usr/bin/env bash
# Print the Radarr and Sonarr API keys, for pasting into Bazarr's setup.
# Bazarr keeps its own settings in its database, so connecting it to the other
# two is a one-time manual step in its web UI -- this just saves you digging
# the keys out of two config.xml files.
set -euo pipefail
for svc in \
  "Radarr:/var/lib/radarr/.config/Radarr/config.xml:${RADARR_PORT:-7878}" \
  "Sonarr:/var/lib/sonarr/.config/NzbDrone/config.xml:${SONARR_PORT:-8989}"
do
  name="${svc%%:*}"; rest="${svc#*:}"; cfg="${rest%%:*}"; port="${rest##*:}"
  if [ -r "$cfg" ]; then
    key="$(grep -oE "<ApiKey>[^<]+</ApiKey>" "$cfg" | sed 's/<[^>]*>//g')"
    printf '%-7s  host=127.0.0.1  port=%-5s  apikey=%s\n' "$name" "$port" "$key"
  else
    printf '%-7s  (no config yet -- is the service running?)\n' "$name"
  fi
done
