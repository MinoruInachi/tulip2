"""Where a frame's milliseconds actually go, in the REAL host loop.

    import framebench
    framebench.watch()          # 300 frames of whatever is on screen
    framebench.blit()           # ...and a full-screen blit as a control

**A WAIT AND A COST LOOK IDENTICAL IN A TOTAL**, and that is the whole
reason this exists. `surfer.tick()` measures ~16.5 ms on the P4X with
nothing damaged — and almost all of it is `wait_frame` sleeping on one
vsync, because the host paces itself to `ui.HOST_FPS`. An app that then
spends 17 ms of its own is NOT taking 33 ms a frame: the wait collapses
the moment there is work, since `h_wait_frame` re-anchors and returns
immediately once the vsync it was waiting for has already gone by.

Or so the source says. This measures it, because that reasoning has
been wrong here before.

Four stamps a frame, from `tulip.profile`:

    wall   entry to entry — the only number that is the frame rate
    tick   surfer.tick(): compose + present + the vsync wait
    poll   MIDI, wifi, clock, tasks, net
    app    ui.tick() — the chrome, then the app's own frame()

The report gives mean and the tail (p50/p90/max), because a mean hides
exactly the frames you feel. `bench` is the other measurement and a
different question: it takes the pacing OFF and asks how fast frames
compose. This one leaves everything exactly as it runs.

Printing goes to the glass AND to stdout, the same mirroring the crash
handler does and for the same reason: a bench is read from wherever you
happen to be, and on this machine that is the panel about as often as it
is a serial terminal.
"""

import time

import surfer

import pysh
import ui

FRAMES = 300           # ~5 s at 60 fps: long enough for a tail, short
                       # enough that nobody wonders if it hung
WARMUP = 15            # the first frames after arming carry the damage
                       # of whatever put this on screen

_run = [None]          # [frames wanted, samples] while collecting


def _echo(s):
    pysh.echo(s)
    print(s, end="")        # ...and the serial console, which is where
                            # a bench is usually being read from


def _pct(v, p):
    """The p-th percentile of a sorted list, nearest-rank.

    Nearest-rank rather than interpolated because these are frame times
    and there is no such thing as half a frame; and MicroPython has no
    statistics module to borrow one from.
    """
    if not v:
        return 0
    i = int(len(v) * p / 100.0)
    return v[min(i, len(v) - 1)]


def _report(rows):
    """rows: (wall, tick, poll, app) in microseconds."""
    n = len(rows)
    if n < 2:
        _echo("framebench: nothing collected\n")
        return
    walls = sorted(r[0] for r in rows)
    cols = ("wall", "tick", "poll", "app")
    _echo("framebench: %d frames\n" % n)
    _echo("             mean     p50     p90     max\n")
    for i, name in enumerate(cols):
        v = sorted(r[i] for r in rows)
        mean = sum(v) / float(n)
        _echo("  %-5s %7.2f %7.2f %7.2f %7.2f\n"
              % (name, mean / 1000.0, _pct(v, 50) / 1000.0,
                 _pct(v, 90) / 1000.0, _pct(v, 99) / 1000.0))
    mean_wall = sum(walls) / float(n)
    _echo("  fps    mean %.1f   worst %.1f   best %.1f\n"
          % (1e6 / mean_wall, 1e6 / _pct(walls, 99), 1e6 / walls[0]))
    # ...and the one sentence the table is for. `tick` is compose PLUS
    # the vsync wait and Python cannot see inside it, but the verdict
    # does not need to: if wall sits on the panel period then the loop
    # is PACED and whatever tick contains is mostly sleep — there is
    # nothing to optimise, the machine is waiting for the glass. If wall
    # is meaningfully above it, the loop is WORK-BOUND and every
    # millisecond in the table is real.
    #
    # Note where a full-screen compose lands: in `tick`, not in `app`.
    # An app's frame only DAMAGES; the compositor does the work at the
    # top of the next one. A big `tick` next to a small `app` is drawing
    # the app asked for, not overhead.
    hz = surfer.frame_rate(ui.HOST_FPS)     # what is actually in force
    period = 1e6 / hz if hz else 0
    _echo("  panel  %.1f Hz (period %.2f ms)\n" % (hz, period / 1000.0))
    if period and mean_wall < period * 1.05:
        _echo("  -> PACED: the loop is waiting for the panel, "
              "%.2f ms a frame spare\n" % ((period - mean_wall) / 1000.0))
    else:
        _echo("  -> WORK-BOUND: %.2f ms a frame over the panel's period\n"
              % ((mean_wall - period) / 1000.0))


def _collect(t0, t1, t2, t3):
    st = _run[0]
    if st is None:
        return
    want, rows, last = st
    if last is not None:
        rows.append((time.ticks_diff(t0, last),
                     time.ticks_diff(t1, t0),
                     time.ticks_diff(t2, t1),
                     time.ticks_diff(t3, t2)))
    st[2] = t0
    if len(rows) >= want + WARMUP:
        stop()
        _report(rows[WARMUP:])


def watch(frames=FRAMES):
    """Measure the app on screen for `frames` frames, then report.

    Returns at once — the collecting happens in the host's own loop and
    the report prints itself when it is done. That is not a convenience:
    an app's frame only runs because the host called it, so a bench that
    blocked here would measure a machine with nothing running.
    """
    import sys
    host = sys.modules.get("tulip")
    if host is None:
        _echo("framebench: no host (run this under tulip)\n")
        return
    _run[0] = [frames, [], None]
    host.profile = _collect
    _echo("framebench: %d frames...\n" % frames)


def stop():
    import sys
    host = sys.modules.get("tulip")
    if host is not None:
        host.profile = None
    _run[0] = None


def blit(frames=FRAMES):
    """The CONTROL: one full-screen opaque sprite, damaged every frame.

    This is the floor for anything that redraws the whole screen — a
    video player, a full-screen procedural view — with no drawing in it
    at all: the compositor moves 1024x600 and nothing else happens. If
    this cannot hold 30 fps then nothing built on top of it can, and the
    answer is not in the app.

    It leaves a screen behind so you can quit it from the bar like
    anything else.
    """
    scr = ui.UIScreen("blitbench")
    img = surfer.image_new(ui.W, ui.APP_H)      # opaque 565, no alpha
    img.fill(surfer.rgb(20, 30, 60))
    sp = surfer.sprite(img, 0, 0)
    scr.add(sp)

    def step(_s):
        sp.damage()                 # the whole thing, every frame
        return True

    scr.frame_cb = step
    scr.quit_cb = lambda _s: (stop(), img.destroy())[0]
    scr.present()
    watch(frames)
    return scr
