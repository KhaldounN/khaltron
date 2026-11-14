"""A minute-by-minute record of how busy the PC was (CPU, RAM, GPU), for the Claude Work Log dashboard (2026-11-14).

Windows keeps no history of CPU or GPU load, so Khaltron writes its own: every 10 s it takes a reading, and once a
minute it adds one line to state/usage/YYYY-MM-DD.csv with that minute's average and peak. ~100 KB a day; files
older than 90 days are deleted. Runs on its own background thread whether the window is shown or not.

CPU is measured from psutil.cpu_times() differences, never psutil.cpu_percent(): that one remembers the time of its
last call, so calling it from here would spoil the readings the window shows."""

import csv
import threading
import time
from datetime import datetime, timedelta

import psutil

from monitor.config import STATE
from monitor.sources import gpu

FOLDER = STATE / "usage"
EVERY = 10            # seconds between readings
KEEP_DAYS = 90
COLUMNS = ["time", "cpu_avg", "cpu_max", "ram_used_mb", "ram_total_mb", "gpu_avg", "gpu_max", "vram_used_mb",
           "gpu_temp_c"]

_started = False


def _busy(before, after) -> float:
    """Percent of the whole CPU that was busy between two psutil.cpu_times() readings."""
    total = sum(after) - sum(before)
    idle = (after.idle - before.idle) if hasattr(after, "idle") else 0
    return max(0.0, min(100.0, 100.0 * (total - idle) / total)) if total > 0 else 0.0


def _write(minute: datetime, cpus: list, gpus: list, vram: float | None, temp: int | None):
    FOLDER.mkdir(parents=True, exist_ok=True)
    path = FOLDER / f"{minute:%Y-%m-%d}.csv"
    new = not path.exists()
    ram = psutil.virtual_memory()
    row = [minute.strftime("%Y-%m-%d %H:%M"), round(sum(cpus) / len(cpus), 1), round(max(cpus), 1),
           int((ram.total - ram.available) / 2 ** 20), int(ram.total / 2 ** 20),
           round(sum(gpus) / len(gpus), 1) if gpus else "", round(max(gpus), 1) if gpus else "",
           int(vram) if vram is not None else "", temp if temp is not None else ""]
    with path.open("a", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        if new:
            writer.writerow(COLUMNS)
        writer.writerow(row)


def _tidy():
    cutoff = f"{datetime.now() - timedelta(days=KEEP_DAYS):%Y-%m-%d}"
    for path in FOLDER.glob("*.csv"):
        if path.stem < cutoff:
            try:
                path.unlink()
            except OSError:
                pass


def _loop():
    _tidy()
    minute = datetime.now().replace(second=0, microsecond=0)
    cpus, gpus, vram, temp = [], [], None, None
    last = psutil.cpu_times()
    while True:
        time.sleep(EVERY)
        try:
            now_times = psutil.cpu_times()
            cpus.append(_busy(last, now_times))
            last = now_times
            card = gpu.read()
            if card is not None:
                gpus.append(card.load)
                vram, temp = card.used_mb, card.temp_c
            now = datetime.now().replace(second=0, microsecond=0)
            if now != minute:  # a new minute began: write the one that ended
                if cpus:
                    _write(minute, cpus, gpus, vram, temp)
                if now.date() != minute.date():
                    _tidy()
                minute, cpus, gpus = now, [], []
        except Exception:  # noqa: BLE001 - the record must never stop Khaltron
            cpus, gpus = [], []


def start():
    """Start the record once (a background thread that ends with Khaltron)."""
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_loop, name="usage-log", daemon=True).start()
