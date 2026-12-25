# Sleep sessions

Use this stack in place of the stock Compose stack. It runs the upstream daily
collector with a recording adapter and publishes merged sleep episodes to
InfluxDB. The Sleep sessions dashboard sums all episodes ending in the selected
range. The stock Garmin Stats dashboard retains its last-sleep semantics.
Some optional upstream metrics and panels have no corresponding data in this
profile. The collector reads Garmin Connect and never edits the account.

## Setup

Place this checkout at `garmin-grafana` inside a dedicated, private workspace.
Run these commands from the workspace with Docker Compose, Python 3 and OpenSSL.
The first command creates .env if missing. Set TZ to your watch's IANA zone.

```sh
TZ=UTC sh garmin-grafana/split-sleep/configure.sh
docker compose build collector
docker compose run --rm --no-deps collector python -B login.py
docker compose up -d
docker compose logs -f collector
```

Open http://127.0.0.1:32741/d/garmin-sleep/sleep-sessions. Any local user
can view the dashboard. InfluxDB has no published port. To change the port or
poll interval, edit GRAFANA_PORT or SYNC_SECONDS in .env and run
`docker compose up -d`. Re-run configure.sh after changing TZ or updating
the checkout. It regenerates compose.yaml and dashboards. Restart the
collector after changing Python files. Use `docker compose stop` to stop.
If the token expires, stop the collector, repeat login and start it again.

## Design decisions

DECISION: Keep each changed input outside Git. The collector checks today and
yesterday every hour by default. It saves changed wellness ZIPs, activity
downloads and JSON results under raw/ in UTC timestamp directories.
Back up raw/ separately. Keep credentials/ private. Neither directory
belongs in a Git remote. processed/ contains derived sessions by local wake date.

DECISION: Resolve manual edits against FIT by unique start or end, then by
unique overlap exceeding half the shorter interval. Clip stages at the corrected
boundaries. On ambiguity, retain FIT and log a warning. Without a FIT episode,
display the available API record. HRV is the mean of FIT readings in each window.
The timeline distinguishes an inter-session gap from awake time within sleep.

## Verification

Run `docker compose exec collector python -B -m unittest -v`.
To replay sleep and intraday data without calling Garmin, stop the collector and
run `docker compose run --rm collector python -B sync.py --replay`, then
start it again. The replay does not rebuild activity detail or daily summaries.
