"""Analytics: one click builds a page of the last 30 days and opens it in the browser (2026-11-15).

What it shows: how long Claude worked and on what (from Claude Code's conversation files, monitor/claudelog.py), how
hard the CPU and GPU worked (state/usage, written by monitor/usagelog.py), idle time, and the background jobs the PC
ran (state/history.json: Book Analyzer analyses, library runs, planned jobs). Pick any day to see just that day.

The page is one self-contained file, state/analytics/Khaltron Analytics.html: the data, the chart library (d3, ISC
licence, assets/analytics) and the fonts are all inside it, so it opens offline and nothing is sent anywhere."""

import base64
import csv
import json
import os
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from monitor import claudelog
from monitor.config import HOME, STATE

ASSETS = HOME / "assets"
TEMPLATE = ASSETS / "analytics" / "template.html"
D3 = ASSETS / "analytics" / "d3.v7.9.0.min.js"
OUT = STATE / "analytics" / "Khaltron Analytics.html"


def _csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as file:
        return list(csv.DictReader(file))


def _jobs(since: datetime) -> list[dict]:
    """Finished background jobs from Khaltron's history, newest last."""
    try:
        items = json.loads((STATE / "history.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    jobs = []
    for job in items if isinstance(items, list) else []:
        start, end = job.get("started"), job.get("finished")
        if not start:
            continue
        start = datetime.fromtimestamp(start)
        end = datetime.fromtimestamp(end) if end else start
        if end < since:
            continue
        jobs.append({"name": job.get("name", "?"), "source": job.get("source", ""), "state": job.get("state", ""),
                     "start": start.strftime("%Y-%m-%d %H:%M"), "end": end.strftime("%Y-%m-%d %H:%M"),
                     "minutes": round((end - start).total_seconds() / 60)})
    return sorted(jobs, key=lambda j: j["start"])


def _minutes(since: datetime) -> dict:
    """Khaltron's minute record per day: {date: [[HH:MM, cpu, gpu, ram_gb], ...]}."""
    found = defaultdict(list)
    for path in sorted((STATE / "usage").glob("*.csv")):
        if path.stem < f"{since:%Y-%m-%d}":
            continue
        for row in _csv(path):
            day, clock = row["time"].split(" ")
            num = lambda k: float(row[k]) if row.get(k) else None  # noqa: E731
            ram = num("ram_used_mb")
            found[day].append([clock, num("cpu_avg"), num("gpu_avg"), round(ram / 1024, 1) if ram else None])
    return found


def _font(name: str) -> str:
    path = ASSETS / "fonts" / name
    return base64.b64encode(path.read_bytes()).decode() if path.exists() else ""


def render(data: dict, out: Path) -> Path:
    """Fill the page's template with data (as build() gathers it) and write it to out."""
    page = TEMPLATE.read_text(encoding="utf-8")
    # "</" inside the data would end the <script> early, so it is written as "<\/" (the same text to JavaScript)
    page = page.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    page = page.replace("/*D3*/", D3.read_text(encoding="utf-8"))
    page = page.replace("FONT_ORBITRON", _font("Orbitron[wght].ttf"))
    page = page.replace("FONT_MONO", _font("JetBrainsMono-Regular.ttf"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out


def build(days: int = 30, open_it: bool = True) -> Path:
    """Gather the data, write the page, open it. Returns the page's path."""
    folder = claudelog.build(days)
    since = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)
    data = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "days": days,
        "daily": _csv(folder / "daily.csv"),
        "hourly": _csv(folder / "hourly.csv"),
        "sessions": _csv(folder / "sessions.csv"),
        "projects": _csv(folder / "projects.csv"),
        "jobs": _jobs(since),
        "minutes": _minutes(since),
    }
    render(data, OUT)
    if open_it:
        os.startfile(OUT)  # noqa: S606 - the default browser opens our own file
    return OUT


if __name__ == "__main__":
    print(build())
