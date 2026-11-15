# Khaltron 9000: Analytics

[← Back to the README](../README.md) · [The whole window →](screenshots.md)

One click on **Analytics** (in the toolbar, the Start / control menu, or the tray menu) builds a page of your last 30
days and opens it in your browser in about 10 seconds. It shows how long Claude Code worked for you and on what, how
hard your CPU and graphics card worked, your idle time, and the background jobs your PC ran.

The page is one file on your own PC (`state/analytics/Khaltron Analytics.html`). The data, the chart library and the
fonts are all inside it, so it opens offline and **nothing is sent anywhere**.

> **The pictures below use made-up demo data** (an invented recipe website, space game and so on), so no one's real
> conversations are shown. Open [the demo page](demo/Khaltron%20Analytics%20(demo).html) yourself (download it and
> open it in a browser) to click around.

## The summary

A one-sentence summary, a day picker (or step through days with ◀ ▶ and the arrow keys, Esc for all days), and the
key numbers: hours Claude was busy, hours you were engaged (Claude busy + you reading and typing), idle time, prompts,
conversations, tool calls, background jobs, and average CPU and GPU load. Below it, the hours of each day.

![The top of the Analytics page: a summary sentence, a day picker, nine number cards, and a bar chart of hours per day split into Claude busy, you reading and typing, and idle](images/analytics-top.png)

## Through the day

Claude's busy minutes in each hour of the day, averaged over the days you worked, with the average CPU and GPU load
as lines on top.

![Bars of Claude's busy minutes per hour of the day, with yellow CPU and purple GPU lines](images/analytics-hours.png)

## When we work

Every day of the month as a row, every hour as a square: the brighter, the busier. Click a row to open that day.

![A heat map: 30 rows of days, 24 columns of hours, brighter cyan squares where Claude was busier](images/analytics-heat.png)

## One day, minute by minute

Pick a day and the PC's CPU and GPU load appear minute by minute, with the background jobs that were running shaded
behind them. Khaltron records this while it runs (one line a minute in `state/usage/`, kept 90 days).

![CPU and GPU load lines for one day, minute by minute, with a shaded band where a background job ran](images/analytics-minutes.png)

## What Claude worked on

Each conversation is filed under a project by its title and folder. The projects are your own: list them in
`config.json` as `"work_categories"` (see below).

![Horizontal bars: hours and prompts per project](images/analytics-projects.png)

## Background jobs and conversations

Every finished background job (from Khaltron's history) and every conversation with Claude, with its start and end,
prompts, busy minutes and tool calls.

![A table of background jobs with their start, end, length and state](images/analytics-jobs.png)

![A table of conversations with Claude: day, start, end, title, project, prompts, busy minutes, tool calls](images/analytics-sessions.png)

## How the time is counted

- **Claude busy**: from each prompt you send until Claude's last step of that turn (a pause of 10+ minutes inside a
  turn is Claude waiting on a background job, and doesn't count).
- **Engaged**: Claude busy, plus the gaps where you read and typed your next prompt (gaps under 15 minutes).
- **Idle**: breaks between engaged stretches that last under 2 hours. A longer gap means you were away.
- Several conversations at once are merged, so an hour never holds more than 60 busy minutes.

## Your own projects

By default conversations are sorted into a few general projects (Khaltron, games, websites, Claude setup, learning;
the rest are "Questions & other"). To use your own, add them to `config.json`, as `[name, pattern]` pairs where the
pattern is a [regular expression](https://docs.python.org/3/library/re.html) matched against the conversation's
title and folder (in lower case). The first match wins:

```json
"work_categories": [
    ["Recipe website", "recipe|cookbook"],
    ["Space shooter game", "space ?shooter|\\bboss\\b"]
]
```

## Make the demo yourself

```powershell
.venv\Scripts\python.exe tools\analytics_demo.py            # writes docs\demo\Khaltron Analytics (demo).html
.venv\Scripts\python.exe tools\analytics_demo.py --shots    # ... and these pictures (needs: pip install playwright)
```
