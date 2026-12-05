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

FAILED=0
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

# Carry .srt (and friends) along when a video is imported.
#
# OFF by default in both services, which is a quiet data-loss trap here: the
# video gets moved into the library and every subtitle beside it is left
# behind in the inbox. Given the whole point of this server is subtitles,
# that is the wrong default.
ensure_extra_files() {
  local base="$1" key="$2" name="$3" body
  body="$(arr_get "$base" "/api/v3/config/mediamanagement" "$key" | jq '
    .importExtraFiles = true
    | .extraFileExtensions = "srt,ass,ssa,sub,idx"')"
  if arr_put "$base" "/api/v3/config/mediamanagement" "$key" "$body" >/dev/null; then
    log "$name: subtitle sidecars will be imported alongside videos"
  else
    warn "$name: could not enable extra file import"
  fi
}

for svc in radarr sonarr; do
  if [ "$svc" = radarr ]; then
    BASE="$RADARR_URL"; CFG="$RADARR_CONFIG"; ROOT="$MOVIES_DIR"; NAME="Radarr"
  else
    BASE="$SONARR_URL"; CFG="$SONARR_CONFIG"; ROOT="$SHOWS_DIR"; NAME="Sonarr"
  fi

  if ! KEY="$(arr_ready "$CFG" "$BASE" "$NAME")"; then
    warn "$NAME: never became ready. Re-run with: sudo systemctl restart arr-provision"
    FAILED=1
    continue
  fi

  ensure_root_folder "$BASE" "$KEY" "$ROOT" "$NAME"
  ensure_naming "$BASE" "$KEY" "$NAME"
  ensure_extra_files "$BASE" "$KEY" "$NAME"
done

if [ "$FAILED" = 1 ]; then
  # Fail the unit so it is not marked done-forever by RemainAfterExit, and so
  # the problem is visible in `systemctl status` rather than buried in a log.
  echo "[provision-arr] Finished with errors." >&2
  exit 1
fi
log "Done."
