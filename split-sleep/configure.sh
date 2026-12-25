#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/../.."
mkdir -p credentials/garmin raw/wellness raw/json raw/activities processed grafana-state dashboards
if [ ! -f .env ]; then
    printf 'GRAFANA_PORT=32741\nTZ=%s\nSYNC_SECONDS=3600\nLOCAL_UID=%s\nLOCAL_GID=%s\n' "${TZ:-UTC}" "$(id -u)" "$(id -g)" > .env
fi
if [ ! -s credentials/admin ]; then
    openssl rand -hex 24 > credentials/admin
fi
cp garmin-grafana/split-sleep/compose.yaml compose.yaml
TZ="$(sed -n 's/^TZ=//p' .env)" python3 garmin-grafana/split-sleep/boards.py
docker compose config -q
