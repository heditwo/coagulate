#!/usr/bin/env bash
# Starts Coagulate with the lab's server.properties. The lab mounts the same file into both servers
# at /config/server.properties (harness/config/render.py). Without it, server.properties is written
# from itzg/minecraft-server environment names, as before.
set -euo pipefail

# The lab accepts the EULA for both servers (itzg does the same for java-ref with EULA=TRUE).
printf 'eula=true\n' > /data/eula.txt

if [[ -f /config/server.properties ]]; then
  cp /config/server.properties /data/server.properties
  exec /usr/local/bin/coagulate --properties /data/server.properties "$@"
fi

declare -A keys=(
  [SERVER_PORT]=server-port
  [MOTD]=motd
  [MAX_PLAYERS]=max-players
  [ONLINE_MODE]=online-mode
  [ENFORCE_SECURE_PROFILE]=enforce-secure-profile
  [LEVEL_TYPE]=level-type
  [GENERATOR_SETTINGS]=generator-settings
  [SEED]=level-seed
  [GENERATE_STRUCTURES]=generate-structures
  [SPAWN_PROTECTION]=spawn-protection
  [ENABLE_RCON]=enable-rcon
  [RCON_PORT]=rcon.port
  [RCON_PASSWORD]=rcon.password
  [BROADCAST_RCON_TO_OPS]=broadcast-rcon-to-ops
  [BROADCAST_CONSOLE_TO_OPS]=broadcast-console-to-ops
  [PAUSE_WHEN_EMPTY_SECONDS]=pause-when-empty-seconds
  [DIFFICULTY]=difficulty
  [SPAWN_MONSTERS]=spawn-monsters
  [SPAWN_ANIMALS]=spawn-animals
  [SPAWN_NPCS]=spawn-npcs
  [HARDCORE]=hardcore
  [PVP]=pvp
  [VIEW_DISTANCE]=view-distance
  [SIMULATION_DISTANCE]=simulation-distance
  [ENABLE_STATUS]=enable-status
  [ENABLE_QUERY]=enable-query
  [MAX_TICK_TIME]=max-tick-time
)
lowercase=" ONLINE_MODE ENFORCE_SECURE_PROFILE LEVEL_TYPE GENERATE_STRUCTURES ENABLE_RCON BROADCAST_RCON_TO_OPS BROADCAST_CONSOLE_TO_OPS DIFFICULTY SPAWN_MONSTERS SPAWN_ANIMALS SPAWN_NPCS HARDCORE PVP ENABLE_STATUS ENABLE_QUERY "

if [[ -n "${RCON_PASSWORD_FILE:-}" ]]; then
  RCON_PASSWORD="$(<"$RCON_PASSWORD_FILE")"
  export RCON_PASSWORD
fi
if [[ -n "${LEVEL_TYPE:-}" && "$LEVEL_TYPE" != *:* ]]; then
  LEVEL_TYPE="minecraft:${LEVEL_TYPE,,}"
fi

# Java properties escaping for a value: backslash, line breaks, and a leading space.
escape() {
  local v="${1//\\/\\\\}"
  v="${v//$'\n'/\\n}"
  v="${v//$'\r'/\\r}"
  [[ "$v" == " "* ]] && v="\\$v"
  printf '%s' "$v"
}

properties="${COAGULATE_PROPERTIES:-/data/server.properties}"
{
  printf '#Minecraft server properties\n'
  for name in $(printf '%s\n' "${!keys[@]}" | sort); do
    [[ -v $name ]] || continue
    value="${!name}"
    [[ "$lowercase" == *" $name "* ]] && value="${value,,}"
    printf '%s=%s\n' "${keys[$name]}" "$(escape "$value")"
  done
} > "$properties"
chmod 600 "$properties"

exec /usr/local/bin/coagulate --properties "$properties" "$@"
