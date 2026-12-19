"""The Art & pipelines reader (monitor/sources/pipelines.py), on made-up folders only."""

import json
import os
import time
from datetime import datetime

from monitor.model import DONE, FAILED, RUNNING, STOPPED, WAITING
from monitor.sources import pipelines


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")


def _studio(tmp_path, fresh=True):
    root = tmp_path / "game-studio"
    _write(root / "requests" / "queue" / "20261121-013758-buildings.json", {"title": "Buildings", "project": "ty"})
    _write(root / "requests" / "queue" / "20261121-020000-more.json", {"title": "More", "project": "ty"})
    _write(root / "requests" / "done" / "20261120-080445-weapons.result.json",
           {"title": "Weapons", "project": "ty", "finished": "2026-11-20T14:58:16",
            "pictures": [{"status": "ok", "model_label": "FLUX.2 klein"}, {"status": "flagged", "model_label": "FLUX.2 klein"}]})
    _write(root / "requests" / "done" / "20261120-080445-weapons.json", {"title": "Weapons"})  # the request copy: ignored
    _write(root / "requests" / "cancelled" / "x.json", {"title": "Old round"})
    stamp = datetime.now() if fresh else datetime.fromtimestamp(time.time() - 3600)
    _write(root / "status.json", {"state": "drawing 222/280", "request": "20261121-013758-buildings", "model": "klein",
                                  "current": "ref-b-1", "done": 0, "total": 280, "updated": stamp.isoformat()})
    return root


def test_studio_running_waiting_done(tmp_path):
    rows = pipelines.read({"game_studio": str(_studio(tmp_path))})
    by = {r.name: r for r in rows}
    assert by["Buildings"].state == RUNNING and abs(by["Buildings"].progress - 222 / 280) < 1e-9
    assert by["More"].state == WAITING
    assert by["Weapons"].state == DONE and "2 pictures, 1 flagged" in by["Weapons"].step
    assert by["Old round"].state == STOPPED
    assert len([r for r in rows if r.name == "Weapons"]) == 1
    assert rows[0].name == "Buildings"  # running first
    assert "folder" in by["Weapons"].actions


def test_studio_runner_not_running(tmp_path):
    rows = pipelines.read({"game_studio": str(_studio(tmp_path, fresh=False))})
    first = next(r for r in rows if r.name == "Buildings")
    assert first.state == STOPPED and "run-studio.bat" in first.step


def test_models_3d_built_and_failed(tmp_path):
    root = tmp_path / "my-game"
    _write(root / "public" / "units" / "rats-sapper.gltf.json", "{}")
    _write(root / "public" / "units" / "rats-sapper.anim.json", "{}")
    _write(root / "logs" / "3d-builds.log", "2026-11-21T10:00:00\trats-brute\tfailed\tFAIL: too many triangles\n"
                                            "2026-11-21T10:01:00\trats-sapper\tok\t\n")
    rows = pipelines.read({"models_3d": [{"name": "My game", "root": str(root)}]})
    names = {(r.name, r.state) for r in rows}
    assert ("My game: rats-sapper", DONE) in names
    assert ("My game: rats-brute", FAILED) in names
    assert len([r for r in rows if r.name == "My game: rats-sapper"]) == 1  # 2 files, one model


def test_dubbing_classes(tmp_path):
    root = tmp_path / "course"
    _write(root / "course.json", {"course": "Course", "classes": [
        {"id": "C00", "title": "Start", "lectures": [{"id": "C00-L01"}]},
        {"id": "C01", "title": "Next", "lectures": [{"id": "C01-L01"}, {"id": "C01-L02"}]}]})
    _write(root / "output" / "Class 00 - Start.mp4", "x")
    _write(root / "lectures" / "C01-L01" / "dubbed.mp4", "x")
    rows = pipelines.read({"dubbing": [str(root)]})
    by = {r.name: r for r in rows}
    assert by["Course: Class 00 - Start"].state == DONE
    assert by["Course: Class 01 - Next"].state == WAITING and by["Course: Class 01 - Next"].progress == 0.5


def test_nothing_configured_reads_nothing(tmp_path):
    assert pipelines.read({}) == []


def test_finished_results_are_cached(tmp_path):
    root = _studio(tmp_path)
    pipelines.read({"game_studio": str(root)})
    result = root / "requests" / "done" / "20261120-080445-weapons.result.json"
    assert str(result) in pipelines._results
    os.utime(result, None)  # touched = read again, still fine
    assert any(r.name == "Weapons" for r in pipelines.read({"game_studio": str(root)}))


def test_queued_pictures_listed_per_subject(tmp_path):
    root = _studio(tmp_path)
    proj = tmp_path / "game"
    _write(root / "projects" / "ty.json", {"root": str(proj)})
    items = [{"name": f"ref-b-rats-burrow-{n}"} for n in (1, 2, 3)] + [{"name": "ref-b-rats-midden-1"}]
    _write(root / "requests" / "queue" / "20261121-013758-buildings.json", {"title": "Buildings", "project": "ty", "items": items})
    _write(proj / "art-incoming" / "raw" / "ref-b-rats-burrow-1__v1.png", "x")
    rows = pipelines.read({"game_studio": str(root)})
    left = {r.name.strip(): r.step for r in rows if r.id.startswith("studio:20261121-013758-buildings:")}
    assert left["rats-burrow"].startswith("2 of 3")
    assert left["rats-midden"].startswith("1 of 1")
    assert pipelines._subject("ref-lore-cats-stalker-12") == "cats-stalker"
