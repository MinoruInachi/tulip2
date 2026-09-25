"""task — go and do something slow, and carry on drawing.

    task.after(500, fn)              # ...in half a second
    task.soon(fn)                    # ...next frame
    task.every(1000, fn)             # ...once a second until it says stop

    def load():                      # ...or a sequence of slow steps
        r = yield net.get("https://tulip.computer/hello.json")
        label.set_text(r.json()["name"])
        yield task.wait(1000)
        label.set_text("done")
    task.run(load())

THE PROBLEM THIS EXISTS FOR. The host owns the frame loop: an app builds
its UI and RETURNS, and tulip.py drives `ui.tick()` sixty times a second.
Anything that blocks — `time.sleep()`, a socket read, a DNS lookup —
stops the panel, the task bar, every other running app, and (on a build
where audio is rendered on this thread) the sound. There has to be a way
to say "start this, tell me when it lands", and it has to be ONE way, or
every slow thing in the system invents its own.

**GENERATORS, NOT asyncio, AND THAT IS A PORTABILITY DECISION.** A
generator suspends by RETURNING to its caller; asyncio's primitives can
suspend the interpreter itself. On web the MicroPython VM must never
suspend — an ASYNCIFY suspend inside import machinery wedges the VM and
inside a sync ccall it aborts — which is why tulipcc had to fork asyncio
for its web build. A `yield`-driven scheduler stepped from the frame loop
has no such problem, so the same app code runs on the P4, on a laptop and
in a browser.

tulip2 already proved the pattern in the small: the EDITOR. Upstream pye
blocks four frames deep waiting for a keystroke, and tulip-pye made that
path `yield` instead, so `pye_edit` returns a generator the app's
`frame()` calls `next()` on. This is that, generalised.

**THE PROTOCOL IS ONE METHOD.** A task yields either:

  * `None` — resume next frame; or
  * anything with a `done()` method — resume when `done()` is true, and
    receive whatever `value()` returns (or the object itself if it has
    no `value`).

That is the whole contract, and it is deliberately not a class to
inherit: `net.get()` returns a request that happens to have `done()`, and
so does `task.wait()`. Anything you write with those two methods drops
straight in.

**EVERYTHING ON THE YIELD PATH MUST BE `yield from`.** A helper that
yields is a GENERATOR, and calling it without `yield from` binds the
generator object instead of running it — no error, just a value that is
quietly wrong. tulip-pye shipped exactly that bug once (`slot[index]
.line_edit(...)` where every sibling had been converted), and
`make test-edit` now reads the source to catch the class. The same rule
applies here and for the same reason.
"""
import sys
import time

_timers = []      # [due_ms, fn, args, period_or_0, cancelled]
_tasks = []       # [generator, waitable_or_None, done_callbacks]
_running = [False]


def _now():
    return time.ticks_ms()


# --------------------------------------------------------------- timers
def after(ms, fn, *args):
    """Call fn(*args) once, about `ms` from now. Returns a handle you can
    pass to cancel(). "About", because the resolution is a frame.

    This is WALL time and MACHINE scope: it runs while your app is
    backgrounded and still fires after your app has quit. For a timer
    that should freeze with the app and die with it — an X mark that
    fades, a cooldown — use the screen's own `self.ui.after()`; see
    ui.py's timers section."""
    t = [time.ticks_add(_now(), int(ms)), fn, args, 0, False]
    _timers.append(t)
    return t


def soon(fn, *args):
    """Next frame. The thing to reach for when a touch handler wants to
    do something that would be illegal right now — surfer is dispatching
    into the very node you want to destroy (the task bar's rule), so you
    ask the next frame to do it instead."""
    return after(0, fn, *args)


def every(ms, fn, *args):
    """Call fn(*args) every `ms` until it returns False, or you cancel
    it. Drift-free: the next due time is computed from the last DUE time,
    not from now, so a slow frame does not push the beat late forever."""
    t = [time.ticks_add(_now(), int(ms)), fn, args, int(ms), False]
    _timers.append(t)
    return t


def cancel(handle):
    """Stop a timer or a task. Safe on one that has already finished."""
    if handle is None:
        return
    handle[-1] = True


# -------------------------------------------------------------- waiting
class _Waiter:
    """Yieldable: `yield task.wait(250)`. Anything with done() works, so
    this is the smallest possible example of the protocol."""

    def __init__(self, ms):
        self.until = time.ticks_add(_now(), int(ms))

    def done(self):
        return time.ticks_diff(_now(), self.until) >= 0

    def value(self):
        return None


def wait(ms):
    """A yieldable delay. The replacement for time.sleep(), which cannot
    be fixed — it is a C builtin that blocks the whole machine, and the
    only advice about it is not to call it."""
    return _Waiter(ms)


# ---------------------------------------------------------------- tasks
class Task:
    """A running generator, plus somewhere to hang "and then".

    `then()` is the callback face of the same thing, so a caller that
    only wants "do this, then that" does not have to write a generator
    — and so a web `fetch().then()` and a device task read the same."""

    def __init__(self, gen):
        self.gen = gen
        self.waiting = None
        self.result = None
        self.error = None
        self.finished = False
        self.cancelled = False
        self._then = []

    def then(self, fn):
        """Call fn(result) when it finishes. If it already has, call
        now — a `then` attached late must not be silently dropped."""
        if self.finished:
            fn(self.result)
        else:
            self._then.append(fn)
        return self

    def cancel(self):
        self.cancelled = True

    # the scheduler uses the same slot layout as a timer for cancel()
    def __getitem__(self, i):
        return self.cancelled if i == -1 else None

    def __setitem__(self, i, v):
        if i == -1:
            self.cancelled = v


def run(gen):
    """Start a generator as a task. Returns a Task; step happens once a
    frame from poll()."""
    t = Task(gen)
    _tasks.append(t)
    return t


def _finish(t, result=None, error=None):
    t.finished = True
    t.result = result
    t.error = error
    cbs, t._then = t._then, []
    for fn in cbs:
        try:
            fn(result)
        except Exception as e:
            print("task: then() raised %r" % (e,))
            sys.print_exception(e)


def _step(t):
    """One resume of one task. Returns False when it is finished."""
    if t.cancelled:
        return False
    if t.waiting is not None:
        try:
            if not t.waiting.done():
                return True
        except Exception as e:            # a broken waitable ends the task
            _finish(t, error=e)
            print("task: done() raised %r" % (e,))
            sys.print_exception(e)
            return False
        w, t.waiting = t.waiting, None
        send = w.value() if hasattr(w, "value") else w
    else:
        send = None
    try:
        y = t.gen.send(send)
    except StopIteration as e:
        _finish(t, getattr(e, "value", None))
        return False
    except Exception as e:
        # A task's exception kills THAT TASK, and says so once. The host
        # tick is not a place to raise from: sixty tracebacks a second
        # would bury the console and take the frame with it, which is the
        # same argument tulip.py's _frame and midi.poll both make.
        _finish(t, error=e)
        print("task: died with %r" % (e,))
        sys.print_exception(e)
        return False
    if y is not None and hasattr(y, "done"):
        t.waiting = y
    return True


# ----------------------------------------------------------------- tick
def poll():
    """One frame's worth of everything. tulip.py calls this from its
    tick, beside midi.poll() and wifi.poll(); nothing else needs to.

    Re-entrancy is refused rather than handled: a callback that somehow
    reaches poll() again would step tasks that are mid-step."""
    if _running[0]:
        return
    _running[0] = True
    try:
        _run_timers()
        _run_tasks()
    finally:
        _running[0] = False


def _run_timers():
    if not _timers:
        return
    now = _now()
    # Iterate a COPY: a callback may add or cancel timers, and on
    # MicroPython mutating a list under iteration silently skips entries.
    for t in list(_timers):
        if t[4]:
            if t in _timers:
                _timers.remove(t)
            continue
        if time.ticks_diff(now, t[0]) < 0:
            continue
        keep = False
        if t[3]:
            # from the DUE time, not from now, or a slow frame makes
            # every subsequent beat late
            t[0] = time.ticks_add(t[0], t[3])
            keep = True
        try:
            if t[1](*t[2]) is False:
                keep = False
        except Exception as e:
            keep = False
            print("task: timer raised %r" % (e,))
            sys.print_exception(e)
        if not keep and t in _timers:
            _timers.remove(t)


def _run_tasks():
    if not _tasks:
        return
    for t in list(_tasks):
        if not _step(t) and t in _tasks:
            _tasks.remove(t)


def pending():
    """(timers, tasks) still live — for a test, or a status line."""
    return (len(_timers), len(_tasks))


def reset():
    """Drop everything. tulip.py calls this at boot, for the reason
    synth.reset() does: Ctrl-D throws away every Python object, and a
    scheduler holding generators from a dead session would step them."""
    del _timers[:]
    del _tasks[:]
    _running[0] = False
