"""The Analytics page: built into a temporary folder, every placeholder filled, the data readable back."""

import json
import re

from monitor import analytics


def test_build_fills_every_placeholder(tmp_path, monkeypatch):
    monkeypatch.setattr(analytics, "OUT", tmp_path / "Khaltron Analytics.html")
    monkeypatch.setattr(analytics.claudelog, "OUT", tmp_path / "work-log")  # never touch the real tables
    page = analytics.build(days=3, open_it=False).read_text(encoding="utf-8")
    assert "/*DATA*/" not in page and "/*D3*/" not in page
    assert "FONT_ORBITRON" not in page and "FONT_MONO" not in page
    found = re.search(r"window\.DATA = (\{.*?\});\n", page, re.S)
    data = json.loads(found.group(1).replace("<\\/", "</"))
    assert data["days"] == 3 and len(data["daily"]) == 3
    assert {"daily", "hourly", "sessions", "projects", "jobs", "minutes"} <= set(data)
