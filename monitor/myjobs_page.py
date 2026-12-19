"""The My work page: every job you started, in three parts - NOW (running, with progress and time left), WAITING
(grouped by queue, each in its own order: the GPU line first) and DONE / FAILED (the last 24 hours). Data comes from
sources/myjobs.py through collect.py; this file only draws. One tree, rows matched by id between refreshes, so
only rows that changed are touched. Right-click a row: Open log, Open folder."""

import os
import time
import tkinter as tk
from tkinter import ttk

from . import theme
from .model import DONE, FAILED, RUNNING, STOPPED, WAITING, Job
from .sources.myjobs import Board
from .util import duration, when

ICON = {"art": "✎", "voice": "♫", "sound": "♪", "3d": "◆", "render": "▶", "other": "●"}


def _bar(progress: float | None, width: int = 10) -> str:
    if progress is None:
        return ""
    progress = max(0.0, min(1.0, progress))
    full = round(progress * width)
    return "▰" * full + "▱" * (width - full) + f" {progress * 100:3.0f}%"


def _left(job: Job, now: float) -> str:
    if job.eta_minutes:
        return f"~{duration(job.eta_minutes * 60)} left"
    return f"for {duration(now - job.started)}" if job.started else ""


def _tag(job: Job) -> str:
    if job.state == FAILED or job.state in (STOPPED, "ended") and "unexpected" in job.step:
        return "failed"
    if job.state == RUNNING:
        return "quiet" if job.ref.get("quiet") else "running"
    if job.state == WAITING:
        return "waiting"
    return "done" if job.state == DONE else "ended"


def rows(board: Board, now: float | None = None) -> list[tuple[str, str, str, tuple, str]]:
    """(row id, parent id, text, (progress, time, note), tag) in display order. Kept apart from the drawing, so a
    test can check it without a window."""
    now = time.time() if now is None else now
    out = []

    def job_row(section: str, parent: str, job: Job):
        kind = job.ref.get("kind")
        icon = ICON.get(kind, "●") if kind else "■"
        note = " · ".join(x for x in (job.ref.get("gpu", ""), " ".join(str(job.step).split())) if x)
        if job.state == RUNNING:
            values = (_bar(job.progress), _left(job, now), note)
        elif job.state == WAITING:
            values = (_bar(job.progress) if job.progress else "", f"queued {when(job.started)}" if job.started else "",
                      note)
        else:
            took = f" ({duration(job.finished - job.started)})" if job.finished and job.started else ""
            mark = "✔" if job.state == DONE else "✖" if job.state == FAILED else "■"
            values = (mark + " " + str(job.state), f"{when(job.finished)}{took}", note)
        source = f"  [{job.source}]" if job.source else ""
        out.append((f"{section}:{job.id}", parent, f"{icon} {job.name}{source}", values, _tag(job)))

    out.append(("sec:now", "", f"NOW  ({len(board.now)})", ("", "", "" if board.now else "nothing running"), "head"))
    for job in board.now:
        job_row("now", "sec:now", job)
    count = sum(len(jobs) for _, jobs in board.waiting)
    out.append(("sec:wait", "", f"WAITING  ({count})", ("", "", "" if count else "nothing waiting"), "head"))
    for name, jobs in board.waiting:
        group = f"grp:{name}"
        out.append((group, "sec:wait", f"{name}  ({len(jobs)})", ("", "", "in this order"), "group"))
        for job in jobs:
            job_row("wait", group, job)
    out.append(("sec:done", "", f"DONE / FAILED, last 24 h  ({len(board.done)})", ("", "", ""), "head"))
    for job in board.done:
        job_row("done", "sec:done", job)
    return out


class MyJobsPage(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=theme.BG)
        self.app = app
        self.jobs: dict[str, Job] = {}
        self.shown: dict[str, tuple] = {}
        top = tk.Frame(self, bg=theme.BG)
        top.pack(fill="x", pady=(0, 6))
        tk.Frame(top, bg=theme.LASER, width=3, height=16).pack(side="left", padx=(0, 8))
        tk.Label(top, text="MY WORK", font=(theme.FONT, 9, "bold"), fg=theme.TEXT, bg=theme.BG).pack(side="left")
        tk.Label(top, text="everything you started: running, waiting, done", font=(theme.FONT, 8), fg=theme.MUTED,
                 bg=theme.BG).pack(side="left", padx=10)
        self.gpu = tk.Label(top, text="GPU: ...", font=(theme.MONO, 9, "bold"), fg=theme.LASER, bg=theme.BG)
        self.gpu.pack(side="right")
        box = ttk.Frame(self)
        box.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(box, columns=("progress", "time", "note"), show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="Job", anchor="w")
        self.tree.heading("progress", text="Progress", anchor="w")
        self.tree.heading("time", text="Time", anchor="w")
        self.tree.heading("note", text="What it is doing", anchor="w")
        self.tree.column("#0", width=380, minwidth=160, stretch=True, anchor="w")
        self.tree.column("progress", width=150, minwidth=80, stretch=False, anchor="w")
        self.tree.column("time", width=140, minwidth=70, stretch=False, anchor="w")
        self.tree.column("note", width=460, minwidth=120, stretch=True, anchor="w")
        for tag, colour in (("running", theme.GREEN), ("quiet", theme.AMBER), ("failed", theme.RED),
                            ("waiting", theme.TEXT), ("done", theme.MUTED), ("ended", theme.AMBER),
                            ("group", theme.MUTED)):
            self.tree.tag_configure(tag, foreground=colour)
        self.tree.tag_configure("head", foreground=theme.LASER, font=(theme.FONT, 9, "bold"))
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.menu = tk.Menu(self, tearoff=False)
        self.menu.add_command(label="Open log", command=lambda: self.open("log"))
        self.menu.add_command(label="Open folder", command=lambda: self.open("folder"))
        self.tree.bind("<Button-3>", self.right_click)
        self.tree.bind("<Double-1>", lambda e: self.open("log"))
        self.hint = tk.Label(self, text="Right-click a job: open its log or folder.  Background programs are on "
                                        "Details > Programs.", font=(theme.FONT, 8), fg=theme.DIM, bg=theme.BG,
                             anchor="w")
        self.hint.pack(fill="x", pady=(4, 0))

    def selected(self) -> Job | None:
        chosen = self.tree.selection()
        return self.jobs.get(chosen[0]) if chosen else None

    def right_click(self, event):
        row = self.tree.identify_row(event.y)
        if not row or row not in self.jobs:
            return
        self.tree.selection_set(row)
        job = self.jobs[row]
        self.menu.entryconfigure(0, state="normal" if job.log else "disabled")
        self.menu.entryconfigure(1, state="normal" if job.folder or job.log else "disabled")
        self.menu.tk_popup(event.x_root, event.y_root)

    def open(self, what: str):
        job = self.selected()
        if not job:
            return
        target = job.log if what == "log" else job.folder or (os.path.dirname(job.log) if job.log else None)
        if target and os.path.exists(target):
            os.startfile(target)

    def show(self, board: Board | None):
        if board is None:
            return
        if self.gpu.cget("text") != board.gpu_line:
            self.gpu.configure(text=board.gpu_line, fg=theme.LASER if board.gpu.holder else theme.MUTED)
        wanted = rows(board)
        self.jobs = {}
        for section, jobs in (("now", board.now), ("done", board.done)):
            self.jobs.update({f"{section}:{j.id}": j for j in jobs})
        for _, jobs in board.waiting:
            self.jobs.update({f"wait:{j.id}": j for j in jobs})
        keep = {r[0] for r in wanted}
        for iid in [i for i in self.shown if i not in keep]:
            if self.tree.exists(iid):
                self.tree.delete(iid)
            self.shown.pop(iid, None)
        position: dict[str, int] = {}
        for iid, parent, text, values, tag in wanted:
            index = position.get(parent, 0)
            position[parent] = index + 1
            row = (parent, index, text, values, tag)
            old = self.shown.get(iid)
            if old is None or not self.tree.exists(iid):
                self.tree.insert(parent, index, iid=iid, text=text, values=values, tags=(tag,), open=True)
            else:
                if old[2:] != row[2:]:  # only rows that changed are touched
                    self.tree.item(iid, text=text, values=values, tags=(tag,))
                if old[:2] != row[:2]:
                    self.tree.move(iid, parent, index)
            self.shown[iid] = row
