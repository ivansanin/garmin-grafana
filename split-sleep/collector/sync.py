import json
import logging
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

import garmin_fetch as fetch
from garminconnect import Garmin, GarminConnectTooManyRequestsError
from sleep import LEVELS, fit_session, reconcile, stamp, summarize, unpack

logger = logging.getLogger(__name__)
os.umask(0o077)
tz = ZoneInfo(os.environ["TZ"])
raw = Path("/raw")
db = fetch.influxdbclient
logging.getLogger("garminconnect").setLevel(logging.CRITICAL)


def store(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(content)
    tmp.replace(path)


def archive(folder, name, content):
    old = max((raw / folder).glob("*/" + name), default=None)
    if old and old.read_bytes() == content:
        return
    store(raw / folder / run / name, content)


class Recorder:
    def __init__(self, client):
        self.client = client

    def __getattr__(self, name):
        method = getattr(self.client, name)
        if not name.startswith(("get_", "download_")):
            return method

        def record(*args, **kwargs):
            result = method(*args, **kwargs)
            if isinstance(result, bytes):
                ext = (
                    "zip"
                    if result.startswith(b"PK")
                    else "fit"
                    if result[8:12] == b".FIT"
                    else "tcx"
                )
                archive("activities", f"{int(args[0])}.{ext}", result)
            else:
                key = str(args[0]) if args else day
                archive("json", f"{key}_{name[4:]}.json", json.dumps(result).encode())
            return result

        return record


def latest(folder, pattern):
    return {p.name: p for p in sorted((raw / folder).glob("*/" + pattern))}


def local(ts):
    return datetime.fromtimestamp(ts, tz)


def publish(date, sessions, hrv):
    sessions.sort(key=lambda s: s["start"])
    points = []

    def add(metric, t, **fields):
        points.append(
            {
                "measurement": metric,
                "time": t,
                "tags": {"wake_day": date, "Device": fetch.GARMIN_DEVICENAME},
                "fields": {k: v for k, v in fields.items() if v is not None},
            }
        )

    for i, s in enumerate(sessions, 1):
        a, b = s["start"], s["end"]
        s.update(summarize(s))
        readings = [v for t, v in hrv.items() if a <= t <= b]
        avg = round(mean(readings), 1) if readings else None
        s["hrv_ms"] = avg
        add(
            "SleepSummary",
            b,
            sleepTimeSeconds=s["asleep"],
            sleepScore=s["score"],
            avgOvernightHrv=avg,
            **{k + "SleepSeconds": s[k] for k in LEVELS},
        )
        add(
            "Episodes",
            b,
            episode=i,
            source=s["source"],
            bed=local(a).strftime("%H:%M:%S"),
            wake=local(b).strftime("%H:%M:%S"),
            score=s["score"],
            hrv=avg,
            **{k: s[k] for k in (*LEVELS, "asleep")},
        )
        for start, end, kind in s["stages"]:
            code = LEVELS.index(kind) if kind in LEVELS else 5
            add("Stages", start, stage=code)
            add(
                "SleepIntraday",
                start,
                SleepStageLevel=float(code),
                SleepStageSeconds=end - start,
            )
        add("Stages", b, stage=4)
    for t, v in hrv.items():
        if any(s["start"] <= t <= s["end"] for s in sessions):
            add("SleepHRV", t, ms=float(v))
    out = Path("/processed") / (date + ".json")
    encoded = json.dumps(sessions, indent=2).encode()
    if out.exists() and out.read_bytes() == encoded:
        counts = list(
            db.query(
                f"""SELECT count("asleep") FROM "Episodes" WHERE "wake_day"='{date}'"""
            ).get_points()
        )
        if counts and counts[0]["count"] == len(sessions):
            return
    for metric in ("SleepSummary", "SleepIntraday", "Episodes", "Stages", "SleepHRV"):
        db.query(f"""DELETE FROM "{metric}" WHERE "wake_day"='{date}'""")
    db.write_points(points, time_precision="s")
    store(out, encoded)
    logger.info(
        "%s: %d sessions, %d seconds asleep",
        date,
        len(sessions),
        sum(s["asleep"] for s in sessions),
    )


def replay(days):
    sessions, hrv = {}, {}
    for filename, path in latest("wellness", "*_fit.zip").items():
        if not any(
            abs((datetime.fromisoformat(filename[:10]).date() - d).days) <= 1
            for d in days
        ):
            continue
        for name, m in unpack(path.read_bytes()):
            if m.get("sleep_level_mesgs"):
                s = fit_session(name, m)
                sessions[s["end"]] = s
            for row in m.get("hrv_value_mesgs", []):
                if row.get("value") is not None:
                    hrv[stamp(row["timestamp"])] = row["value"]
    for d in days:
        date = d.isoformat()
        group = [s for s in sessions.values() if local(s["end"]).date() == d]
        records = latest("json", date + "_sleep_data.json")
        if records:
            reconcile(group, json.loads(next(iter(records.values())).read_text()) or {})
        if group:
            publish(date, group, hrv)


def cached(day):
    def get(name):
        files = latest("json", day + "_" + name + ".json")
        return json.loads(next(iter(files.values())).read_text()) if files else None

    class Cache:
        def __getattr__(self, name):
            return lambda *args: get(name[4:])

    fetch.garmin_obj = Cache()
    for func in (
        fetch.get_intraday_hr,
        fetch.get_intraday_stress,
        fetch.get_intraday_br,
        fetch.get_intraday_steps,
    ):
        points = func(day)
        if points:
            db.write_points(points)


def sync(days):
    global run, day
    run = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    client = Garmin()
    client.login("/tokens")
    proxy = Recorder(client)
    fetch.garmin_obj = proxy
    for d in days:
        day = d.isoformat()
        try:
            data = client.download("/download-service/files/wellness/" + day)
            if not data.startswith(b"PK"):
                raise ValueError("Expected wellness ZIP")
            list(unpack(data))
            archive("wellness", day + "_fit.zip", data)
        except GarminConnectTooManyRequestsError:
            raise
        except Exception as exc:  # noqa: BLE001 - isolate optional upstream failures without logging sensitive payloads
            logger.warning(
                "Wellness archive unavailable for %s: %s", day, type(exc).__name__
            )
        proxy.get_sleep_data(day)
        for method in (
            "get_body_battery_events",
            "get_naps",
            "get_daily_movement",
            "get_spo2_data",
            "get_daily_sleep",
        ):
            try:
                getattr(proxy, method)(day)
            except GarminConnectTooManyRequestsError:
                raise
            except Exception as exc:  # noqa: BLE001 - isolate optional upstream failures without logging sensitive payloads
                logger.warning("%s: %s", method, type(exc).__name__)
        replay([d])
        fetch.daily_fetch_write(day)
    logger.info("Sync complete")


if __name__ == "__main__":
    initial = sorted(
        {datetime.fromisoformat(n[:10]).date() for n in latest("wellness", "*_fit.zip")}
    )
    for d in initial:
        cached(d.isoformat())
    for d in initial:
        replay([d])
    if "--replay" not in sys.argv:
        while True:
            today = datetime.now(tz).date()
            try:
                sync([today, today - timedelta(days=1)])
            except Exception as exc:  # noqa: BLE001 - isolate optional upstream failures without logging sensitive payloads
                logger.error("Sync incomplete: %s", type(exc).__name__)
            time.sleep(int(os.environ["SYNC_SECONDS"]))
