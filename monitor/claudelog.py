"""Claude Work Log: turns Claude Code's conversation files (+ Khaltron's CPU/GPU record, state/usage) into small
CSV tables for the Analytics page and the "Claude Work Log" dashboard. Made 2026-11-14; moved into Khaltron 2026-11-15.

Run:  python -m monitor.claudelog  [--days 30]   (from the job monitor folder; ~/.claude/scripts/work_log.py calls it)
Writes ~/.claude/work-log/{daily,hourly,sessions,projects}.csv. No Claude Code on this PC -> empty tables.

How time is counted (all in local time):
- Claude busy: from each prompt you send until Claude's last step of that turn.
- Engaged: Claude busy + the gaps where you read and typed your next prompt (gaps under 15 minutes).
- Idle: breaks between engaged stretches that last under 2 hours (a longer gap means you were away, not idle).
Several sessions at once are merged, so an hour never holds more than 60 busy minutes ("session minutes" adds
them up instead, so parallel work shows there). Helper agents' own files are skipped: their time is already
inside the parent turn."""

import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from monitor.config import CONFIG

HOME = Path.home()
PROJECTS = HOME / ".claude" / "projects"
OUT = HOME / ".claude" / "work-log"
USAGE = Path(__file__).resolve().parent.parent / "state" / "usage"  # written by monitor/usagelog.py
ENGAGED_GAP = timedelta(minutes=15)
BREAK_MAX = timedelta(hours=2)   # a gap between engaged stretches up to this long is a break (idle); longer = away
WAIT_GAP = timedelta(minutes=10)  # inside a turn, a pause this long = Claude waiting on a background job, not busy

# What each conversation was about: [name, pattern on its title + folder], first match wins; the rest are
# "Questions & other". These defaults suit anyone; put your own projects in config.json as "work_categories".
DEFAULT_CATEGORIES = [
    ("Khaltron 9000", r"khaltron|job[- ]monitor|gaming mode|dev(elopment)? mode"),
    ("Games", r"\bgames?\b|sprite|tower defen[cs]e|godot|unity|phaser"),
    ("Websites", r"website|web ?app|\bhtml\b|\bcss\b|react|frontend"),
    ("Claude setup", r"hook|status ?line|claude\.md|shortcut|hotkey|\.claude|\bskills?\b|plugin"),
    ("Learning", r"course|lesson|learn|explain"),
]
CATEGORIES = [tuple(c) for c in CONFIG.get("work_categories") or DEFAULT_CATEGORIES]


def local(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)


def is_prompt(rec: dict) -> bool:
    if rec.get("type") != "user" or rec.get("isMeta") or rec.get("isSidechain"):
        return False
    content = (rec.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(c, dict) and c.get("type") == "tool_result" for c in content):
            return False
        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    if not isinstance(content, str) or not content.strip():
        return False
    return not content.lstrip().startswith(("<local-command", "<command-message>", "<system-reminder>",
                                             "<task-notification", "Caveat:", "Another Claude session sent a message"))


def prompt_text(rec: dict) -> str:
    content = rec["message"]["content"]
    if isinstance(content, list):
        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    content = re.sub(r"<command-name>(.*?)</command-name>.*", r"\1", content, flags=re.S)
    return re.sub(r"\s+", " ", content).strip()


def categorise(title: str, folder: str) -> str:
    text = f"{title} {folder}".lower()
    for name, pattern in CATEGORIES:
        if re.search(pattern, text):
            return name
    return "Questions & other"


def read_session(path: Path, since: datetime):
    prompts, steps = [], []          # prompt times (+ text), times of every Claude step
    titles = {}
    cwd = ""
    tokens_in = tokens_out = tools = 0
    seen = set()
    with path.open(encoding="utf-8", errors="replace") as file:
        for line in file:
            if '"timestamp"' not in line and "Title" not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            for key in ("customTitle", "aiTitle"):
                if rec.get(key):
                    titles[key] = rec[key]
            if not rec.get("timestamp") or rec.get("isSidechain"):
                continue
            when = local(rec["timestamp"])
            if when < since:
                continue
            cwd = rec.get("cwd") or cwd
            if is_prompt(rec):
                prompts.append((when, prompt_text(rec), cwd))
            elif rec.get("type") in ("assistant", "user"):
                steps.append(when)
                message = rec.get("message") or {}
                if rec.get("type") == "assistant":
                    for c in message.get("content") or []:
                        if isinstance(c, dict) and c.get("type") == "tool_use":
                            tools += 1
                    mid, usage = message.get("id"), message.get("usage") or {}
                    if mid and mid not in seen and usage:
                        seen.add(mid)
                        tokens_out += usage.get("output_tokens", 0) or 0
                        tokens_in += sum(usage.get(k, 0) or 0 for k in
                                         ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    if not prompts:
        return None
    prompts.sort()
    steps.sort()
    turns = []  # (start, end, text)
    for i, (start, text, where) in enumerate(prompts):
        nxt = prompts[i + 1][0] if i + 1 < len(prompts) else datetime.max
        inside = [s for s in steps if start <= s < nxt]
        segments, a, b = [], start, start
        for s in inside:
            if s - b > WAIT_GAP:          # a long silence: Claude was waiting (a background job), not working
                segments.append((a, b))
                a = s
            b = s
        segments.append((a, max(b, a + timedelta(seconds=20))))
        turns.append((start, segments[-1][1], f"{text[:400]} {where}", segments))
    title = titles.get("customTitle") or titles.get("aiTitle") or prompts[0][1][:90]
    folder = cwd.replace(str(HOME), "~") if cwd else path.parent.name
    return {"id": path.stem, "title": title.strip(), "folder": folder, "turns": turns, "tools": tools,
            "tokens_in": tokens_in, "tokens_out": tokens_out}


def merge(intervals):
    out = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def split_minutes(intervals, bucket):
    """Minutes per (date, hour) or per date of merged intervals."""
    found = defaultdict(float)
    for a, b in intervals:
        t = a
        while t < b:
            edge = (t.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
            stop = min(b, edge)
            found[bucket(t)] += (stop - t).total_seconds() / 60
            t = stop
    return found


def machine_load(since: datetime):
    """Hourly averages from Khaltron's minute record: {(date, hour): [cpu, cpu_max, gpu, gpu_max, ram_gb]}."""
    hours = defaultdict(list)
    for path in sorted(USAGE.glob("*.csv")) if USAGE.exists() else []:
        with path.open(encoding="utf-8") as file:
            for row in csv.DictReader(file):
                when = datetime.strptime(row["time"], "%Y-%m-%d %H:%M")
                if when >= since:
                    hours[(when.strftime("%Y-%m-%d"), when.hour)].append(row)
    result = {}
    for key, rows in hours.items():
        def avg(col):
            vals = [float(r[col]) for r in rows if r.get(col)]
            return round(sum(vals) / len(vals), 1) if vals else ""

        def peak(col):
            vals = [float(r[col]) for r in rows if r.get(col)]
            return round(max(vals), 1) if vals else ""
        ram = avg("ram_used_mb")
        result[key] = [avg("cpu_avg"), peak("cpu_max"), avg("gpu_avg"), peak("gpu_max"),
                       round(ram / 1024, 1) if ram != "" else "", len(rows)]
    return result


def build(days: int = 30) -> Path:
    """Write the four tables for the last `days` days; returns their folder."""
    args = argparse.Namespace(days=days)
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    since = today - timedelta(days=args.days - 1)

    sessions = []
    for path in (PROJECTS.glob("*/*.jsonl") if PROJECTS.exists() else []):
        path = Path("\\\\?\\" + str(path))  # Windows long-path prefix: some folder names pass 260 characters
        if datetime.fromtimestamp(path.stat().st_mtime) < since:
            continue
        found = read_session(path, since)
        if found:
            sessions.append(found)

    busy, engaged = [], []
    per_day = defaultdict(lambda: defaultdict(float))
    projects = defaultdict(lambda: defaultdict(float))
    day_sessions = defaultdict(set)
    session_minutes = defaultdict(float)
    for s in sessions:
        s["category"] = categorise(s["title"], s["folder"])
        turns = s["turns"]
        current = s["category"]
        for i, (a, b, said, segs) in enumerate(turns):
            busy.extend(segs)
            engaged.extend(segs)
            nxt = turns[i + 1][0] if i + 1 < len(turns) else None
            if nxt and nxt - b <= ENGAGED_GAP:   # you reading the answer and typing the next prompt
                engaged.append((b, nxt))
            # each prompt is filed under what it talks about (or its folder), else under the session's topic
            # a prompt that names no topic ("ok continue") stays with the topic of the prompt before it
            found = categorise(said, "")
            if found != "Questions & other":
                current = found
            category = current
            day = a.strftime("%Y-%m-%d")
            minutes = sum((y - x).total_seconds() for x, y in segs) / 60
            per_day[day]["prompts"] += 1
            session_minutes[day] += minutes
            day_sessions[day].add(s["id"])
            projects[(day, category)]["busy_min"] += minutes
            projects[(day, category)]["prompts"] += 1
        # tools and tokens go to the day the session was mostly worked on
        main_day = max({t[0].strftime("%Y-%m-%d") for t in turns},
                       key=lambda d: sum(1 for t in turns if t[0].strftime("%Y-%m-%d") == d))
        per_day[main_day]["tool_calls"] += s["tools"]
        per_day[main_day]["tokens_out"] += s["tokens_out"]
        per_day[main_day]["tokens_in"] += s["tokens_in"]

    busy, engaged = merge(busy), merge(engaged)
    by_hour = lambda t: (t.strftime("%Y-%m-%d"), t.hour)  # noqa: E731
    busy_hour, engaged_hour = split_minutes(busy, by_hour), split_minutes(engaged, by_hour)
    idle = defaultdict(float)
    for (a0, b0), (a1, b1) in zip(engaged, engaged[1:]):
        if a1 - b0 <= BREAK_MAX:   # a break: split at midnight like everything else
            for (d, _), v in split_minutes([(b0, a1)], by_hour).items():
                idle[d] += v
    first, last = {}, {}
    for a, b in engaged:
        t = a
        while t < b:
            d = t.strftime("%Y-%m-%d")
            stop = min(b, t.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
            first[d] = min(first.get(d, t), t)
            last[d] = max(last.get(d, stop), stop)
            t = stop
    load = machine_load(since)

    OUT.mkdir(parents=True, exist_ok=True)
    days = [(since + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(args.days)]
    with (OUT / "daily.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "weekday", "sessions", "prompts", "tool_calls", "busy_min", "engaged_min", "idle_min",
                    "session_min", "first_activity", "last_activity", "span_min", "tokens_out", "tokens_in_k",
                    "top_project"])
        for d in days:
            b = sum(v for (dd, _), v in busy_hour.items() if dd == d)
            e = sum(v for (dd, _), v in engaged_hour.items() if dd == d)
            span = (last[d] - first[d]).total_seconds() / 60 if d in first else 0
            tops = sorted(((v["busy_min"], c) for (dd, c), v in projects.items() if dd == d), reverse=True)
            w.writerow([d, datetime.strptime(d, "%Y-%m-%d").strftime("%a"), len(day_sessions[d]),
                        int(per_day[d]["prompts"]), int(per_day[d]["tool_calls"]), round(b), round(e),
                        round(idle[d]), round(session_minutes[d]),
                        first[d].strftime("%H:%M") if d in first else "", (last[d] - timedelta(seconds=1)).strftime("%H:%M") if d in last else "",
                        round(span), int(per_day[d]["tokens_out"]), round(per_day[d]["tokens_in"] / 1000),
                        tops[0][1] if tops else ""])
    with (OUT / "hourly.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "hour", "busy_min", "engaged_min", "cpu_avg", "cpu_peak", "gpu_avg", "gpu_peak",
                    "ram_used_gb", "pc_minutes_logged"])
        for d in days:
            for h in range(24):
                L = load.get((d, h), ["", "", "", "", "", 0])
                w.writerow([d, h, round(busy_hour.get((d, h), 0), 1), round(engaged_hour.get((d, h), 0), 1), *L])
    with (OUT / "sessions.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "start", "end", "title", "project", "folder", "prompts", "busy_min", "tool_calls",
                    "tokens_out"])
        for s in sorted(sessions, key=lambda s: s["turns"][0][0]):
            t = s["turns"]
            w.writerow([t[0][0].strftime("%Y-%m-%d"), t[0][0].strftime("%H:%M"), t[-1][1].strftime("%H:%M"),
                        s["title"][:120], s["category"], s["folder"], len(t),
                        round(sum((y - x).total_seconds() for *_, segs in t for x, y in segs) / 60), s["tools"], s["tokens_out"]])
    with (OUT / "projects.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "project", "busy_min", "prompts"])
        for (d, c), v in sorted(projects.items()):
            w.writerow([d, c, round(v["busy_min"]), int(v["prompts"])])
    print(f"{len(sessions)} sessions, {sum(1 for d in days if d in first)} active days -> {OUT}")
    return OUT


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30)
    build(parser.parse_args().days)
