"""Make the README's pictures of the window (2026-11-15): the whole window, and the header in its three looks.

Run:  .venv\\Scripts\\python.exe tools\\screenshots.py   (from the job monitor folder; writes docs/images/)

It builds its own copy of the window (like tests/test_window.py), reads the PC once, then paints the header as it
looks in monitor mode, gaming mode and development mode. Only the LOOK changes: no job is frozen, no priority or
power setting is touched, no sound plays, and the mode switch files are never written.
The pictures show this PC's real programs and jobs: look at them before you publish them."""

import sys
import time
import tkinter as tk
from pathlib import Path

from PIL import ImageGrab

HOME = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOME))

from monitor import autogame, hunter, sound, ui  # noqa: E402
from monitor.collect import collect  # noqa: E402

OUT = HOME / "docs" / "images"
WIDTH, HEIGHT = 1280, 900


def wait(root: tk.Tk, seconds: float):
    """Let the window run (animations, the gaming sequence) for a while."""
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.02)


def grab(widget, name: str):
    widget.update()
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    picture = ImageGrab.grab((x, y, x + widget.winfo_width(), y + widget.winfo_height()), all_screens=True)
    picture.save(OUT / name, optimize=True)
    print("wrote", OUT / name, picture.size)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # a copy that only looks: no background thread, no mode recovery, no auto gaming mode, silent
    ui.App.reader = lambda self: None
    ui.App.recover_modes = lambda self: None
    ui.App.freeze_for_game = lambda self, *a, **k: None
    autogame.enabled = lambda: False
    sound.play_gaming = sound.play_dev = lambda *a, **k: False

    root = tk.Tk()
    root.geometry(f"{WIDTH}x{HEIGHT}+40+20")
    root.attributes("-topmost", True)  # nothing may cover it while it is photographed
    app = ui.App(root, tray=None)
    app.visible = True
    app.draw(collect(True))
    app.show_view("Overview")
    wait(root, 3)

    grab(root, "full-ui.png")  # (no Details picture: its Programs table lists everything installed on the PC)

    header: hunter.KhaltronHeader = app.header
    wait(root, 1)
    grab(header, "header-monitor.png")

    header.set_dev(True)            # yellow: the look only (devmode.turn_on is never called)
    wait(root, 2)
    grab(header, "header-dev.png")
    header.set_dev(False)
    wait(root, 1)

    header.engage(user=False)       # red: the gaming sequence plays to 'locked'; user=False means nothing is frozen
    wait(root, 7)
    grab(header, "header-gaming.png")
    root.destroy()


if __name__ == "__main__":
    main()
