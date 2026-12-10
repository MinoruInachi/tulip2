"""amyload — a big sprite on the move beside a rising Juno chord, and
what every step of it costs the machine.

    run("amyload")          # from the prompt, or the launcher's Dev folder

It answers one question: WITH THE SCREEN BUSY, how much polyphony does
this build carry before the audio gives out — and what it does to the
frame rate on the way. `amybench` ramps Juno voices on an idle screen;
this ramps them under a 320x320 ARGB sprite bouncing round the app area
(two blends of its own area a frame, the compositor's real work), which
is the case a game is in. The block size is the variable it was
written to measure -- 256, 128 and 64 are all in BENCH.md now -- so
the header names the block this firmware was built with.

Every step holds an n-voice chord of patch 0 for HOLD frames and takes:

    load      amy_get_render_load(), sampled every frame: render time
              of the last block over the block budget. 1.0 = behind.
    blocks/s  c_amy.blocks() against the wall clock — the honest meter,
              because render_load cannot see a block that arrived LATE
              (BENCH.md 2026-08-12: PSRAM contention starves the render
              tasks at loads nowhere near 1.0). 44100 / block is keeping
              up; anything under is audible.
    cpu       surfer.cpu(): busy percent per core over the hold.
    fps       the host loop's frame period, entry to entry, from this
              app's own frame() — the number the sprite is felt at.
    tick/app  the split `tulip.profile` reports (surfer.tick() is
              compose PLUS the vsync wait; app is ui.tick()), so a slow
              frame can be blamed on the compositor or on Python.

The first row is the sprite STANDING STILL with no notes — the floor
everything else is measured against — and the second is the sprite
moving with no notes, which is the sprite's own price. AMY's overload
failsafe (silence-and-reset at a sustained 0.98) is disabled for the
run and restored after, amybench's bargain, so the ramp can be read
past the point the failsafe would otherwise have cut it off. The chord
stacks fourths from C1 at vel 0.2, amybench's chord, so the two
benches are comparable voice for voice.

The report prints as it goes (one line per step, so a serial reader
sees progress) and is written whole to `amyload_report.txt` in the
user drawer — a bench read from wherever you happen to be. Then the app
quits itself.

On a build whose driver has no render_load (web) the load column reads
`-` and the rest still measures. The knobs are module constants; on the
desktop `AMYLOAD_HOLD`, `AMYLOAD_STEP` and `AMYLOAD_MAX` in the
environment override them, which is what a quick headless smoke wants.
"""
import sys
import time

import surfer

import pysh
import synth
import ui

try:
    import c_amy
except ImportError:
    c_amy = None

W, H = ui.W, ui.APP_H

SPR = 320              # the sprite's side, px — even, the PPA's rule
VX, VY = 6, 2          # px a frame, both even
STEP = 4               # voices added per step
MAX_VOICES = 128       # four synths of amy's 32-voice ceiling
HOLD = 180             # frames measured per step, ~3 s at 60
SETTLE = 24            # frames after the chord lands, past the attack
RELEASE = 30           # frames after the chord lifts, past the tail
VEL = 0.2
PER_SYNTH = 32         # amy's MAX_VOICES_PER_INSTRUMENT; more abort()s
REPORT = "amyload_report.txt"

try:
    import os
    if hasattr(os, "getenv"):          # unix only; the device has no env
        HOLD = int(os.getenv("AMYLOAD_HOLD") or HOLD)
        STEP = int(os.getenv("AMYLOAD_STEP") or STEP)
        MAX_VOICES = int(os.getenv("AMYLOAD_MAX") or MAX_VOICES)
except Exception:      # noqa: BLE001 — a knob must not stop the bench
    pass

snd = synth.Group("amyload")


def _mirror():
    """True when the console already carries prints to serial (device),
    so echoing to both would say every line twice."""
    host = sys.modules.get("tulip")
    con = getattr(host, "console", None)
    return bool(getattr(con, "mirror", False))


def _echo(s):
    pysh.echo(s)
    if not _mirror():
        print(s, end="")


def _pct(v, p):
    """nearest-rank percentile of a sorted list (framebench's)."""
    if not v:
        return 0
    i = int(len(v) * p / 100.0)
    return v[min(i, len(v) - 1)]


def _art():
    """One 320x320 ARGB picture: a disc with rings and a bar across it.
    ARGB rather than opaque 565 on purpose — a game sprite has edges,
    and an alpha blit is the compositor's BLEND path, not its copy."""
    img = surfer.image_new(SPR, SPR, True)
    c = SPR // 2
    img.circle(c, c, c - 2, surfer.rgb(240, 96, 40))
    img.circle(c, c, c - 30, surfer.rgb(250, 200, 60))
    img.circle(c, c, c - 70, surfer.rgb(60, 160, 240))
    img.circle(c, c, c - 110, surfer.rgb(240, 240, 240))
    img.line(20, SPR - 20, SPR - 20, 20, surfer.rgb(20, 20, 40), 14)
    img.circle(c, c, 24, surfer.rgb(20, 20, 40))
    return img


class Amyload(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, surfer.rgb(24, 28, 48)))
        self.img = _art()
        self.x, self.y = 0, 0
        self.vx, self.vy = VX, VY
        self.spr = surfer.sprite(self.img, self.x, self.y)
        self.ui.add(self.spr)
        self.label = surfer.label("amyload: warming up", 10, 10,
                                  surfer.rgb(255, 255, 255), ui.FONT_MID)
        self.ui.add(self.label)

        self.synths = []
        self.voices = 0
        # the steps: sprite still, then 0, STEP, 2*STEP ... MAX_VOICES
        self.steps = [None] + list(range(0, MAX_VOICES + 1, STEP))
        self.step = 0
        self.phase = "on"
        self.left = 0
        self.rows = []
        self.done = False
        self.stop = False          # saturated: finish after this release
        self.loads = []
        self.walls = []
        self.prof = []
        self.last_us = None
        self.measuring = False

        lim = synth.limits()
        self.block = lim.get("block", 256)
        self.nominal = c_amy.limits().get("rate", 44100) / self.block
        self.hz = surfer.frame_rate(ui.HOST_FPS) or ui.HOST_FPS
        self.has_load = c_amy is not None and hasattr(c_amy, "render_load")
        if self.has_load and hasattr(c_amy, "set_render_load_threshold"):
            c_amy.set_render_load_threshold(0.0)     # failsafe off
        # the host's frame profiler, unless framebench already holds it
        self.host = sys.modules.get("tulip")
        self.prof_mine = False
        if self.host is not None and getattr(self.host, "profile", None) is None:
            self.host.profile = self._prof_cb
            self.prof_mine = True
        self.lines = []
        self._say("amyload: block %d (%.1f blocks/s nominal), panel %.1f Hz, "
                  "sprite %dx%d ARGB, patch 0, %d frames a step\n"
                  % (self.block, self.nominal, self.hz, SPR, SPR, HOLD))
        self._say(" voices  load avg   max  blocks/s   cpu%      fps  p90 ms"
                  "  worst   tick    app\n")

    # -- the numbers ----------------------------------------------------

    def _say(self, s):
        self.lines.append(s)
        _echo(s)

    def _prof_cb(self, t0, t1, t2, t3):
        if self.measuring:
            self.prof.append((time.ticks_diff(t1, t0),
                              time.ticks_diff(t3, t2)))

    def _ensure(self, n):
        while len(self.synths) * PER_SYNTH < n:
            self.synths.append(snd.Synth(polyphony=PER_SYNTH, patch=0))

    def _chord(self, n, on):
        self._ensure(n)
        for i in range(n):
            s = self.synths[i // PER_SYNTH]
            s.send(note=24 + (i * 5) % 72, vel=VEL if on else 0)

    def _begin(self):
        self.measuring = True
        self.loads = []
        self.walls = []
        self.prof = []
        self.last_us = None
        surfer.cpu()                     # reset the window
        self.b0 = c_amy.blocks() if c_amy else 0
        self.t0 = time.ticks_ms()

    def _end(self):
        self.measuring = False
        dt = time.ticks_diff(time.ticks_ms(), self.t0)
        bps = ((c_amy.blocks() - self.b0) * 1000.0 / dt) if (c_amy and dt) else 0.0
        cpu = surfer.cpu()
        walls = sorted(self.walls)
        n = len(walls)
        mean_wall = (sum(walls) / float(n)) if n else 0
        fps = (1e6 / mean_wall) if mean_wall else 0.0
        p90 = _pct(walls, 90) / 1000.0
        worst = _pct(walls, 99) / 1000.0
        tick = app = -1.0
        if self.prof:
            tick = sum(p[0] for p in self.prof) / (1000.0 * len(self.prof))
            app = sum(p[1] for p in self.prof) / (1000.0 * len(self.prof))
        if self.loads:
            lavg = sum(self.loads) / len(self.loads)
            lmax = max(self.loads)
        else:
            lavg = lmax = -1.0
        v = self.steps[self.step]
        row = dict(voices=v, load=lavg, lmax=lmax, bps=bps, cpu=cpu, fps=fps,
                   p90=p90, worst=worst, tick=tick, app=app)
        self.rows.append(row)
        self._say(self._fmt(row))
        return row

    def _fmt(self, r):
        name = "still" if r["voices"] is None else "%d" % r["voices"]
        load = ("%5.2f %5.2f" % (r["load"], r["lmax"])) if r["load"] >= 0 \
            else "    -     -"
        cpu = "/".join("%2.0f" % c for c in r["cpu"]) or "-"
        tick = ("%6.1f" % r["tick"]) if r["tick"] >= 0 else "     -"
        app = ("%6.1f" % r["app"]) if r["app"] >= 0 else "     -"
        return ("%7s   %s   %6.1f   %-7s %6.1f  %6.1f %6.1f %s %s\n"
                % (name, load, r["bps"], cpu, r["fps"], r["p90"],
                   r["worst"], tick, app))

    def _finish(self):
        rows = self.rows
        self._say("\namyload: summary\n")
        played = [r for r in rows if r["voices"] is not None]
        if played and played[0]["load"] >= 0:
            base = played[0]
            # least-squares slope of load over voices, below saturation
            pts = [(r["voices"], r["load"]) for r in played
                   if 0 <= r["load"] < 0.95]
            if len(pts) >= 2:
                n = len(pts)
                sx = sum(p[0] for p in pts)
                sy = sum(p[1] for p in pts)
                sxx = sum(p[0] * p[0] for p in pts)
                sxy = sum(p[0] * p[1] for p in pts)
                den = n * sxx - sx * sx
                if den:
                    slope = (n * sxy - sx * sy) / float(den)
                    self._say("  load per Juno voice: %.4f  (idle %.3f)\n"
                              % (slope, base["load"]))
            for thr in (0.5, 0.9, 1.0):
                hit = [r for r in played if r["load"] >= thr]
                if hit:
                    self._say("  load >= %.1f first at %d voices\n"
                              % (thr, hit[0]["voices"]))
        low = [r for r in played if r["bps"] < self.nominal * 0.95]
        if low:
            self._say("  blocks/s first under 95%% of nominal at %d voices "
                      "(%.1f of %.1f)\n"
                      % (low[0]["voices"], low[0]["bps"], self.nominal))
        else:
            self._say("  blocks/s held within 5% of nominal throughout\n")
        slow = [r for r in played if r["fps"] < self.hz * 0.9]
        if slow:
            self._say("  fps first under 90%% of the panel's at %d voices "
                      "(%.1f of %.1f)\n" % (slow[0]["voices"], slow[0]["fps"],
                                            self.hz))
        if rows and played:
            self._say("  fps: still %.1f, moving+0 voices %.1f, at %d voices %.1f\n"
                      % (rows[0]["fps"], played[0]["fps"],
                         played[-1]["voices"], played[-1]["fps"]))
        self._say("amyload: done\n")
        try:
            with open(REPORT, "w") as f:
                for s in self.lines:
                    f.write(s)
            self._say("amyload: written to %s\n" % REPORT)
        except OSError as e:
            self._say("amyload: could not write %s: %s\n" % (REPORT, e))

    # -- the hooks ------------------------------------------------------

    def frame(self):
        if self.done:
            return False
        now = time.ticks_us()
        if self.measuring:
            if self.last_us is not None:
                self.walls.append(time.ticks_diff(now, self.last_us))
            if self.has_load:
                self.loads.append(c_amy.render_load())
        self.last_us = now

        v = self.steps[self.step]
        if v is not None:                       # the still step sits
            self.x += self.vx
            self.y += self.vy
            if self.x <= 0 or self.x >= W - SPR:
                self.vx = -self.vx
                self.x = max(0, min(W - SPR, self.x))
            if self.y <= 0 or self.y >= H - SPR:
                self.vy = -self.vy
                self.y = max(0, min(H - SPR, self.y))
            self.spr.x_pos = self.x
            self.spr.y_pos = self.y

        if self.phase == "on":
            if v:
                self._chord(v, True)
            self.voices = v or 0
            self.label.set_text("amyload: %s voices, step %d/%d"
                                % ("still, 0" if v is None else v,
                                   self.step + 1, len(self.steps)))
            self.phase, self.left = "settle", SETTLE
        elif self.phase == "settle":
            self.left -= 1
            if self.left <= 0:
                self._begin()
                self.phase, self.left = "measure", HOLD
        elif self.phase == "measure":
            self.left -= 1
            if self.left <= 0:
                row = self._end()
                if v:
                    self._chord(v, False)
                self.phase, self.left = "release", RELEASE
                if (row["load"] >= 1.0 or row["bps"] < self.nominal * 0.75):
                    self._say("amyload: saturated at %d voices\n" % v)
                    self.stop = True
        elif self.phase == "release":
            self.left -= 1
            if self.left <= 0:
                self.step += 1
                if self.stop or self.step >= len(self.steps):
                    self._finish()
                    self.done = True
                    return False
                self.phase = "on"
        return True

    def activate(self):
        snd.unmute()

    def deactivate(self):
        snd.mute()

    def closing(self):
        if self.prof_mine and self.host is not None:
            self.host.profile = None
        if self.has_load and hasattr(c_amy, "set_render_load_threshold"):
            c_amy.set_render_load_threshold(0.98)    # the shipped default
        snd.release()


Amyload().present()
if __name__ == "__main__":
    ui.run_standalone()
