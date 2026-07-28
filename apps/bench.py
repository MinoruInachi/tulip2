# Canned parallax benchmark — the yardstick for comparing one board
# against another (P4 rev v1.x vs the P4X rev v3.1).
#
#   import bench          # full run, ~40 s
#   bench.run(frames=300) # shorter
#
# Two things make the number comparable across boards:
#
#  1. NO VSYNC. parallax normally locks to 30 fps, which would report
#     "30" on any board fast enough and hide the difference entirely.
#     frame_rate(0) unlocks, so we measure how fast frames actually
#     compose and present.
#  2. NO HUMAN. parallax already has a `parallax_auto` hook — a module
#     with drive(frame, pad) that writes the controller itself. We
#     install one from a fixed script, so both boards fly the exact same
#     path, fire at the same frames, and hit the same worst cases. Hand
#     flying is not reproducible and would make min/max noise.
#
# The script deliberately sweeps the ship across the full x range: frame
# cost tracks x (the layers scroll faster on the right, and a wider band
# shift costs more), so a run parked in one spot would report a tighter
# spread than the game really has.
import gc
import sys
import time

import surfer


def ui_host_fps():
    import ui
    return ui.HOST_FPS


WARMUP = 30        # frames dropped: first-frame full-screen damage, GC settling
FRAMES = 600       # measured frames


class _Auto:
    """Stands in for the `parallax_auto` module parallax imports."""

    def __init__(self, warmup, frames):
        self.warmup = warmup
        self.total = warmup + frames
        self.us = []
        self.last = 0
        self.calls = 0
        self.panel_hz = 0.0

    def drive(self, f, pad):
        # Unlock vsync on the FIRST DRIVEN FRAME, not at construction:
        # parallax calls frame_rate(30) inside main(), which runs after we
        # install this hook but before the first drive(). Unlocking any
        # earlier just gets overwritten and the bench silently reports a
        # flat 30 fps on every board.
        if not self.panel_hz:
            self.panel_hz = surfer.frame_rate(0)
        self.calls += 1
        # ---- canned stick/fire script (pure function of frame number) ----
        # x: full sweep right-and-back so every scroll speed is covered.
        # y: a faster bob, so vertical damage overlaps the layer shift.
        # fire: on for 2 of every 3 frames — the laser stream is the
        # heaviest regular load, but leaving a gap lets the pool drain.
        p = f % 240
        x = (p / 120.0) if p < 120 else (2.0 - p / 120.0)   # 0->1->0
        pad.set_stick(0, x * 2.0 - 1.0, ((f % 60) / 30.0 - 1.0) * 0.8)
        pad.set_buttons(surfer.BTN_A if (f % 3) else 0)

        # ---- sampling ----
        # sample on drive-call count, not parallax's frame number: they are
        # not always 1:1, and pacing the run off someone else's counter
        # makes the sample count vary between boards.
        now = time.ticks_us()
        if self.last and self.calls > self.warmup:
            self.us.append(time.ticks_diff(now, self.last))
        self.last = now
        if self.calls >= self.total:
            raise _Done()


class _Done(Exception):
    pass


def _getenv(name):
    try:
        import os
        return os.getenv(name)
    except (ImportError, AttributeError):
        return None


def _pct(sorted_us, q):
    if not sorted_us:
        return 0
    i = int(len(sorted_us) * q)
    return sorted_us[min(i, len(sorted_us) - 1)]


def _report(auto):
    us = auto.us
    if not us:
        print("bench: no samples")
        return None
    s = sorted(us)
    n = len(us)
    avg = sum(us) / n

    def fps(u):
        return 1000000.0 / u if u else 0.0

    print("")
    print("=== parallax, no vsync, %d frames (panel %.1f Hz) ===" % (n, auto.panel_hz))
    print("  (%d drive calls, target %d, %d warmup dropped)"
          % (auto.calls, auto.total, auto.warmup))
    if auto.calls < auto.total:
        print("  *** TRUNCATED: the loop stopped early, so this run is NOT")
        print("  *** comparable to a full one. Do not put it in a table.")
    print("            fps      ms")
    print("  min     %6.1f  %6.2f" % (fps(s[-1]), s[-1] / 1000.0))
    print("  p5      %6.1f  %6.2f" % (fps(_pct(s, 0.95)), _pct(s, 0.95) / 1000.0))
    print("  median  %6.1f  %6.2f" % (fps(_pct(s, 0.50)), _pct(s, 0.50) / 1000.0))
    print("  mean    %6.1f  %6.2f" % (fps(avg), avg / 1000.0))
    print("  p95     %6.1f  %6.2f" % (fps(_pct(s, 0.05)), _pct(s, 0.05) / 1000.0))
    print("  max     %6.1f  %6.2f" % (fps(s[0]), s[0] / 1000.0))
    cpu = surfer.cpu()
    if cpu:
        print("  cpu     " + " / ".join("%.0f%%" % c for c in cpu))
    # one line that is easy to diff between two boards
    print("  SUMMARY min=%.1f avg=%.1f max=%.1f fps  (%.2f/%.2f/%.2f ms)"
          % (fps(s[-1]), fps(avg), fps(s[0]),
             s[-1] / 1000.0, avg / 1000.0, s[0] / 1000.0))
    return {"min": fps(s[-1]), "avg": fps(avg), "max": fps(s[0]),
            "median": fps(_pct(s, 0.50)), "n": n}


def blits(reps=40):
    """Second phase: compose cost vs damaged AREA.

    parallax fps alone cannot say WHY a board is faster — rev v3.1 raises
    the CPU 360->400 MHz *and* widens the PPA/2D-DMA block 8x8 -> 32x32.
    This isolates the blit path: one sprite, one full-size damage rect per
    tick, timed at several areas. If the block change matters, the large
    areas get cheaper while the small ones (dominated by the ~85 us
    per-op setup floor) stay put.

    DEVICE ONLY. On the P4 this is meaningful because present never
    blocks (three buffers, one is always free) and frame_rate(0) skips
    the vsync wait entirely, so tick() time is real work. On desktop the
    SDL hal presents with vsync, so every row comes back at the display
    period (~8.33 ms at 120 Hz) no matter the area — flat numbers there
    mean "vsync", not "free".
    """
    surfer.frame_rate(0)
    root = surfer.screen()
    scene = surfer.group(0, 0)
    root.add(scene)
    print("")
    print("=== compose cost vs damaged area ===")
    print("      size      us/frame   us/kpx")
    for w, h in ((64, 64), (128, 128), (256, 256), (512, 512), (1024, 600)):
        img = surfer.image_new(w, h)
        img.fill(surfer.rgb(90, 140, 210))
        spr = surfer.sprite(img, 0, 0)
        scene.add(spr)
        surfer.tick()
        t0 = time.ticks_us()
        for _ in range(reps):
            spr.damage()
            surfer.tick()
        dt = time.ticks_diff(time.ticks_us(), t0) / reps
        kpx = (w * h) / 1000.0
        print("  %4dx%-4d  %8.1f   %6.2f" % (w, h, dt, dt / kpx))
        spr.detach()
        img.destroy()
        gc.collect()
    scene.detach()
    # hand pacing back: frame_rate(0) above means UNCAPPED, and leaving it
    # there makes tulip's loop spin a core at thousands of empty ticks
    surfer.frame_rate(ui_host_fps())


def run(frames=FRAMES, warmup=WARMUP, area=True):
    auto = _Auto(warmup, frames)
    sys.modules["parallax_auto"] = auto      # parallax imports this
    sys.modules.pop("parallax", None)        # so a re-run re-enters main()
    gc.collect()
    print("bench: %d warmup + %d measured frames, vsync off..." % (warmup, frames))

    # parallax screenshots and RETURNS at its frame 75 when SURF_SHOT is
    # set, which truncates the run. There is no device env so this only
    # bites on desktop, and MicroPython's os is read-only so we cannot
    # patch getenv — say so up front, and the completeness check below
    # catches it either way.
    if _getenv("SURF_SHOT"):
        print("bench: WARNING SURF_SHOT is set — parallax will stop itself")
        print("bench:         at frame 75. Unset it for a valid run.")
    # Under the app model an app BUILDS AND RETURNS -- it does not run a
    # loop of its own -- so importing parallax no longer produces frames
    # and this used to report "no samples". Drive the host loop here
    # instead, exactly as tulip.py does, until the autopilot has its
    # count and raises _Done. Safe from the on-screen REPL too: the host
    # loop is blocked inside this call, so nothing double-ticks.
    import ui
    try:
        import parallax                      # builds its screen, returns
        limit = (warmup + frames) * 4 + 600   # backstop, never reached
        for _ in range(limit):
            # BOTH halves, in tulip.py's order. surfer.tick() is the
            # compositor and the present; ui.tick() is only the active
            # app's frame. Driving ui.tick() alone composites NOTHING and
            # reports thousands of empty "frames" a second.
            if not surfer.tick():
                break
            ui.tick()
        print("bench: WARNING autopilot never finished -- frame cap hit")
    except _Done:
        pass
    finally:
        sys.modules.pop("parallax_auto", None)
    r = _report(auto)
    if area:
        blits()
    return r


def _env(name, default):
    """BENCH_FRAMES / BENCH_AREA let the desktop run a short harness check
    without editing the file. No getenv on the device: defaults win there."""
    try:
        import os
        v = os.getenv(name)
        return int(v) if v is not None else default
    except (ImportError, AttributeError, ValueError):
        return default


run(frames=_env("BENCH_FRAMES", FRAMES), area=bool(_env("BENCH_AREA", 1)))
