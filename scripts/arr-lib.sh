# Shared helpers for talking to Radarr and Sonarr.
# Sourced, not executed. Both expose the same v3 API shape, so almost
# everything here is parameterised by base URL + api key.

arr_key() {
  # The API key is generated into config.xml on first start.
  local cfg="$1"
  [ -r "$cfg" ] || return 1
  grep -oE "<ApiKey>[^<]+</ApiKey>" "$cfg" 2>/dev/null | sed 's/<[^>]*>//g'
}

arr_wait() {
  local base="$1" name="$2" i
  for i in $(seq 1 60); do
    curl -fsS -o /dev/null "$base/ping" 2>/dev/null && return 0
    sleep 2
  done
  echo "[$name] did not come up at $base" >&2
  return 1
}

arr_get()  { curl -fsS "$1$2" -H "X-Api-Key: $3"; }
arr_post() { curl -fsS -X POST "$1$2" -H "X-Api-Key: $3" -H "Content-Type: application/json" -d "$4"; }
arr_put()  { curl -fsS -X PUT  "$1$2" -H "X-Api-Key: $3" -H "Content-Type: application/json" -d "$4"; }
