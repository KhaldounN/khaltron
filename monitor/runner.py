"""The queue runner: starts the planned jobs one after another. Run as `pythonw -m monitor.runner`.

It is its own small background process (not part of the window), so the queue keeps going when the window is
closed. wake() starts it when there is work; it stops by itself when the queue is empty. Only one runs at a time
(state/runner.lock holds its process number)."""

import os
import sys
import time
from pathlib import Path

from . import planned
from .config import CONFIG, HOME, STATE
from .model import DONE, FAILED, RUNNING, STOPPED, WAITING
from .util import alive, detached

LOCK = STATE / "runner.lock"
CHECK_SECONDS = 10  # how often a waiting job looks again at what it waits for


def memory_short() -> str | None:
    """The memory guard (2026-11-13): a new job only starts while at least config "memory_guard_mb" (2 GB) of RAM is
    free. Starting heavy jobs on a nearly full PC is what made it hang and crash. None = enough (or the guard off)."""
    need = CONFIG.get("memory_guard_mb", 2048)
    if not need:
        return None
    try:
        import psutil
        free = psutil.virtual_memory().available / 2 ** 20
    except Exception:  # noqa: BLE001 - never block the queue because memory couldn't be read
        return None
    if free >= need:
        return None
    return f"waiting for memory: {free / 1024:.1f} GB free, starts at {need / 1024:.1f} GB"



def python(console: bool = False) -> str:
    """The project's own Python (it has psutil); pythonw has no console window."""
    exe = HOME / ".venv" / "Scripts" / ("python.exe" if console else "pythonw.exe")
    return str(exe) if exe.exists() else sys.executable


def holder() -> int:
    try:
        return int(LOCK.read_text(encoding="utf-8") or 0)
    except (OSError, ValueError):
        return 0


def is_running() -> bool:
    return alive(holder())


def wake() -> None:
    """Start the runner unless one is already running."""
    if is_running() or os.environ.get("JOB_MONITOR_NO_RUNNER"):
        return
    detached([python(), "-m", "monitor.runner"], cwd=HOME, log=STATE / "runner.log", priority="normal")


def _lock() -> bool:
    STATE.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            handle = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(handle, str(os.getpid()).encode())
            os.close(handle)
            return True
        except FileExistsError:
            if is_running():
                return False
            LOCK.unlink(missing_ok=True)  # left by a runner that was ended
    return False


def command_for(entry: dict) -> list[str]:
    """A .ps1 script is run by PowerShell; anything else as it is."""
    command = list(entry["command"])
    # a relative program (".venv\Scripts\python.exe") means the one in the job's folder: on Windows, Popen
    # does not look for it there by itself
    if command and entry.get("cwd") and not Path(command[0]).is_absolute() and (Path(entry["cwd"]) / command[0]).exists():
        command[0] = str(Path(entry["cwd"]) / command[0])
    if command and command[0].lower().endswith(".ps1"):
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", *command]
    return command


def run(entry: dict) -> None:
    log = Path(entry["log"])
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')}  {entry['name']}\n"
                     f"    {' '.join(command_for(entry))}\n    in {entry['cwd']}\n\n")
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    try:
        process = detached(command_for(entry), cwd=Path(entry["cwd"]), log=log, env=env,
                           priority=entry.get("priority") or "below")
    except OSError as error:
        planned.update(entry["id"], state=FAILED, finished=time.time(), step=f"could not start: {error}")
        return
    planned.update(entry["id"], state=RUNNING, pid=process.pid, started=time.time(), step="")
    code = process.wait()
    with planned.edit() as entries:
        now = next((e for e in entries if e["id"] == entry["id"]), None)
        if now is not None:
            stopped = now.get("state") == planned.STOPPING
            now.update(state=STOPPED if stopped else DONE if code == 0 else FAILED, finished=time.time(),
                       exit_code=code, step="")
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')}  finished, exit code {code}\n")


INTERRUPTED = ("interrupted: it ended while the runner was restarted, so its result is unknown. Check its log, "
               "or run it again")


def exit_code_of(pid, started=None):
    """Wait for a process this runner did not start (an earlier runner did) and return its exit code. None when it
    can't be known: it already ended, its number now belongs to another program, or this isn't Windows.

    Windows keeps a process's exit code for anyone holding a handle to it, so a handle opened while it still runs
    is enough; psutil can't do this for a process that isn't our child."""
    if sys.platform != "win32" or not pid or not alive(pid):
        return None
    try:
        import psutil
        if started and abs(psutil.Process(pid).create_time() - started) > 60:
            return None  # the number was given to another program after the job ended
    except Exception:  # noqa: BLE001 - psutil missing, the process just ended, access denied
        return None
    import ctypes
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(0x1000 | 0x00100000, False, pid)  # QUERY_LIMITED_INFORMATION | SYNCHRONIZE
    if not handle:
        return None
    try:
        kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0xFFFFFFFF)  # until it ends
        code = ctypes.c_ulong()
        if kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)):
            return code.value
        return None
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def adopt(entry: dict) -> None:
    """A job left running by an earlier runner (it was ended, or the PC logged off): wait for it to end.

    Its real exit code is read when the job is still running (exit_code_of). When it had already ended, nobody saw
    how: it is recorded as FAILED, "interrupted", so it can be run again. (Until 2026-11-15 such jobs were marked
    done: two stage-2 batches cut off by restarts on 2026-11-13 showed "done" with 45 books never analysed.)"""
    code = exit_code_of(entry.get("pid"), entry.get("started"))
    while alive(entry.get("pid")):  # (only when the exit code couldn't be read: wait the old way)
        time.sleep(2)
    with planned.edit() as entries:
        now = next((e for e in entries if e["id"] == entry["id"]), {})
        if now.get("state") in (RUNNING, planned.STOPPING):
            if now["state"] == planned.STOPPING:
                now.update(state=STOPPED, finished=time.time(), step="")
            elif code is None:
                now.update(state=FAILED, finished=time.time(), step=INTERRUPTED)
            else:
                now.update(state=DONE if code == 0 else FAILED, finished=time.time(), exit_code=code, step="")
    if entry.get("log"):
        try:
            Path(entry["log"]).parent.mkdir(parents=True, exist_ok=True)
            with open(entry["log"], "a", encoding="utf-8") as handle:
                handle.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')}  "
                             + (f"finished, exit code {code}\n" if code is not None else "INTERRUPTED (result unknown)\n"))
        except OSError:
            pass  # a note in the log is a nicety: never stop the runner over it


def main() -> None:
    if not _lock():
        return
    try:
        while True:
            with planned.edit() as entries:
                planned.check_tracked(entries)
                orphan = next((e for e in entries if e.get("managed")
                               and e.get("state") in (RUNNING, planned.STOPPING)), None)
            if orphan:
                adopt(orphan)
                continue
            if planned.queue_paused():
                if not any(e.get("managed") and e.get("state") == WAITING for e in planned.load()):
                    return
                time.sleep(5)
                continue
            entries = planned.load()
            nxt = next((e for e in entries if e.get("managed") and e.get("state") == WAITING), None)
            if nxt is None:
                return
            reason = planned.blocked_by(nxt, entries) or memory_short()
            if reason:
                if nxt.get("step") != reason:
                    planned.update(nxt["id"], step=reason)
                time.sleep(CHECK_SECONDS)
                continue
            run(nxt)
    finally:
        if holder() == os.getpid():
            LOCK.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
