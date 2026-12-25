import json
import os
from pathlib import Path

src = (
    Path(__file__).resolve().parents[1]
    / "Grafana_Dashboard/Garmin-Grafana-Dashboard.json"
)
dest = Path(__file__).resolve().parents[2] / "dashboards"
dest.mkdir(exist_ok=True)
original = json.loads(src.read_text().replace("${DS_GARMIN_STATS}", "garmin_influxdb"))
original["id"] = None
original["links"] = [
    {"type": "link", "title": "Sleep sessions", "url": "/d/garmin-sleep/sleep-sessions"}
]
(dest / "garmin.json").write_text(json.dumps(original))
ds = {"type": "influxdb", "uid": "garmin_influxdb"}
board = {
    "id": None,
    "uid": "garmin-sleep",
    "title": "Sleep sessions",
    "schemaVersion": 39,
    "timezone": os.environ.get("TZ", "browser"),
    "time": {"from": "now/d-3h", "to": "now"},
    "refresh": "5m",
    "panels": [],
    "links": [
        {
            "type": "link",
            "title": "Garmin Stats",
            "url": "/d/" + original["uid"] + "/garmin-stats",
        }
    ],
}


def panel(title, kind, x, y, w, h, query, opts, defaults, overrides=None, table=False):
    target = {
        "refId": "A",
        "rawQuery": True,
        "query": query,
        "datasource": ds,
        "resultFormat": "table" if table else "time_series",
    }
    p = {
        "id": len(board["panels"]) + 1,
        "type": kind,
        "title": title,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "datasource": ds,
        "targets": [target],
        "options": opts,
        "fieldConfig": {"defaults": defaults, "overrides": overrides or []},
    }
    board["panels"].append(p)
    return p


def color(c):
    return {"mode": "fixed", "fixedColor": c}


for i, (label, field, c) in enumerate(
    [
        ("Time asleep", "asleep", "#65D6BB"),
        ("Deep", "deep", "#9391FF"),
        ("Light", "light", "#65B5FF"),
        ("REM", "rem", "#F1A2CA"),
    ]
):
    panel(
        label,
        "stat",
        i * 6,
        0,
        6,
        4,
        f'SELECT sum("{field}") AS "{label}" FROM "Episodes" WHERE $timeFilter',
        {
            "colorMode": "value",
            "graphMode": "none",
            "textMode": "value",
            "justifyMode": "center",
            "reduceOptions": {"calcs": ["lastNotNull"], "values": False, "fields": ""},
        },
        {"color": color(c), "unit": "dthms", "decimals": 0},
    )

states = [
    ("Deep", "#7166DC"),
    ("Light", "#439AF2"),
    ("REM", "#DA78AB"),
    ("Awake", "#F1AE52"),
    ("Outside sleep", "#394454"),
    ("Unknown", "#737780"),
]
mapping = {
    str(i): {"text": t, "color": c, "index": i} for i, (t, c) in enumerate(states)
}
panel(
    "Sleep stages",
    "state-timeline",
    0,
    4,
    24,
    5,
    'SELECT "stage" AS "Stage" FROM "Stages" WHERE $timeFilter',
    {
        "mergeValues": True,
        "showValue": "never",
        "rowHeight": 0.8,
        "alignValue": "center",
        "legend": {"showLegend": True, "displayMode": "list", "placement": "bottom"},
        "tooltip": {"mode": "single"},
    },
    {
        "displayName": "Sleep",
        "mappings": [{"type": "value", "options": mapping}],
        "color": color("blue"),
        "custom": {"lineWidth": 0, "fillOpacity": 95, "spanNulls": False},
        "thresholds": {
            "mode": "absolute",
            "steps": [
                {"color": c, "value": i or None} for i, (_, c) in enumerate(states)
            ],
        },
    },
)
cols = {
    "bed": "Start",
    "wake": "End",
    "asleep": "Asleep",
    "deep": "Deep",
    "light": "Light",
    "rem": "REM",
    "awake": "Awake",
    "score": "Score",
    "hrv": "HRV",
    "source": "Source",
}
query = (
    "SELECT "
    + ", ".join(f'"{key}" AS "{name}"' for key, name in cols.items())
    + ' FROM "Episodes" WHERE $timeFilter ORDER BY time ASC'
)


def override(name, unit):
    return {
        "matcher": {"id": "byName", "options": name},
        "properties": [{"id": "unit", "value": unit}],
    }


p = panel(
    "Episodes  /  local time",
    "table",
    0,
    9,
    24,
    5,
    query,
    {"showHeader": True, "cellHeight": "sm"},
    {"custom": {"align": "center", "minWidth": 64, "width": 85}},
    [override(k, "dthms") for k in ["Asleep", "Deep", "Light", "REM", "Awake"]]
    + [override("HRV", "ms"), override("Time", "time:DD MMM")],
    True,
)
for i, (label, metric, field, unit, c) in enumerate(
    [
        ("Heart rate", "HeartRateIntraday", "HeartRate", "bpm", "#F38F92"),
        ("Heart rate variability", "SleepHRV", "ms", "ms", "#72CFCA"),
        ("Body Battery", "BodyBatteryIntraday", "BodyBatteryLevel", "none", "#81BFFF"),
        ("Stress", "StressIntraday", "stressLevel", "none", "#EEB66A"),
    ]
):
    panel(
        label,
        "timeseries",
        i % 2 * 12,
        14 + i // 2 * 7,
        12,
        7,
        f'SELECT "{field}" AS "{label}" FROM "{metric}" WHERE $timeFilter AND "{field}" >= 0',
        {"legend": {"showLegend": False}, "tooltip": {"mode": "single"}},
        {
            "unit": unit,
            "color": color(c),
            "displayName": label,
            "custom": {
                "drawStyle": "line",
                "lineWidth": 2,
                "showPoints": "never",
                "fillOpacity": 13,
                "gradientMode": "opacity",
                "spanNulls": False,
                "insertNulls": 610000,
            },
        },
    )
(dest / "sleep.json").write_text(json.dumps(board, indent=2))
