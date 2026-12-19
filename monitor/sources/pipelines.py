"""Art and pipelines ("show all the jobs and batches in the art studio and pipelines ... also
the 3D ... updates every 5 minutes, a very light monitoring job"). Read-only: it only looks at files the
pipelines already write, plus one look for running Blender / pipeline processes. Called from collect.py in a
thread of its own, at most every `pipelines_refresh_seconds` (300); the window shows the last reading meanwhile.

What config.json "pipelines" can name (each part is optional; nothing named = nothing shown):
    {"game_studio": "C:/.../game-studio",                     the studio: requests/{queue,done,failed,cancelled}
     "models_3d": [{"name": "My game", "root": "C:/games/my-game"}],          public/units + logs/3d-builds.log
     "dubbing": ["C:/videos/my-course"]}                      course.json + lectures/*/dubbed.mp4 + output/
"""

import json
import os
import time
from datetime import datetime
from pathlib import Path

import psutil

from ..model import DONE, FAILED, RUNNING, STOPPED, WAITING, Job

KEEP_DONE = 60          # finished rows kept per pipeline (newest first)
STALE_STATUS = 15 * 60  # a studio status.json older than this = the runner is not drawing now

_results: dict[str, tuple[float, dict]] = {}  # studio result file -> (mtime, summary): finished results never change


def _stamp(text) -> float | None:
    try:
        return datetime.fromisoformat(str(text)).timestamp()
    except (TypeError, ValueError):
        return None


def _json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# --- Game Studio --------------------------------------------------------------------------------------------
def _result(path: Path) -> dict:
    """A finished request's summary (pictures, how many flagged), cached by file time: they're up to 1 MB each."""
    mtime = path.stat().st_mtime
    cached = _results.get(str(path))
    if cached and cached[0] == mtime:
        return cached[1]
    r = _json(path, {}) or {}
    pics = r.get("pictures") or []
    flagged = sum(1 for p in pics if p.get("status") != "ok")
    models = sorted({p.get("model_label") or p.get("model", "") for p in pics} - {""})
    summary = {"title": r.get("title") or path.stem, "project": r.get("project", ""), "finished": _stamp(r.get("finished")),
               "pictures": len(pics), "flagged": flagged, "models": models}
    _results[str(path)] = (mtime, summary)
    return summary


def _subject(name: str) -> str:
    """'ref-b-rats-burrow-3' -> 'rats-burrow': the thing drawn, without the look number and the batch prefix."""
    base = name.rsplit("-", 1)[0] if name.rsplit("-", 1)[-1].isdigit() else name
    for prefix in ("ref-lore-", "ref-b-", "ref-ww-", "ref-"):
        if base.startswith(prefix):
            return base[len(prefix):]
    return base


def _left(root: Path, request: dict, current: str) -> list[tuple[str, int, int]]:
    """(subject, pictures not drawn yet, pictures in all) for a queued request: a picture counts as drawn once its
    file is in the project's raw or processed folder. The one being drawn now still counts as left."""
    items = [i.get("name") for i in request.get("items") or [] if i.get("name")]
    proj = _json(root / "projects" / f"{request.get('project', '')}.json", {}) or {}
    if not items or not proj.get("root"):
        return []
    base = Path(proj["root"])
    have: set[str] = set()
    for key, default in (("raw", "art-incoming/raw"), ("processed", "art-incoming/processed")):
        folder = base / proj.get(key, default)
        if folder.is_dir():
            have |= {f.name.split("__")[0] for f in os.scandir(folder) if f.name.endswith(".png")}
    now = current.split("__")[0]
    groups: dict[str, list[int]] = {}
    for name in items:
        g = groups.setdefault(_subject(name), [0, 0])
        g[1] += 1
        if name not in have or name == now:
            g[0] += 1
    return [(s, left, total) for s, (left, total) in groups.items() if left]


def studio(root: Path) -> list[Job]:
    req = root / "requests"
    rows: list[Job] = []
    status = _json(root / "status.json", {}) or {}
    fresh = time.time() - (_stamp(status.get("updated")) or 0) < STALE_STATUS
    queue = sorted(p for p in (req / "queue").glob("*.json"))
    for i, path in enumerate(queue):
        r = _json(path, {}) or {}
        rid = path.stem
        title = r.get("title") or rid
        busy = i == 0 and status.get("request") == rid
        if busy and fresh:
            state = str(status.get("state", ""))
            n, total = status.get("done"), status.get("total")
            frac = None
            if state.startswith("drawing ") and "/" in state:  # "drawing 222/280"
                a, b = state.split()[1].split("/")
                frac = int(a) / max(1, int(b))
            elif total:
                frac = (n or 0) / total
            rows.append(Job(id=f"studio:{rid}", name=title, source="Game Studio", state=RUNNING,
                            step=f"{state} · {status.get('model', '')} · now {status.get('current', '')}",
                            progress=frac, started=_stamp(rid[:15].replace("-", "T", 1)) if rid[:8].isdigit() else None,
                            folder=str(root), ref={"project": r.get("project", "")}))
        else:
            n = len(r.get("items") or [])
            why = ("the runner is not running (start run-studio.bat)" if busy or not fresh else "queued in the studio")
            rows.append(Job(id=f"studio:{rid}", name=title, source="Game Studio",
                            state=STOPPED if busy else WAITING, step=f"{why} · {n} pictures" if n else why,
                            folder=str(root), ref={"project": r.get("project", "")}))
        # what is still queued inside this batch, one row per subject ("rats-burrow: 7 of 10 left")
        for subject, left, total in _left(root, r, status.get("current", "") if busy else ""):
            rows.append(Job(id=f"studio:{rid}:{subject}", name=f"  {subject}", source="Game Studio", state=WAITING,
                            step=f"{left} of {total} pictures still to draw · in \"{title}\"", folder=str(root),
                            ref={"project": r.get("project", "")}))
    done = []
    for path in (req / "done").glob("*.result.json"):
        s = _result(path)
        bad = f", {s['flagged']} flagged" if s["flagged"] else ""
        done.append(Job(id=f"studio:{path.name}", name=s["title"], source="Game Studio", state=DONE,
                        step=f"{s['pictures']} pictures{bad} · {', '.join(s['models'])} · {s['project']}",
                        finished=s["finished"] or path.stat().st_mtime, folder=str(req / "done")))
    for path in (req / "failed").glob("*.json"):
        r = _json(path, {}) or {}
        done.append(Job(id=f"studio:f:{path.name}", name=r.get("title") or path.stem, source="Game Studio",
                        state=FAILED, step="could not run: see the studio's logs folder",
                        finished=path.stat().st_mtime, folder=str(root / "logs")))
    for path in (req / "cancelled").glob("*.json"):
        r = _json(path, {}) or {}
        done.append(Job(id=f"studio:c:{path.name}", name=r.get("title") or path.stem, source="Game Studio",
                        state=STOPPED, step="cancelled", finished=path.stat().st_mtime))
    done.sort(key=lambda j: j.finished or 0, reverse=True)
    return rows + done[:KEEP_DONE]


# --- 3D models (Blender) ------------------------------------------------------------------------------------
def _running(word: str) -> list[tuple[psutil.Process, str]]:
    """Processes whose name contains `word`, with their command lines (only those few are asked)."""
    found = []
    for p in psutil.process_iter(["name"]):
        if word in (p.info.get("name") or "").lower():
            try:
                found.append((p, " ".join(p.cmdline())))
            except (psutil.Error, OSError):
                pass
    return found


def models_3d(name: str, root: Path, blenders) -> list[Job]:
    rows: list[Job] = []
    for proc, cmd in blenders:
        if str(root).replace("\\", "/").lower() not in cmd.replace("\\", "/").lower() and "blender3d" not in cmd:
            continue
        script = next((part for part in cmd.split() if part.endswith(".py")), "Blender")
        args = cmd.split("--", 1)[1].strip() if "--" in cmd else ""
        try:
            started = proc.create_time()
        except psutil.Error:
            started = None
        rows.append(Job(id=f"3d:{proc.pid}", name=f"{name}: {Path(script).stem} {args.split(' ')[0] if args else ''}".strip(),
                        source="3D models", state=RUNNING, step=f"Blender · {args[:140]}", started=started,
                        pid=proc.pid, folder=str(root / "public" / "units")))
    # finished: each model's newest file in public/units (the game and the 3D picker load these)
    newest: dict[str, float] = {}
    units = root / "public" / "units"
    if units.is_dir():
        for f in units.iterdir():
            key = f.name.split(".")[0]
            newest[key] = max(newest.get(key, 0), f.stat().st_mtime)
    done = [Job(id=f"3d:built:{k}", name=f"{name}: {k}", source="3D models", state=DONE, step="model built (in the game)",
                finished=t, folder=str(units)) for k, t in newest.items()]
    # failures and whole runs, from art-tools/model_to_game.sh's log: "time<TAB>key<TAB>ok|failed<TAB>note"
    log = root / "logs" / "3d-builds.log"
    if log.exists():
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]:
            parts = line.split("\t")
            if len(parts) >= 3 and parts[2] != "ok":
                done.append(Job(id=f"3d:log:{parts[0]}:{parts[1]}", name=f"{name}: {parts[1]}", source="3D models",
                                state=FAILED, step=parts[3] if len(parts) > 3 else "failed its checks",
                                finished=_stamp(parts[0]), log=str(log)))
    done.sort(key=lambda j: j.finished or 0, reverse=True)
    return rows + done[:KEEP_DONE]


# --- video dubbing ------------------------------------------------------------------------------------------
def dubbing(root: Path, pythons) -> list[Job]:
    course = _json(root / "course.json", {}) or {}
    title = course.get("course") or root.name
    rows: list[Job] = []
    for proc, cmd in pythons:
        if "pipeline.py" in cmd and (root.name in cmd or str(root) in cmd):
            try:
                started = proc.create_time()
            except psutil.Error:
                started = None
            rows.append(Job(id=f"dub:{proc.pid}", name=f"{title}: {cmd.split('pipeline.py', 1)[1].strip()[:60]}",
                            source="Dubbing", state=RUNNING, step=cmd[-140:], started=started, pid=proc.pid,
                            folder=str(root)))
    outputs = {p.name.split(" - ")[0]: p for p in (root / "output").glob("*.mp4")}
    for c in course.get("classes", []):
        lectures = c.get("lectures", [])
        dubbed = [l for l in lectures if (root / "lectures" / l["id"] / "dubbed.mp4").exists()]
        label = f"Class {c['id'][1:]} - {c.get('title', '')}"
        out = outputs.get(f"Class {c['id'][1:]}")
        if out:
            rows.append(Job(id=f"dub:{c['id']}", name=f"{title}: {label}", source="Dubbing", state=DONE,
                            step=f"{len(lectures)} lectures, joined", finished=out.stat().st_mtime, folder=str(root / "output")))
        else:
            rows.append(Job(id=f"dub:{c['id']}", name=f"{title}: {label}", source="Dubbing", state=WAITING,
                            step=f"{len(dubbed)} of {len(lectures)} lectures dubbed, not joined yet",
                            progress=len(dubbed) / max(1, len(lectures)), folder=str(root / "lectures")))
    return rows


def read(settings: dict) -> list[Job]:
    """Every pipeline's rows: running first, then waiting, then finished/failed (newest first)."""
    if not settings:
        return []
    rows: list[Job] = []
    if settings.get("game_studio"):
        rows += studio(Path(settings["game_studio"]))
    if settings.get("models_3d"):
        blenders = _running("blender")
        for m in settings["models_3d"]:
            rows += models_3d(m.get("name", "3D"), Path(m["root"]), blenders)
    if settings.get("dubbing"):
        pythons = _running("python")
        for path in settings["dubbing"]:
            rows += dubbing(Path(path), pythons)
    for j in rows:  # the tab's buttons: Open log / Open folder, when the row has one
        j.actions = (["log"] if j.log else []) + (["folder"] if j.folder else [])
    order = {RUNNING: 0, STOPPED: 1, WAITING: 2}
    rows.sort(key=lambda j: (order.get(j.state, 3) if j.state != STOPPED or not j.finished else 3,
                             -(j.finished or 0)))
    return rows
