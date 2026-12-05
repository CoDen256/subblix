#!/usr/bin/env bash
# Configure Radarr and Sonarr for organise-only use.
#
# Sets the root folder each one files into, and turns on renaming with a
# naming format Jellyfin can parse. Deliberately configures NO indexers and
# NO download clients -- these are used purely to tidy files you place in the
# inbox yourself.
#
# Idempotent: every step checks for its own result first.
set -euo pipefail
# shellcheck source=/dev/null
. "$(dirname "$0")/arr-lib.sh" 2>/dev/null || . /etc/subblix/arr-lib.sh

MOVIES_DIR="${MOVIES_DIR:?}"
SHOWS_DIR="${SHOWS_DIR:?}"
RADARR_URL="${RADARR_URL:-http://127.0.0.1:7878}"
SONARR_URL="${SONARR_URL:-http://127.0.0.1:8989}"
RADARR_CONFIG="${RADARR_CONFIG:-/var/lib/radarr/.config/Radarr/config.xml}"
SONARR_CONFIG="${SONARR_CONFIG:-/var/lib/sonarr/.config/NzbDrone/config.xml}"

log()  { echo "[provision-arr] $*"; }
warn() { echo "[provision-arr] WARNING: $*" >&2; }

ensure_root_folder() {
  local base="$1" key="$2" path="$3" name="$4"
  if arr_get "$base" "/api/v3/rootfolder" "$key" | jq -e --arg p "$path" 'any(.[]; .path == $p)' >/dev/null 2>&1; then
    log "$name: root folder already set to $path"
  else
    log "$name: adding root folder $path"
    arr_post "$base" "/api/v3/rootfolder" "$key" "{\"path\":\"$path\"}" >/dev/null \
      || warn "$name: could not add root folder"
  fi
}

ensure_naming() {
  local base="$1" key="$2" name="$3" body
  # Renaming is OFF by default, which is the whole point of running these --
  # without it, files keep their original scene names and Jellyfin has to
  # guess from them.
  if [ "$name" = "Radarr" ]; then
    body="$(arr_get "$base" "/api/v3/config/naming" "$key" | jq '
      .renameMovies = true
      | .standardMovieFormat = "{Movie Title} ({Release Year}) {Quality Full}"
      | .movieFolderFormat = "{Movie Title} ({Release Year})"')"
  else
    body="$(arr_get "$base" "/api/v3/config/naming" "$key" | jq '
      .renameEpisodes = true
      | .standardEpisodeFormat = "{Series Title} - S{season:00}E{episode:00} - {Episode Title}"
      | .seriesFolderFormat = "{Series Title}"
      | .seasonFolderFormat = "Season {season:00}"')"
  fi
  if arr_put "$base" "/api/v3/config/naming" "$key" "$body" >/dev/null; then
    log "$name: renaming enabled"
  else
    warn "$name: could not set naming config"
  fi
}

for svc in radarr sonarr; do
  if [ "$svc" = radarr ]; then
    BASE="$RADARR_URL"; CFG="$RADARR_CONFIG"; ROOT="$MOVIES_DIR"; NAME="Radarr"
  else
    BASE="$SONARR_URL"; CFG="$SONARR_CONFIG"; ROOT="$SHOWS_DIR"; NAME="Sonarr"
  fi

  if ! KEY="$(arr_key "$CFG")" || [ -z "$KEY" ]; then
    warn "$NAME: no API key at $CFG yet -- is the service running? Skipping."
    continue
  fi
  arr_wait "$BASE" "$NAME" || { warn "$NAME: not responding, skipping."; continue; }

  ensure_root_folder "$BASE" "$KEY" "$ROOT" "$NAME"
  ensure_naming "$BASE" "$KEY" "$NAME"
done

log "Done."
