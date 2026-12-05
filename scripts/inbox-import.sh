#!/usr/bin/env bash
# Sort whatever is sitting in the inbox into the library.
#
# For each file Radarr/Sonarr can recognise, this adds the film or series to
# their library if it isn't there yet, then imports the file -- which renames
# it and moves it into the correct Jellyfin layout.
#
# Why not just trigger DownloadedMoviesScan? Because that silently ignores
# anything not already in the library, and ignores unmonitored items even when
# they are. Verified against Radarr 6.4: a scan on a folder containing a
# perfectly matchable film did nothing at all until the film was added AND the
# explicit ManualImport command was used. So that's what this does.
set -euo pipefail
# shellcheck source=/dev/null
. "$(dirname "$0")/arr-lib.sh" 2>/dev/null || . /etc/subblix/arr-lib.sh

INBOX="${INBOX:?INBOX not set}"
MOVIES_DIR="${MOVIES_DIR:?}"
SHOWS_DIR="${SHOWS_DIR:?}"
RADARR_URL="${RADARR_URL:-http://127.0.0.1:7878}"
SONARR_URL="${SONARR_URL:-http://127.0.0.1:8989}"
RADARR_CONFIG="${RADARR_CONFIG:-/var/lib/radarr/.config/Radarr/config.xml}"
SONARR_CONFIG="${SONARR_CONFIG:-/var/lib/sonarr/.config/NzbDrone/config.xml}"

log()  { echo "[inbox-import] $*"; }
# For use inside functions that return a value on stdout -- a log line there
# gets captured as the return value. journald records stderr the same way.
logq() { echo "[inbox-import] $*" >&2; }
warn() { echo "[inbox-import] WARNING: $*" >&2; }

# Nothing to do? Say nothing and exit - this runs every few minutes.
shopt -s nullglob
contents=("$INBOX"/*)
[ ${#contents[@]} -gt 0 ] || exit 0

# --- is this an episode or a film? -----------------------------------------
# SxxEyy anywhere in the name means TV. Everything else is treated as a film.
looks_like_episode() {
  printf '%s' "$1" | grep -qiE 's[0-9]{1,2}[ ._-]?e[0-9]{1,3}|[0-9]{1,2}x[0-9]{2}'
}

# Turn a release filename into a search term: "Title Year".
#
# The year is the strongest signal TMDb has, so find it and discard
# everything after -- that removes resolution, codec, channel count, release
# group and edition tags (REMASTERED, Directors Cut, Criterion, UHD, Dual
# Audio) in one step, instead of chasing an endless list of them.
#
# Channel and group markers are stripped FIRST, while separators are still
# dots: "@BM_Links.Borat.2006..." only yields "Borat" if "@BM_Links." goes
# before dots become spaces. Brackets are dropped at the end so a name like
# "Anatomy of a Fall (2023)" doesn't leave a stray paren in the term.
film_term() {
  printf '%s' "$1" \
    | sed -E 's/\.(mkv|mp4|avi|m4v|webm)$//I' \
    | sed -E 's/^\[[^]]*\][._[:space:]]*//' \
    | sed -E 's/^@[^[:space:]]*[[:space:]]+//; s/^@[^.]*\.//' \
    | sed -E 's/[._]+/ /g; s/[[:space:]]+/ /g; s/^ //; s/ $//' \
    | sed -E 's/^(.*[^0-9])((19|20)[0-9]{2})([^0-9].*)?$/\1\2/' \
    | sed -E 's/[][(){}]//g; s/[[:space:]]+/ /g; s/^ //; s/ $//'
}

# --- add a title to a library so its file can be imported ------------------
# Returns the library id for this title, adding it if necessary.
#
# Must handle "already in the library": on a re-run the title is present but
# its file is still stranded (Radarr cannot parse the filename), so a plain
# POST fails with "already been added", we record no id, and the file sits
# there forever. Looking up the existing id first is what makes re-running
# actually fix things.
add_movie() {
  local base="$1" key="$2" root="$3" term="$4" qp found tmdb existing created
  found="$(arr_get "$base" "/api/v3/movie/lookup?term=$(jq -rn --arg v "$term" '$v|@uri')" "$key" \
           | jq -r '[.[] | select(.tmdbId != null)][0] // empty')"
  [ -n "$found" ] || { warn "no match for film: $term"; return 1; }
  tmdb="$(printf '%s' "$found" | jq -r .tmdbId)"

  existing="$(arr_get "$base" "/api/v3/movie" "$key" \
              | jq -r --argjson t "$tmdb" '[.[] | select(.tmdbId == $t)][0].id // empty')"
  if [ -n "$existing" ]; then
    logq "  already in library: $(printf '%s' "$found" | jq -r '.title + " (" + (.year|tostring) + ")"')"
    printf '%s' "$existing"
    return 0
  fi

  qp="$(arr_get "$base" "/api/v3/qualityprofile" "$key" | jq -r '.[0].id')"
  local body
  body="$(jq -n --argjson m "$found" --arg root "$root" --argjson qp "$qp" '{
    tmdbId: $m.tmdbId, title: $m.title, year: $m.year,
    qualityProfileId: $qp, rootFolderPath: $root,
    monitored: false, minimumAvailability: "released",
    addOptions: { searchForMovie: false }
  }')"
  created="$(arr_post "$base" "/api/v3/movie" "$key" "$body" 2>/dev/null)" || return 1
  logq "  added film: $(printf '%s' "$found" | jq -r '.title + " (" + (.year|tostring) + ")"')"
  printf '%s' "$created" | jq -r '.id // empty'
}

add_series() {
  local base="$1" key="$2" root="$3" term="$4" qp found tvdb existing created
  found="$(arr_get "$base" "/api/v3/series/lookup?term=$(jq -rn --arg v "$term" '$v|@uri')" "$key" \
           | jq -r '[.[] | select(.tvdbId != null and .tvdbId > 0)][0] // empty')"
  [ -n "$found" ] || { warn "no match for series: $term"; return 1; }
  tvdb="$(printf '%s' "$found" | jq -r .tvdbId)"

  existing="$(arr_get "$base" "/api/v3/series" "$key" \
              | jq -r --argjson t "$tvdb" '[.[] | select(.tvdbId == $t)][0].id // empty')"
  if [ -n "$existing" ]; then
    logq "  already in library: $(printf '%s' "$found" | jq -r .title)"
    printf '%s' "$existing"
    return 0
  fi

  qp="$(arr_get "$base" "/api/v3/qualityprofile" "$key" | jq -r '.[0].id')"
  local body
  body="$(jq -n --argjson s "$found" --arg root "$root" --argjson qp "$qp" '{
    tvdbId: $s.tvdbId, title: $s.title,
    qualityProfileId: $qp, rootFolderPath: $root,
    monitored: false, seasonFolder: true,
    addOptions: { searchForMissingEpisodes: false }
  }')"
  created="$(arr_post "$base" "/api/v3/series" "$key" "$body" 2>/dev/null)" || return 1
  logq "  added series: $(printf '%s' "$found" | jq -r .title)"
  printf '%s' "$created" | jq -r '.id // empty'
}

# --- import everything the service can now place ---------------------------
# $4 = "quiet-unknown" on the first pass.
#
# A film the service has never seen is always rejected as "Unknown Movie"
# before we add it, so reporting that on the first pass makes every single
# successful import look like a failure -- which is exactly how it read.
# Unknown-title rejections are only worth printing once we have tried and
# failed to add the title.
# $5 = optional file of "path<TAB>id" lines.
#
# Radarr and Sonarr match a file to a title by parsing the FILENAME, which
# fails on releases carrying a channel prefix -- "@MoviezzClub The Game 1997
# ..." stays "Unknown Movie" even after The Game is sitting in the library.
# We looked the title up ourselves to add it, so we already know the answer;
# this feeds that id back in rather than leaving the file stranded.
import_ready() {
  local base="$1" key="$2" kind="$3" mode="${4:-}" overrides="${5:-}" cands payload n
  cands="$(arr_get "$base" "/api/v3/manualimport?folder=$(jq -rn --arg v "$INBOX" '$v|@uri')&filterExistingFiles=false" "$key" 2>/dev/null || echo '[]')"

  # Report anything the service refuses, so real failures aren't silent.
  printf '%s' "$cands" | jq -r --arg mode "$mode" '
    .[]
    | select((.rejections|length) > 0)
    | . as $c
    | [.rejections[].reason] as $reasons
    | select(($mode != "quiet-unknown")
             or ([$reasons[] | select(test("^Unknown "))] | length) == 0)
    | "  SKIPPED " + ($c.path|split("/")|last) + " -- " + ($reasons|join("; "))' || true

  # Build a path->id lookup from anything we added ourselves this run.
  local ovr='{}'
  if [ -n "$overrides" ] && [ -s "$overrides" ]; then
    ovr="$(jq -Rn '[inputs | split("\t") | select(length==2) | {(.[0]): (.[1]|tonumber)}] | add // {}' < "$overrides")"
  fi

  if [ "$kind" = movie ]; then
    payload="$(printf '%s' "$cands" | jq --argjson ovr "$ovr" '[.[]
      | . as $c
      | (($c.movie.id) // $ovr[$c.path]) as $mid
      | select($mid != null)
      # A rejection is fine if it is only "Unknown Movie" and we supplied the id.
      | select((($c.rejections // []) | map(select(.reason | test("^Unknown ") | not)) | length) == 0)
      | {path: $c.path, movieId: $mid, quality: $c.quality, languages: ($c.languages // [])}]')"
  else
    payload="$(printf '%s' "$cands" | jq '[.[] | select(.series != null and (.episodes|length) > 0 and (.rejections|length) == 0)
      | {path: .path, seriesId: .series.id, episodeIds: [.episodes[].id], quality: .quality, languages: (.languages // [])}]')"
  fi

  n="$(printf '%s' "$payload" | jq 'length')"
  [ "$n" -gt 0 ] || return 0
  log "  importing $n file(s)..."
  arr_post "$base" "/api/v3/command" "$key" \
    "$(jq -n --argjson f "$payload" '{name:"ManualImport", files:$f, importMode:"move"}')" >/dev/null \
    || warn "  import command failed"
}

for svc in radarr sonarr; do
  if [ "$svc" = radarr ]; then
    BASE="$RADARR_URL"; CFG="$RADARR_CONFIG"; ROOT="$MOVIES_DIR"; NAME="Radarr"; KIND=movie
  else
    BASE="$SONARR_URL"; CFG="$SONARR_CONFIG"; ROOT="$SHOWS_DIR"; NAME="Sonarr"; KIND=series
  fi
  KEY="$(arr_key "$CFG" || true)"
  [ -n "$KEY" ] || { warn "$NAME: no API key yet, skipping."; continue; }
  curl -fsS -o /dev/null "$BASE/ping" 2>/dev/null || { warn "$NAME: not responding, skipping."; continue; }

  log "$NAME: looking at the inbox..."
  OVERRIDES="$(mktemp)"
  trap 'rm -f "$OVERRIDES"' EXIT

  # First pass: anything already matchable gets imported. Unknown titles are
  # expected here and handled next, so don't report them yet.
  import_ready "$BASE" "$KEY" "$KIND" quiet-unknown

  # Then try to add titles for files that matched nothing, and import those.
  unmatched="$(arr_get "$BASE" "/api/v3/manualimport?folder=$(jq -rn --arg v "$INBOX" '$v|@uri')&filterExistingFiles=false" "$KEY" 2>/dev/null \
    | jq -r --arg k "$KIND" '.[] | select((if $k=="movie" then .movie else .series end) == null) | .path' || true)"

  added=0
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    bn="$(basename "$f")"
    if [ "$KIND" = movie ]; then
      looks_like_episode "$bn" && continue       # leave TV for Sonarr
      term="$(film_term "$bn")"
      newid="$(add_movie "$BASE" "$KEY" "$ROOT" "$term" | tail -n1 | tr -dc '0-9')"
      if [ -n "$newid" ]; then
        added=1
        printf '%s\t%s\n' "$f" "$newid" >> "$OVERRIDES"
      fi
    else
      looks_like_episode "$bn" || continue       # leave films for Radarr
      term="$(printf '%s' "$bn" | sed -E 's/[._]/ /g; s/ ?[sS][0-9]{1,2} ?[eE][0-9]{1,3}.*$//; s/ ?[0-9]{1,2}x[0-9]{2}.*$//')"
      add_series "$BASE" "$KEY" "$ROOT" "$term" >/dev/null && added=1
    fi
  done <<< "$unmatched"

  # Second pass places the files of anything just added. Report everything
  # still unresolved here -- by now an unknown title is a real failure.
  if [ "$added" = 1 ]; then
    import_ready "$BASE" "$KEY" "$KIND" "" "$OVERRIDES"
  fi
done

log "Done."
