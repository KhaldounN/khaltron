# Khaltron 9000: the whole window

[← Back to the README](../README.md) · [Analytics page →](analytics.md)

## The full window

The **Overview** (the view Khaltron opens with): the header with the raccoon watching your six busiest programs, the
toolbar, four cards (RAM, CPU, GPU and your background jobs), the jobs running now with their progress and time left,
and the next jobs in the queue. This picture was taken on a busy PC, so the memory warning is real.

![Khaltron 9000's whole window, Overview: header, toolbar, RAM / CPU / GPU / jobs cards, two running jobs with progress bars, and the next three jobs in the queue](images/full-ui.png)

## The header's three looks

The header changes with the mode Khaltron is in. The robot, its eyes, its scan beams, the six program cards and
the text all follow the mode's colour.

### Monitor mode (cyan): watching

The usual look. The raccoon looks from card to card; every card says **MONITORED**.

![The header in monitor mode: a cyan-lit mechanical raccoon on a ledge, three program cards on each side marked MONITORED](images/header-monitor.png)

### Gaming mode (red): hunting

Switched on with the **GAMING MODE** button, Ctrl+Alt+G, or automatically when a game starts. The picture turns red
and pushes in, the eyes glow red, and the raccoon locks onto each background app it pauses: those cards say
**PAUSED**, the apps it leaves alone say **SPARED**.

![The header in gaming mode: the raccoon lit red with glowing red eyes, the cards marked PAUSED, and an EXIT GAMING MODE button](images/header-gaming.png)

### Development mode (yellow): your work first

Switched on with the **DEV MODE** button or Ctrl+Alt+D. The picture takes an amber grade and the line under the name
reads "DEV MODE // YOUR WORK FIRST".

![The header in development mode: the raccoon lit amber-yellow, the DEV MODE: ON button highlighted in yellow](images/header-dev.png)

---

These pictures are made by `tools/screenshots.py`. It builds its own copy of the window and only changes the
header's look: nothing is frozen, no setting is changed and no sound plays.
