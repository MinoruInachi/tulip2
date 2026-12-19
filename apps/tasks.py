"""tasks — what this machine is running, and what it costs.

    run("tasks")            # or the launcher's Dev folder

Two lists and a graph. LEFT: every Tulip app alive right now, from
`ui.apps()` in start order — the bar's name, its second line, a `*` on
the one on screen and `game` on one holding the frame-rate lock.
RIGHT: every FreeRTOS task, from `c_panel.tasks()`, with its core, its
priority, its state and the share of ONE core it took over the last
sample — the difference of its run-time counter over the wall clock,
which is how `surfer.cpu()` derives the idle share, per task. BELOW: a
rolling graph of the last two minutes — both cores' busy percent in
white, and the busiest tasks as coloured lines named in the legend,
so a task that wakes up and takes a core is a line that climbs.

Sampled every 500 ms by an app timer (`self.ui.every`), so it stops
counting when it is backgrounded and never costs the frame path. THE
GRAPH IS A RING, audioview's shape: one four-pixel column is written
into the image per sample -- a strip cleared, three grid ticks, one
short line per series from the previous value to the new one -- and a
`surfer.layer` with `fast_scroll` moves its offset so the newest column
sits at the right edge. Nothing is damaged and nothing is redrawn. The
first cut redrew the WHOLE history as polylines every sample, and on
the P4 a polyline costs per pixel and per point: mp_task's own share
climbed from 12% to 90% as two minutes of history filled in, which is
the monitor becoming the load it was watching (reported from the bench
2026-09-15). A sample costs the same at minute ten as at second one.

It exists because 2026-09-15's USB-audio crackle was a task holding a
core off another and nothing on the machine could name it; the same
question — "what is running, and who has the CPU" — is the first one
anybody asks about a slow frame. On a build with no `c_panel` (the
desktop, web) the task panel says so and the graph carries what
`surfer.cpu()` reports for the host process.
"""
import time

import surfer

import ui

try:
    import c_panel
    if not hasattr(c_panel, "tasks"):
        c_panel = None
except ImportError:
    c_panel = None

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen

C_BG = surfer.rgb(14, 16, 22)
C_PANEL = surfer.rgb(20, 23, 32)
C_INK = surfer.rgb(226, 231, 242)
C_DIM = surfer.rgb(126, 136, 160)
C_HEAD = surfer.rgb(244, 204, 122)
C_HERE = surfer.rgb(146, 196, 255)
C_GRID = surfer.rgb(40, 46, 62)
C_CORE0 = surfer.rgb(255, 255, 255)
C_CORE1 = surfer.rgb(190, 196, 210)
# one colour per task, handed out on first sight and kept for the session
PALETTE = (surfer.rgb(255, 99, 71), surfer.rgb(80, 200, 120),
           surfer.rgb(96, 160, 255), surfer.rgb(255, 200, 60),
           surfer.rgb(210, 110, 255), surfer.rgb(60, 220, 220),
           surfer.rgb(255, 140, 200), surfer.rgb(180, 180, 80))

PERIOD_MS = 500          # a sample every half second
PX_PER_SAMPLE = 4        # so a 1000 px graph holds ~2 minutes
LINES = 6                # tasks drawn and named, the busiest first
STATE = {0: "run", 1: "ready", 2: "block", 3: "susp", 4: "gone"}
PAD = F(10)


class Tasks(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        cell = surfer.font(ui.FONT_MONO)
        cw, ch = cell.cell_w, cell.cell_h
        top = PAD + F(28)

        # LEFT: the apps. A third of the width, the bar name and the
        # second line side by side.
        self.acols = max(20, (W // 3 - 2 * PAD) // cw)
        rows = max(6, min(14, (H // 2 - top) // ch))
        self.rows = rows
        self.ui.add(surfer.label("Tulip apps", PAD, PAD, C_HEAD, ui.FONT_MID))
        self.agrid = surfer.textgrid(self.acols, rows, C_INK, C_PANEL, ui.FONT_MONO)
        self.agrid.x_pos, self.agrid.y_pos = PAD, top
        self.ui.add(self.agrid)

        # RIGHT: the tasks, the rest of the width.
        tx = PAD + self.acols * cw + 2 * PAD
        self.tcols = max(30, (W - tx - PAD) // cw)
        self.ui.add(surfer.label("FreeRTOS tasks  (share of one core, last %d ms)"
                                 % PERIOD_MS, tx, PAD, C_HEAD, ui.FONT_MID))
        self.tgrid = surfer.textgrid(self.tcols, rows, C_INK, C_PANEL, ui.FONT_MONO)
        self.tgrid.x_pos, self.tgrid.y_pos = tx, top
        self.ui.add(self.tgrid)

        # BELOW: the graph, a RING image behind a wrap-scrolling layer.
        gy = top + rows * ch + PAD + F(22)
        self.gw, self.gh = W - 2 * PAD, max(60, H - gy - PAD)
        self.gw -= self.gw % PX_PER_SAMPLE          # whole columns, so the wrap lands on one
        self.ui.add(surfer.label("CPU  white: cores busy %   colours: the busiest tasks",
                                 PAD, gy - F(22), C_HEAD, ui.FONT_MID))
        # the cores' own busy figure, retitled per sample: a label rather
        # than a grid column, because it is one number per core and the
        # task grid's header has no room to spare on a narrow screen
        self.busy = surfer.label("", PAD + self.gw - F(260), gy - F(22), C_INK, ui.FONT_MID)
        self.ui.add(self.busy)
        self.img = surfer.image_new(self.gw, self.gh, 0)
        self.img.fill(C_BG)
        for q in (25, 50, 75):
            self.img.fill(C_GRID, 0, self._gy(q), self.gw, 1)
        self.lay = surfer.layer(self.img, PAD, gy, self.gw)
        self.lay.fast_scroll(True)
        self.ui.add(self.lay)
        self.cursor = 0
        self.prev = {}               # series -> last y drawn, for the segment
        self.prev_drawn = set()
        # the legend: a swatch and a name per line, over the graph's
        # top-LEFT corner -- the oldest samples, since the newest land at
        # the right edge and are what you are watching. Rects recolour
        # and labels retitle; nothing is rebuilt.
        self.legend = []
        lx = PAD + F(8)
        for i in range(LINES):
            r = surfer.rect(lx, gy + F(6) + i * F(18), F(12), F(12),
                            C_PANEL)
            l = surfer.label("", lx + F(18), gy + F(4) + i * F(18), C_INK,
                             ui.FONT_SMALL)
            self.ui.add(r)
            self.ui.add(l)
            self.legend.append((r, l))

        self.colours = {}
        self.last = {}               # name -> runtime counter
        self.last_us = time.ticks_us()
        surfer.cpu()                 # start its window
        if c_panel is not None:
            self.last = {t[0]: t[3] for t in c_panel.tasks()}
        self.ui.every(PERIOD_MS, self.sample)
        self.draw_apps()             # the list is instant; the first
                                     # counter window is the timer's, a
                                     # sample taken now would be a few
                                     # milliseconds wide and read 100%

    # -- the apps ------------------------------------------------------

    def _put(self, grid, cols, y, s, fg, bg=C_PANEL):
        s = s[:cols]
        grid.set_cells(0, y, s + " " * (cols - len(s)), fg, bg)

    def draw_apps(self):
        cur = ui.current()
        apps = ui.apps()
        self._put(self.agrid, self.acols, 0, "  %-14s %s" % ("app", "second line"), C_DIM)
        y = 1
        for scr in apps:
            if y >= self.rows:
                break
            mark = "*" if scr is cur else " "
            extra = "game" if getattr(scr, "game", False) else ""
            line = "%s %-14s %s" % (mark, scr.name[:14],
                                   (scr.subtitle or extra)[:self.acols - 18])
            self._put(self.agrid, self.acols, y, line,
                      C_HERE if scr is cur else C_INK)
            y += 1
        if y < self.rows:
            self._put(self.agrid, self.acols, y,
                      "  %d running, ceiling %d" % (len(apps), ui.MAX_APPS), C_DIM)
            y += 1
        while y < self.rows:
            self._put(self.agrid, self.acols, y, "", C_INK)
            y += 1

    # -- the tasks -----------------------------------------------------

    def _colour(self, name):
        c = self.colours.get(name)
        if c is None:
            c = PALETTE[len(self.colours) % len(PALETTE)]
            self.colours[name] = c
        return c

    def sample(self):
        now = time.ticks_us()
        dt = time.ticks_diff(now, self.last_us)
        self.last_us = now
        cores = tuple(surfer.cpu())
        shares = {}
        rows = []
        if c_panel is not None and dt > 0:
            cur = {}
            for name, core, prio, rt, state in c_panel.tasks():
                cur[name] = rt
                prev = self.last.get(name)
                pct = (100.0 * (rt - prev) / dt) if prev is not None else 0.0
                if pct < 0:
                    pct = 0.0
                shares[name] = pct
                rows.append((pct, name, core, prio, state))
            self.last = cur
        rows.sort(reverse=True)
        self.draw_apps()
        self.draw_tasks(rows, cores)
        self.draw_graph(cores, shares)
        return True

    def draw_tasks(self, rows, cores):
        g, cols = self.tgrid, self.tcols
        self.busy.set_text("  ".join("core %d %3.0f%%" % (i, c) for i, c in enumerate(cores)))
        self._put(g, cols, 0, "%-18s core prio  state    %%" % "task", C_DIM)
        y = 1
        if c_panel is None:
            self._put(g, cols, y, "  FreeRTOS tasks are a device thing;", C_DIM)
            self._put(g, cols, y + 1, "  here the graph is this process's CPU", C_DIM)
            y += 2
        for pct, name, core, prio, state in rows:
            if y >= self.rows:
                break
            idle = name.startswith("IDLE")
            line = "%-18s %4s %4d  %-6s %5.1f" % (
                name[:18], "-" if core < 0 else str(core), prio,
                STATE.get(state, str(state)), pct)
            self._put(g, cols, y, line, C_DIM if idle else C_INK)
            y += 1
        while y < self.rows:
            self._put(g, cols, y, "", C_INK)
            y += 1

    def _gy(self, pct):
        """a percent's row in the graph, 0 at the foot"""
        return self.gh - 1 - int((self.gh - 2) * min(100.0, max(0.0, pct)) / 100.0)

    def draw_graph(self, cores, shares):
        img, gw, gh, px = self.img, self.gw, self.gh, PX_PER_SAMPLE
        cur = self.cursor
        img.fill(C_BG, cur, 0, px, gh)
        for q in (25, 50, 75):
            img.fill(C_GRID, cur, self._gy(q), px, 1)
        # the busiest tasks of THIS sample, then the cores over them
        top = sorted(((p, nm) for nm, p in shares.items()
                      if not nm.startswith("IDLE")), reverse=True)[:LINES]
        series = [(nm, p, self._colour(nm)) for p, nm in top]
        for k, c in enumerate(cores):
            series.append(("core%d" % k, c, C_CORE0 if k == 0 else C_CORE1))
        drawn = set()
        for nm, p, c in series:
            y1 = self._gy(p)
            # a series that was not drawn last sample starts flat: a
            # segment from a stale y would be a spike that never happened
            y0 = self.prev.get(nm, y1) if nm in self.prev_drawn else y1
            img.line(cur, y0, cur + px - 1, y1, c, 2)
            self.prev[nm] = y1
            drawn.add(nm)
        self.prev_drawn = drawn
        for i, (r, l) in enumerate(self.legend):
            if i < len(top):
                p, nm = top[i]
                r.set_color(self._colour(nm))
                r.hidden = False
                l.set_text("%s %.0f%%" % (nm, p))
            else:
                r.hidden = True
                l.set_text("")
        self.cursor = (cur + px) % gw
        self.lay.set_offset(self.cursor)     # newest column at the right edge

    def frame(self):
        return True


Tasks().present()
if __name__ == "__main__":
    ui.run_standalone()
