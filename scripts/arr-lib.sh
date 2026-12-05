# Shared helpers for talking to Radarr and Sonarr.
# Sourced, not executed. Both expose the same v3 API shape, so almost
# everything here is parameterised by base URL + api key.

arr_key() {
  # The API key is generated into config.xml on first start.
  local cfg="$1"
  [ -r "$cfg" ] || return 1
  grep -oE "<ApiKey>[^<]+</ApiKey>" "$cfg" 2>/dev/null | sed 's/<[^>]*>//g'
}

# Wait for a service to have written its config.xml AND be answering.
#
# `After=radarr.service` only means "started after", not "ready". On a first
# boot Radarr takes the better part of a minute to generate config.xml, so
# provisioning used to find no API key, skip, and -- being a successful
# oneshot with RemainAfterExit -- never try again. The result was a server
# with no root folders and renaming left off, silently.
arr_ready() {
  local cfg="$1" base="$2" name="$3" key _i
  for _i in $(seq 1 "${ARR_READY_TIMEOUT:-90}"); do
    key="$(arr_key "$cfg" 2>/dev/null || true)"
    if [ -n "$key" ] && curl -fsS -o /dev/null "$base/api/v3/system/status" -H "X-Api-Key: $key" 2>/dev/null; then
      printf '%s' "$key"
      return 0
    fi
    sleep 2
  done
  echo "[$name] not ready after $(( ${ARR_READY_TIMEOUT:-90} * 2 ))s" >&2
  return 1
}

arr_get()  { curl -fsS "$1$2" -H "X-Api-Key: $3"; }
arr_post() { curl -fsS -X POST "$1$2" -H "X-Api-Key: $3" -H "Content-Type: application/json" -d "$4"; }
arr_put()  { curl -fsS -X PUT  "$1$2" -H "X-Api-Key: $3" -H "Content-Type: application/json" -d "$4"; }
