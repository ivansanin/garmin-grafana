import io
import logging
import zipfile
from collections import Counter
from datetime import UTC, datetime

from garmin_fit_sdk import Decoder, Stream

LEVELS = ("deep", "light", "rem", "awake")
logger = logging.getLogger(__name__)


def stamp(t):
    return int(t.timestamp())


def unpack(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        for name in archive.namelist():
            if name.lower().endswith(".fit"):
                messages, errors = Decoder(
                    Stream.from_byte_array(bytearray(archive.read(name)))
                ).read()
                if errors:
                    raise ValueError(f"FIT decode failed for {name}")
                yield name, messages


def fit_session(name, messages):
    levels = messages["sleep_level_mesgs"]
    start = stamp(
        next(
            e["timestamp"]
            for e in messages["event_mesgs"]
            if e["event_type"] == "start"
        )
    )
    previous = start
    stages = []
    for item in levels:
        end = stamp(item["timestamp"])
        if end <= previous:
            raise ValueError("Non-monotonic sleep levels")
        stages.append([previous, end, item["sleep_level"]])
        previous = end
    assessment = messages.get("sleep_assessment_mesgs", [{}])[0]
    return {
        "start": start,
        "end": end,
        "stages": stages,
        "source": "FIT",
        "file": name,
        "score": assessment.get("overall_sleep_score"),
    }


def match(sessions, start, end):
    exact = [s for s in sessions if start == s["start"] or end == s["end"]]
    candidates = exact or [
        s
        for s in sessions
        if 2 * (min(end, s["end"]) - max(start, s["start"]))
        > min(end - start, s["end"] - s["start"])
    ]
    return candidates[0] if len(candidates) == 1 else None


def api_session(data):
    dto = data["dailySleepDTO"]
    start, end = [
        dto["sleep" + key + "TimestampGMT"] // 1000 for key in ("Start", "End")
    ]
    stages = []
    for row in data.get("sleepLevels") or []:
        a, b = [
            stamp(datetime.fromisoformat(row[key]).replace(tzinfo=UTC))
            for key in ("startGMT", "endGMT")
        ]
        a, b = max(a, start), min(b, end)
        if b > a:
            code = int(row["activityLevel"])
            stages.append([a, b, LEVELS[code] if 0 <= code < 4 else "unknown"])
    return {
        "start": start,
        "end": end,
        "stages": stages,
        "source": "API",
        "score": ((dto.get("sleepScores") or {}).get("overall") or {}).get("value"),
    }


def reconcile(sessions, data):
    dto = data.get("dailySleepDTO") or {}
    if not dto.get("sleepEndTimestampGMT"):
        return
    edited = dto.get("sleepWindowConfirmationType") == "manually_confirmed"
    api = api_session(data)
    if not sessions:
        logger.warning("No FIT session available, using API only")
        sessions.append(api)
    elif edited:
        target = match(sessions, api["start"], api["end"])
        if target is None or not api["stages"]:
            logger.warning(
                "Cannot match corrected sleep safely for %s, keeping FIT",
                dto.get("calendarDate"),
            )
            return
        target.update(api, source="Manual")


def summarize(session):
    seconds = Counter()
    for a, b, kind in session["stages"]:
        seconds[kind] += b - a
    return dict(
        asleep=sum(seconds[k] for k in LEVELS[:3]), **{k: seconds[k] for k in LEVELS}
    )
