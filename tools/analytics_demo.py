"""A demo of the Analytics page with made-up data, and the README's pictures of it (2026-11-15).

Run:  .venv\\Scripts\\python.exe tools\\analytics_demo.py [--shots]   (from the job monitor folder)

Without --shots: writes docs/demo/Khaltron Analytics (demo).html, the real page filled with invented numbers
(30 days of Claude work, CPU/GPU load, background jobs), so it can be shown without anyone's own conversations.
With --shots it also photographs each part of the page into docs/images/ through Microsoft Edge; that needs
Playwright (pip install playwright), which Khaltron itself does not."""

import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOME))

from monitor import analytics  # noqa: E402

PAGE = HOME / "docs" / "demo" / "Khaltron Analytics (demo).html"
IMAGES = HOME / "docs" / "images"
PROJECTS = ["Space shooter game", "Recipe website", "Khaltron 9000", "Claude setup", "Learning"]
TITLES = {
    "Space shooter game": ["Add a boss wave", "Fix the laser hitbox", "Balance enemy speed", "New ship sprites"],
    "Recipe website": ["Search by ingredient", "Mobile layout fix", "Print-friendly recipes"],
    "Khaltron 9000": ["GPU card on Overview", "Analytics page", "Lighter header animation"],
    "Claude setup": ["Status line clock", "Read-aloud hotkey"],
    "Learning": ["Explain Python classes", "What is a regex?"],
}
JOBS = ["Render level previews", "Build sprite atlas", "Nightly backup", "Resize photo library", "Run test suite"]


def demo_data(days: int = 30, seed: int = 9000) -> dict:
    rnd = random.Random(seed)
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    data = {"generated": datetime.now().strftime("%Y-%m-%d %H:%M"), "days": days, "daily": [], "hourly": [],
            "sessions": [], "projects": [], "jobs": [], "minutes": {}}
    for back in range(days - 1, -1, -1):
        day = today - timedelta(days=back)
        date = f"{day:%Y-%m-%d}"
        weekend = day.weekday() >= 5
        active = rnd.random() > (0.45 if weekend else 0.12)
        hours = sorted(rnd.sample(range(9, 23), rnd.randint(3, 8))) if active else []
        busy_by_hour = {h: rnd.randint(10, 48) for h in hours}
        engaged_by_hour = {h: min(60, b + rnd.randint(5, 15)) for h, b in busy_by_hour.items()}
        sessions = []
        for h in hours[::2]:
            project = rnd.choice(PROJECTS)
            busy = busy_by_hour[h] + rnd.randint(0, 20)
            prompts = rnd.randint(3, 25)
            sessions.append({"date": date, "start": f"{h:02d}:{rnd.randint(0, 40):02d}",
                             "end": f"{min(h + 1, 23):02d}:{rnd.randint(0, 59):02d}",
                             "title": rnd.choice(TITLES[project]), "project": project, "folder": "~\\projects",
                             "prompts": str(prompts), "busy_min": str(busy), "tool_calls": str(prompts * rnd.randint(2, 6)),
                             "tokens_out": str(prompts * rnd.randint(800, 3000))})
        data["sessions"] += sessions
        per_project = {}
        for s in sessions:
            got = per_project.setdefault(s["project"], [0, 0])
            got[0] += int(s["busy_min"])
            got[1] += int(s["prompts"])
        data["projects"] += [{"date": date, "project": p, "busy_min": str(b), "prompts": str(n)}
                             for p, (b, n) in per_project.items()]
        busy, engaged = sum(busy_by_hour.values()), sum(engaged_by_hour.values())
        data["daily"].append({
            "date": date, "weekday": f"{day:%a}", "sessions": str(len(sessions)),
            "prompts": str(sum(int(s["prompts"]) for s in sessions)),
            "tool_calls": str(sum(int(s["tool_calls"]) for s in sessions)), "busy_min": str(busy),
            "engaged_min": str(engaged), "idle_min": str(rnd.randint(10, 70) if active else 0),
            "session_min": str(busy + rnd.randint(0, 40) if active else 0),
            "first_activity": f"{hours[0]:02d}:05" if hours else "", "last_activity": f"{hours[-1]:02d}:50" if hours else "",
            "span_min": str((hours[-1] - hours[0] + 1) * 60 if hours else 0), "tokens_out": "0", "tokens_in_k": "0",
            "top_project": max(per_project, key=lambda p: per_project[p][0]) if per_project else ""})
        for h in range(24):
            on = h in busy_by_hour
            cpu = rnd.uniform(25, 70) if on else rnd.uniform(3, 12)
            gpu = rnd.uniform(20, 95) if on and rnd.random() > .5 else rnd.uniform(0, 8)
            data["hourly"].append({
                "date": date, "hour": str(h), "busy_min": str(busy_by_hour.get(h, 0)),
                "engaged_min": str(engaged_by_hour.get(h, 0)), "cpu_avg": f"{cpu:.1f}", "cpu_peak": f"{min(100, cpu * 1.6):.1f}",
                "gpu_avg": f"{gpu:.1f}", "gpu_peak": f"{min(100, gpu * 1.4):.1f}", "ram_used_gb": f"{rnd.uniform(7, 12):.1f}",
                "pc_minutes_logged": "60"})
        # the minute record and jobs: the last 7 days only, like a Khaltron that was installed a week ago
        if back < 7:
            minutes, cpu, gpu = [], 10.0, 2.0
            for m in range(8 * 60, 24 * 60):
                busy_now = m // 60 in busy_by_hour
                cpu = max(2, min(100, cpu + rnd.uniform(-6, 6) + (40 - cpu) * (.08 if busy_now else -.02)))
                gpu = max(0, min(100, gpu + rnd.uniform(-8, 8) + ((70 - gpu) * .1 if busy_now and m % 180 < 60 else -gpu * .1)))
                minutes.append([f"{m // 60:02d}:{m % 60:02d}", round(cpu, 1), round(gpu, 1), round(rnd.uniform(8, 11), 1)])
            data["minutes"][date] = minutes
            for _ in range(rnd.randint(1, 3)):
                start = day + timedelta(hours=rnd.randint(9, 20), minutes=rnd.randint(0, 59))
                length = rnd.randint(8, 140)
                data["jobs"].append({"name": rnd.choice(JOBS), "source": "planned",
                                     "state": "failed" if rnd.random() < .1 else "done",
                                     "start": f"{start:%Y-%m-%d %H:%M}",
                                     "end": f"{start + timedelta(minutes=length):%Y-%m-%d %H:%M}", "minutes": length})
    data["jobs"].sort(key=lambda j: j["start"])
    return data


def shots(page: Path):
    from playwright.sync_api import sync_playwright
    IMAGES.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        tab = browser.new_page(viewport={"width": 1280, "height": 900}, device_scale_factor=1.5,
                               color_scheme="dark")
        tab.goto(page.as_uri())
        tab.wait_for_timeout(1500)
        tab.screenshot(path=str(IMAGES / "analytics-top.png"))
        for part in ("hours", "heat", "projects", "jobs", "sessions"):
            tab.locator(f"#{part}").screenshot(path=str(IMAGES / f"analytics-{part}.png"))
            print("wrote", IMAGES / f"analytics-{part}.png")
        # one day picked: the minute-by-minute CPU/GPU chart appears, with the jobs shaded
        day = tab.evaluate("Object.keys(DATA.minutes).filter((d) => WL.activeDays().includes(d)).sort().at(-1)")
        tab.select_option("#day-select", day)  # the latest worked day with a minute record
        tab.wait_for_timeout(800)
        tab.locator("#minutes").screenshot(path=str(IMAGES / "analytics-minutes.png"))
        print("wrote", IMAGES / "analytics-minutes.png")
        browser.close()


if __name__ == "__main__":
    analytics.render(demo_data(), PAGE)
    print("wrote", PAGE)
    if "--shots" in sys.argv:
        shots(PAGE)
