"""My work: the jobs YOU started, from one shared folder of small status files (one JSON per job), plus the GPU
queue's state files (who holds the graphics card, who waits). Read-only and cheap: one folder listing per check, and
a file is re-read only when its modified time changes. No process scan of its own: whether a job's process still
lives is taken from the process sample the refresh already made (collect.py).

A status file (written by the job itself, e.g. with a small helper; all fields but id/name/state optional):
    {"id": "dub-c05-voice", "name": "Course dub C05 voice", "kind": "voice", "project": "Course",
     "state": "running", "step": "voice", "done": 212, "total": 640, "unit": "lines", "detail": "lecture 2",
     "started": "2026-11-22T14:31:00", "updated": "...", "finished": null, "pid": 1234, "log": "C:/.../x.log",
     "error": null, "lease": "GPU queue name, when it differs from name"}
kind: art | voice | sound | 3d | render | other.  state: waiting | running | done | failed.
Files named lease-*.json are basic rows written by a GPU queue runner for whatever it runs; they are hidden when a
real status file with the same name exists, so a job never shows twice.

The GPU queue folder (optional): lease.json = {"name", "priority", "pid", "since"} (since = a Windows FILETIME) and
waiting/*.json in the same shape; lowest priority number first, then first come first served."""

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ..model import DONE, FAILED, RUNNING, STOPPED, WAITING, Job

DONE_WINDOW = 24 * 3600     # finished jobs shown for a day
KEEP_FILES = 7 * 86400      # finished status files deleted after a week
QUIET = 10 * 60             # a running job with no news for this long is "quiet" (amber)
NO_PID_STALE = 6 * 3600     # a running job without a pid and no news for this long counts as stopped
CLEAN_EVERY = 3600
KIND_LABEL = {"art": "Art", "voice": "Voice", "sound": "Sound", "3d": "3D", "render": "Render", "other": "Job"}
STATES = {"running": RUNNING, "waiting": WAITING, "done": DONE, "failed": FAILED}
FILETIME_EPOCH = 116444736000000000  # 1601-01-01 to 1970-01-01, in 100 ns steps


def _stamp(text) -> float | None:
    try:
        return datetime.fromisoformat(str(text)).timestamp() if text else None
    except (TypeError, ValueError):
        return None


def _filetime(value) -> float | None:
    try:
        return (int(value) - FILETIME_EPOCH) / 10_000_000
    except (TypeError, ValueError):
        return None


def _load(path: str):
    try:
        with open(path, encoding="utf-8-sig") as handle:  # PowerShell 5.1 writes a BOM
            return json.load(handle)
    except (OSError, ValueError):
        return None


@dataclass
class Gpu:
    holder: str | None = None
    since: float | None = None
    priority: int | None = None
    waiting: list = field(default_factory=list)  # [(name, priority, since)] in the order they will get the card


@dataclass
class Board:
    """What the My work page shows."""
    now: list[Job] = field(default_factory=list)
    waiting: list[tuple[str, list[Job]]] = field(default_factory=list)  # (queue, jobs in that queue's own order)
    done: list[Job] = field(default_factory=list)
    gpu: Gpu = field(default_factory=Gpu)
    gpu_line: str = ""


class Reader:
    """Reads the status folder and the GPU queue; keeps its cache and the 'process gone' counts between checks."""

    def __init__(self, folder, gpu_dir):
        self.folder = Path(folder).expanduser() if folder else None
        self.gpu_dir = Path(gpu_dir).expanduser() if gpu_dir else None
        self.cache: dict[str, tuple[int, object]] = {}  # path -> (mtime_ns, parsed JSON)
        self.missing: dict[str, int] = {}               # job id -> checks in a row its process was not seen
        self.cleaned = 0.0

    def _cached(self, path: str, mtime_ns: int):
        hit = self.cache.get(path)
        if hit and hit[0] == mtime_ns:
            return hit[1]
        data = _load(path)
        if data is not None:  # half-written or locked: try again next check (keep nothing)
            self.cache[path] = (mtime_ns, data)
        return data

    def _files(self, folder: Path) -> list[tuple[str, object, float]]:
        """(path, parsed JSON, modified time) of every *.json in a folder; one listing, cached reads."""
        out = []
        try:
            entries = list(os.scandir(folder))
        except OSError:
            return out
        for entry in entries:
            if not entry.name.endswith(".json"):
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            data = self._cached(entry.path, st.st_mtime_ns)
            if isinstance(data, dict):
                out.append((entry.path, data, st.st_mtime))
        return out

    def read(self, alive: set[int] | None, now: float | None = None) -> tuple[list[Job], Gpu]:
        """alive: the process ids seen in this refresh's sample (None = unknown: nobody is called stopped)."""
        now = time.time() if now is None else now
        jobs, seen = [], set()
        files = self._files(self.folder) if self.folder else []
        if self.folder and now - self.cleaned >= CLEAN_EVERY:
            self.cleaned = now
            self._clean(files, now)
        for path, data, mtime in files:
            job = self._job(data, mtime, alive, now)
            if job is not None:
                job.ref["file"] = path
                jobs.append(job)
                seen.add(job.id)
        self.missing = {k: v for k, v in self.missing.items() if k in seen}
        # basic rows from the GPU queue runner (lease-*.json): hidden when a real status file has the same name
        real = {j.name.lower() for j in jobs if not j.ref.get("from_lease")} | {
            j.ref["lease"].lower() for j in jobs if j.ref.get("lease") and not j.ref.get("from_lease")}
        jobs = [j for j in jobs if not (j.ref.get("from_lease") and j.name.lower() in real)]
        live = {p for p in self.cache if os.path.exists(p)} if len(self.cache) > 4 * max(1, len(files)) + 50 else None
        if live is not None:  # forget the cache of deleted files now and then
            self.cache = {p: v for p, v in self.cache.items() if p in live}
        return jobs, self._gpu(alive)

    def _clean(self, files, now: float) -> None:
        for path, data, mtime in files:
            if data.get("state") in ("done", "failed") and now - (_stamp(data.get("finished")) or mtime) > KEEP_FILES:
                try:
                    os.remove(path)
                    self.cache.pop(path, None)
                except OSError:
                    pass
        files[:] = [f for f in files if os.path.exists(f[0])]

    def _job(self, d: dict, mtime: float, alive, now: float) -> Job | None:
        job_id = str(d.get("id") or "")
        state = STATES.get(str(d.get("state", "")).lower())
        if not job_id or not state:
            return None
        name = str(d.get("name") or job_id)
        kind = d.get("kind") if d.get("kind") in KIND_LABEL else "other"
        started, updated = _stamp(d.get("started")), _stamp(d.get("updated")) or mtime
        finished = _stamp(d.get("finished"))
        done, total = d.get("done"), d.get("total")
        progress = None
        if isinstance(done, (int, float)) and isinstance(total, (int, float)) and total > 0:
            progress = max(0.0, min(1.0, done / total))
        parts = []
        if d.get("step"):
            parts.append(str(d["step"]))
        if isinstance(total, (int, float)) and total > 0:
            parts.append(f"{done or 0}/{total} {d.get('unit') or ''}".strip())
        elif isinstance(done, (int, float)) and done:
            parts.append(f"{done} {d.get('unit') or ''}".strip())
        if d.get("detail"):
            parts.append(str(d["detail"]))
        pid = d.get("pid") if isinstance(d.get("pid"), int) else None
        ref = {"kind": kind, "project": d.get("project") or "", "updated": updated, "done": done, "total": total,
               "unit": d.get("unit") or "", "from_lease": job_id.startswith("lease-")}
        if d.get("lease"):
            ref["lease"] = str(d["lease"])
        key = f"js:{job_id}"
        if state in (RUNNING, WAITING):
            gone = False
            if alive is not None and pid:
                self.missing[key] = 0 if pid in alive else self.missing.get(key, 0) + 1
                gone = self.missing[key] >= 2  # 2 checks in a row: never a false alarm between two processes
            elif not pid and now - updated > NO_PID_STALE:
                gone = True
            if gone:
                state, finished = FAILED, updated
                parts.insert(0, "stopped unexpectedly (its process is gone)")
            elif state == RUNNING and now - updated >= QUIET:
                ref["quiet"] = int((now - updated) // 60)
                parts.insert(0, f"quiet for {ref['quiet']} min")
        if state == FAILED and d.get("error"):
            parts.insert(0, str(d["error"]))
        if state in (DONE, FAILED) and now - (finished or updated) > DONE_WINDOW:
            return None
        log = d.get("log") or None
        job = Job(id=key, name=name, source=d.get("project") or KIND_LABEL[kind], state=state,
                  step=" · ".join(parts), progress=progress if state != DONE else 1.0, started=started,
                  finished=finished if state in (DONE, FAILED) else None, pid=pid, log=log,
                  folder=str(Path(log).parent) if log else None, ref=ref)
        job.actions = (["log"] if log else []) + (["folder"] if job.folder else [])
        if state == RUNNING:
            from ..eta import from_progress
            job.eta_minutes = from_progress(progress, started, now)
        return job

    def _gpu(self, alive) -> Gpu:
        gpu = Gpu()
        if not self.gpu_dir:
            return gpu

        def ok(d):
            return isinstance(d, dict) and d.get("name") and (alive is None or not d.get("pid") or d["pid"] in alive)
        lease_path = self.gpu_dir / "lease.json"
        try:
            lease = self._cached(str(lease_path), lease_path.stat().st_mtime_ns)
        except OSError:
            lease = None
        if ok(lease):
            gpu.holder, gpu.since, gpu.priority = str(lease["name"]), _filetime(lease.get("since")), lease.get("priority")
        waiters = [d for _, d, _ in self._files(self.gpu_dir / "waiting") if ok(d)]
        waiters.sort(key=lambda d: (int(d.get("priority") or 5), int(d.get("since") or 0)))
        gpu.waiting = [(str(d["name"]), d.get("priority"), _filetime(d.get("since"))) for d in waiters]
        return gpu


# --- the board: status files merged with what Khaltron already reads (planned queue, Book Analyzer, pipelines) ---
def _clock(stamp: float | None) -> str:
    return time.strftime("%H:%M", time.localtime(stamp)) if stamp else "?"


def board(status: list[Job], gpu: Gpu, running: list[Job], waiting: list[Job], finished: list[Job],
          now: float | None = None) -> Board:
    """status: this reader's rows; running / waiting / finished: the rest of Khaltron's jobs (collect.py), which
    may include older rows for the same work (matched by name or process id, the status file wins)."""
    now = time.time() if now is None else now
    names = {j.name.lower() for j in status} | {j.ref["lease"].lower() for j in status if j.ref.get("lease")}
    pids = {j.pid for j in status if j.pid}

    def other(j: Job) -> bool:
        return j.name.strip().lower() not in names and not (j.pid and j.pid in pids)

    place = {name.lower(): n for n, (name, _, _) in enumerate(gpu.waiting, 1)}
    holder = gpu.holder.lower() if gpu.holder else None

    def mark(j: Job) -> Job:
        key = (j.ref.get("lease") or j.name).lower()
        if holder and key == holder:
            j.ref["gpu"] = "using the GPU"
        elif key in place:
            j.ref["gpu"] = f"#{place[key]} for the GPU"
        return j

    b = Board(gpu=gpu)
    b.now = [mark(j) for j in sorted((j for j in status if j.state == RUNNING), key=lambda j: j.started or now)]
    b.now += [mark(j) for j in running if other(j)]
    # waiting: one group per queue, each in its own order; the GPU line first
    line = []
    mine = {(j.ref.get("lease") or j.name).lower(): j for j in status if j.state == WAITING}
    in_line = set()
    for n, (name, priority, since) in enumerate(gpu.waiting, 1):
        if any((j.ref.get("lease") or j.name).lower() == name.lower() for j in b.now):
            continue  # a running job waiting for the card (between two steps) stays in Now, marked
        job = mine.get(name.lower())
        if job is None:
            job = Job(id=f"gpu:{name}", name=name, source="GPU queue", state=WAITING, started=since,
                      step=f"priority {priority} · in line since {_clock(since)}")
        in_line.add(job.id)
        line.append(mark(job))
    if line:
        b.waiting.append(("GPU line", line))
    groups: dict[str, list[Job]] = {}
    for j in status:
        if j.state == WAITING and j.id not in in_line:
            groups.setdefault(j.source, []).append(j)
    for j in waiting:
        if other(j):
            groups.setdefault(j.source, []).append(mark(j))
    b.waiting += list(groups.items())
    # done / failed in the last day, newest first
    ended = [j for j in status if j.state in (DONE, FAILED)]
    ended += [j for j in finished if j.state in (DONE, FAILED, STOPPED, "ended") and other(j)
              and not j.id.startswith("3d:built:")]
    b.done = sorted((j for j in ended if now - (j.finished or 0) <= DONE_WINDOW),
                    key=lambda j: j.finished or 0, reverse=True)
    if gpu.holder:
        b.gpu_line = f"GPU: {gpu.holder} (since {_clock(gpu.since)})"
    else:
        b.gpu_line = "GPU: free"
    if gpu.waiting:
        b.gpu_line += f" · {len(gpu.waiting)} waiting"
    return b
