"""The My work reader (monitor/sources/myjobs.py), on made-up folders only."""

import json
import os
import time
from datetime import datetime, timedelta

from monitor.model import DONE, FAILED, RUNNING, WAITING, Job
from monitor.sources import myjobs


def _iso(seconds_ago: float = 0) -> str:
    return (datetime.now() - timedelta(seconds=seconds_ago)).isoformat(timespec="seconds")


def _status(folder, job_id, **fields):
    folder.mkdir(parents=True, exist_ok=True)
    record = {"id": job_id, "name": job_id, "kind": "other", "state": "running", "started": _iso(120),
              "updated": _iso(1), "pid": 111, **fields}
    (folder / f"{job_id}.json").write_text(json.dumps(record), encoding="utf-8")
    return folder / f"{job_id}.json"


def _filetime(seconds_ago: float = 0) -> int:
    return int((time.time() - seconds_ago) * 10_000_000) + 116444736000000000


def _gpu(root, holder=None, waiting=()):
    (root / "waiting").mkdir(parents=True, exist_ok=True)
    if holder:  # PowerShell 5.1 writes UTF-8 with a BOM
        (root / "lease.json").write_text(json.dumps(holder), encoding="utf-8-sig")
    for w in waiting:
        (root / "waiting" / (w['name'].replace(':', '_') + ".json")).write_text(json.dumps(w), encoding="utf-8-sig")
    return root


def test_running_with_progress_and_eta(tmp_path):
    folder = tmp_path / "status"
    _status(folder, "voice", name="Course dub voice", kind="voice", step="voice", done=212, total=640, unit="lines",
            detail="L02", started=_iso(600))
    reader = myjobs.Reader(folder, None)
    jobs, gpu = reader.read({111})
    job = jobs[0]
    assert job.state == RUNNING and job.id == "js:voice"
    assert abs(job.progress - 212 / 640) < 1e-9
    assert "212/640 lines" in job.step and "L02" in job.step
    assert job.eta_minutes and 15 < job.eta_minutes < 25  # 10 min for a third: ~20 min left
    assert gpu.holder is None


def test_dead_process_only_after_two_checks(tmp_path):
    folder = tmp_path / "status"
    _status(folder, "crash", pid=999)
    reader = myjobs.Reader(folder, None)
    assert reader.read({111})[0][0].state == RUNNING  # first miss: may be a moment between two processes
    job = reader.read({111})[0][0]
    assert job.state == FAILED and "stopped unexpectedly" in job.step
    assert reader.read({999})[0][0].state == RUNNING  # back again (a pid list from a bad moment): running


def test_quiet_warning(tmp_path):
    folder = tmp_path / "status"
    _status(folder, "slow", updated=_iso(25 * 60))
    job = myjobs.Reader(folder, None).read({111})[0][0]
    assert job.state == RUNNING and job.ref["quiet"] == 25 and "quiet for 25 min" in job.step


def test_done_failed_window_and_cleanup(tmp_path):
    folder = tmp_path / "status"
    _status(folder, "ok", state="done", finished=_iso(3600))
    _status(folder, "bad", state="failed", finished=_iso(60), error="timed out")
    _status(folder, "old", state="done", finished=_iso(2 * 86400))
    ancient = _status(folder, "ancient", state="done", finished=_iso(8 * 86400))
    os.utime(ancient, (time.time() - 8 * 86400, time.time() - 8 * 86400))
    jobs, _ = myjobs.Reader(folder, None).read({111})
    by = {j.name: j for j in jobs}
    assert by["ok"].state == DONE
    assert by["bad"].state == FAILED and "timed out" in by["bad"].step
    assert "old" not in by          # older than a day: not shown
    assert not ancient.exists()     # older than a week: deleted


def test_half_written_and_tmp_files_ignored(tmp_path):
    folder = tmp_path / "status"
    folder.mkdir()
    (folder / "broken.json").write_text("{not json", encoding="utf-8")
    (folder / "x.json.123.tmp").write_text("{}", encoding="utf-8")
    _status(folder, "fine")
    jobs, _ = myjobs.Reader(folder, None).read({111})
    assert [j.name for j in jobs] == ["fine"]


def test_lease_file_hidden_when_real_status_exists(tmp_path):
    folder = tmp_path / "status"
    _status(folder, "lease-Blender_guns", name="Blender guns", kind="other")
    _status(folder, "lease-Unknown", name="Unknown job")
    _status(folder, "guns", name="Blender guns", kind="render", done=3, total=9)
    jobs, _ = myjobs.Reader(folder, None).read({111})
    names = sorted(j.name for j in jobs)
    assert names == ["Blender guns", "Unknown job"]
    assert next(j for j in jobs if j.name == "Blender guns").ref["kind"] == "render"


def test_gpu_queue_order_and_dead_entries(tmp_path):
    gq = _gpu(tmp_path / "gpu", {"name": "Game art", "priority": 5, "pid": 111, "since": _filetime(300)},
              [{"name": "late", "priority": 5, "pid": 111, "since": _filetime(10)},
               {"name": "urgent", "priority": 1, "pid": 111, "since": _filetime(5)},
               {"name": "early", "priority": 5, "pid": 111, "since": _filetime(60)},
               {"name": "dead", "priority": 1, "pid": 4242, "since": _filetime(500)}])
    _, gpu = myjobs.Reader(tmp_path / "none", gq).read({111})
    assert gpu.holder == "Game art" and abs(gpu.since - (time.time() - 300)) < 5
    assert [w[0] for w in gpu.waiting] == ["urgent", "early", "late"]


def test_gpu_holder_gone_means_free(tmp_path):
    gq = _gpu(tmp_path / "gpu", {"name": "Gone", "priority": 5, "pid": 4242, "since": _filetime(30)})
    _, gpu = myjobs.Reader(tmp_path / "none", gq).read({111})
    assert gpu.holder is None


def test_board_merges_and_groups(tmp_path):
    folder = tmp_path / "status"
    _status(folder, "art", name="Buildings", kind="art", lease="Game art", done=14, total=40, unit="pictures")
    _status(folder, "voice", name="Dub voice", kind="voice", state="waiting")
    gq = _gpu(tmp_path / "gpu", {"name": "Game art", "priority": 5, "pid": 111, "since": _filetime(60)},
              [{"name": "Dub voice", "priority": 1, "pid": 111, "since": _filetime(30)},
               {"name": "Rig: raccoon", "priority": 1, "pid": 111, "since": _filetime(20)}])
    jobs, gpu = myjobs.Reader(folder, gq).read({111})
    planned = Job(id="plan:1", name="Chart picker", source="Planned", state=RUNNING, started=time.time() - 60)
    old_row = Job(id="studio:x", name="Buildings", source="Studio", state=RUNNING)  # the old reader's row: merged
    queued = [Job(id="plan:2", name="Stage 2 batch", source="Planned", state=WAITING),
              Job(id="studio:y", name="More art", source="Studio", state=WAITING)]
    ended = [Job(id="main:1", name="A book", source="Book Analyzer", state=DONE, finished=time.time() - 100),
             Job(id="main:0", name="Old book", source="Book Analyzer", state=DONE, finished=time.time() - 3 * 86400)]
    board = myjobs.board(jobs, gpu, [planned, old_row], queued, ended)
    assert [j.name for j in board.now] == ["Buildings", "Chart picker"]
    assert board.now[0].ref["gpu"] == "using the GPU"
    groups = dict(board.waiting)
    assert [j.name for j in groups["GPU line"]] == ["Dub voice", "Rig: raccoon"]
    assert groups["GPU line"][0].ref["gpu"] == "#1 for the GPU"
    assert [j.name for j in groups["Planned"]] == ["Stage 2 batch"]
    assert [j.name for j in groups["Studio"]] == ["More art"]
    assert [j.name for j in board.done] == ["A book"]
    assert board.gpu_line.startswith("GPU: Game art (since ") and "2 waiting" in board.gpu_line


def test_reading_fifty_files_is_fast(tmp_path):
    folder = tmp_path / "status"
    for i in range(50):
        _status(folder, f"job{i}", done=i, total=50, state="running" if i % 3 else "done", finished=_iso(60))
    gq = _gpu(tmp_path / "gpu", {"name": "A", "priority": 5, "pid": 111, "since": _filetime(60)},
              [{"name": f"w{i}", "priority": 5, "pid": 111, "since": _filetime(i)} for i in range(5)])
    reader = myjobs.Reader(folder, gq)
    reader.read({111})  # the first reading fills the cache
    began = time.perf_counter()
    for _ in range(20):
        reader.read({111})
    per_check = (time.perf_counter() - began) / 20
    assert per_check < 0.005, f"{per_check * 1000:.1f} ms per check"


def test_page_rows_sections_and_groups(tmp_path):
    from monitor import myjobs_page
    folder = tmp_path / "status"
    _status(folder, "art", name="Buildings", kind="art", done=14, total=40, unit="pictures", started=_iso(600))
    _status(folder, "bad", name="SF3D tank", kind="3d", state="failed", error="timed out", finished=_iso(60),
            log=str(tmp_path / "x.log"))
    gq = _gpu(tmp_path / "gpu", None, [{"name": "Rig", "priority": 1, "pid": 111, "since": _filetime(20)}])
    jobs, gpu = myjobs.Reader(folder, gq).read({111})
    board = myjobs.board(jobs, gpu, [], [], [])
    rows = myjobs_page.rows(board)
    ids = [r[0] for r in rows]
    assert ids == ["sec:now", "now:js:art", "sec:wait", "grp:GPU line", "wait:gpu:Rig", "sec:done", "done:js:bad"]
    art = rows[1]
    assert art[2].startswith("✎ Buildings") and "35%" in art[3][0] and "left" in art[3][1] and art[4] == "running"
    bad = rows[-1]
    assert bad[4] == "failed" and "timed out" in bad[3][2]
    assert board.gpu_line == "GPU: free · 1 waiting"


def test_collect_puts_status_jobs_everywhere(tmp_path, monkeypatch):
    """A status file's running job shows on My work, in Overview's running list and gets alerts like any job."""
    from monitor import collect as collect_module
    from monitor.config import CONFIG
    folder = tmp_path / "status"
    _status(folder, "dub", name="Course dub voice", kind="voice", pid=os.getpid(), done=1, total=4)
    monkeypatch.setitem(CONFIG, "myjobs_folder", str(folder))
    monkeypatch.setitem(CONFIG, "myjobs_gpu_queue", "")
    monkeypatch.setattr(collect_module, "_my", (0.0, [], myjobs.Gpu(), ""))
    monkeypatch.setattr(collect_module, "_my_reader", None)
    state = collect_module.collect(False)
    assert any(j.id == "js:dub" for j in state.board.now)
    assert any(j.id == "js:dub" for j in state.running)
