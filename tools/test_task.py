"""Headless test of task.py — the deferred/coroutine scheduler.

Run by `make test-task`. The point of the module is that a slow thing can
be written as a sequence of steps without blocking the frame loop, so
what is checked here is what "without blocking" actually costs:

  * a timer fires ONCE and a repeat keeps firing, and both stop when
    asked;
  * `every` does not drift — the next due time comes from the last DUE
    time, not from now, so one slow frame does not push every subsequent
    beat late for ever;
  * a task really SUSPENDS: it must take more than one poll to get
    through a `yield`, or the whole design is a lie and the test would
    pass against a scheduler that just ran everything to completion;
  * a waitable is anything with `done()`, including one written here —
    that is the entire protocol and it should need no base class;
  * a task that raises kills THAT TASK and nothing else, the way an
    app's exception costs one app;
  * `then()` attached AFTER a task has already finished still fires,
    which is the difference between a callback API and a race;
  * callbacks that mutate the timer list mid-iteration do not make the
    scheduler skip entries — MicroPython silently skips when a list is
    mutated under iteration, which is a bug you find at 3am.

And one thing read out of the SOURCE rather than run: every generator
function in the tree that yields must be reached with `yield from`.
A plain call binds the generator object instead of running it — no
error, just a value that is quietly wrong. tulip-pye shipped exactly
that once; this is the same grep, pointed at the scheduler's users.

Prints OK or FAIL and exits non-zero on failure.
"""
import sys
import time

import task

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-58s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


def pump(n=1, ms=0):
    """n frames of the host's tick, optionally with real time passing."""
    for _ in range(n):
        if ms:
            time.sleep(ms / 1000.0)
        task.poll()


# ------------------------------------------------------------- timers
task.reset()
fired = []
task.after(0, lambda: fired.append("now"))
check("a 0ms timer has not fired before the first poll", not fired)
pump()
check("...and fires on it", fired == ["now"], str(fired))
pump(3)
check("...exactly once", fired == ["now"], str(fired))

task.reset()
fired = []
h = task.after(50, lambda: fired.append(1))
pump(2)
check("a 50ms timer does not fire early", not fired)
pump(1, ms=60)
check("...and fires once the time has passed", fired == [1], str(fired))

task.reset()
fired = []
h = task.after(50, lambda: fired.append(1))
task.cancel(h)
pump(3, ms=30)
check("a cancelled timer never fires", not fired, str(fired))

task.reset()
beats = []
task.every(10, lambda: beats.append(len(beats)) or None)
for _ in range(6):
    pump(1, ms=12)
check("every() repeats", len(beats) >= 4, str(len(beats)))

task.reset()
beats = []
task.every(10, lambda: (beats.append(1), len(beats) < 3)[1])
for _ in range(8):
    pump(1, ms=12)
check("...and stops when the callback returns False", len(beats) == 3,
      str(len(beats)))

# Drift: with a deliberately late frame, the beat that follows must not
# be pushed late as well — the next due comes from the last DUE time.
task.reset()
stamps = []
task.every(20, lambda: stamps.append(time.ticks_ms()))
pump(1, ms=100)          # one very late frame: several beats are due
for _ in range(4):
    pump(1, ms=22)
check("a late frame does not push the following beats late",
      len(stamps) >= 5, "%d beats" % len(stamps))

# ------------------------------------------------------- tasks suspend
task.reset()
log = []


def two_steps():
    log.append("a")
    yield
    log.append("b")
    yield
    log.append("c")
    return "result"


t = task.run(two_steps())
check("run() does not start the task immediately", not log, str(log))
pump()
check("...the first poll runs to the first yield", log == ["a"], str(log))
pump()
check("...and it really SUSPENDED between polls", log == ["a", "b"], str(log))
pump(2)
check("...finishing after the last step", log == ["a", "b", "c"], str(log))
check("...with its return value", t.result == "result", repr(t.result))
check("...and marked finished", t.finished)

# ------------------------------------------------------ wait, and then
task.reset()
done = []


def sleeper():
    yield task.wait(40)
    done.append("woke")


task.run(sleeper())
pump(3)
check("a task waiting on wait() stays asleep", not done, str(done))
pump(1, ms=50)
check("...and wakes when the time is up", done == ["woke"], str(done))

# the protocol is one method: anything with done() is yieldable
task.reset()


class Manual:
    def __init__(self):
        self.ok = False

    def done(self):
        return self.ok

    def value(self):
        return "handed back"


m = Manual()
got = []


def uses_manual():
    got.append((yield m))


task.run(uses_manual())
pump(3)
check("a custom waitable blocks until its done() says so", not got, str(got))
m.ok = True
pump()
check("...and its value() is what the yield returns",
      got == ["handed back"], str(got))

# ...and then(), including attached late
task.reset()
seen = []


def quick():
    yield
    return 7


t = task.run(quick())
t.then(lambda r: seen.append(("early", r)))
pump(3)
check("then() fires with the result", ("early", 7) in seen, str(seen))
t.then(lambda r: seen.append(("late", r)))
check("...and a then() attached AFTER it finished still fires",
      ("late", 7) in seen, str(seen))

# ------------------------------------------------------------- damage
task.reset()
alive = []


def bad():
    yield
    raise ValueError("task code is app code too")


def good():
    for _ in range(4):
        yield
        alive.append(1)


task.run(bad())
task.run(good())
pump(6)
check("a task that raises does not take the others with it",
      len(alive) >= 3, str(len(alive)))
check("...and is removed", task.pending()[1] == 0, str(task.pending()))

# a callback that adds/cancels timers mid-iteration
task.reset()
order = []


def adder():
    order.append("first")
    task.after(0, lambda: order.append("added"))


task.after(0, adder)
task.after(0, lambda: order.append("sibling"))
pump(3)
check("a timer added from inside a timer still runs",
      "added" in order and "sibling" in order, str(order))

task.reset()
check("reset() empties everything", task.pending() == (0, 0),
      str(task.pending()))

# ------------------------------------------- yield from, read from source
# A generator called WITHOUT `yield from` binds the generator object
# instead of running it: no error, a silently wrong value. tulip-pye
# shipped exactly that once, and test-edit greps its own path for it.
#
# TWO things this needs to get right, and the naive version got both
# wrong. Docstrings and comments are not code — `ui._code_only` already
# strips them, for the same reason `is_app` needs it. And a nested `def`
# does NOT inherit its parent's yields: pye's `push_msg` sits inside the
# generator `line_edit`, and attributing line_edit's yield to it flagged
# every ordinary call as a bug. So track INDENT and attribute a yield to
# the innermost def that encloses it.
import os                                                    # noqa: E402

import ui                                                    # noqa: E402

repo = sys.argv[1] if len(sys.argv) > 1 else "."
bad_calls = []
for d in ("python", "apps"):
    try:
        names = os.listdir(repo + "/" + d)
    except OSError:
        continue
    for n in sorted(names):
        if not n.endswith(".py"):
            continue
        path = "%s/%s/%s" % (repo, d, n)
        try:
            code = ui._code_only(open(path).read())
        except OSError:
            continue
        if "yield" not in code:
            continue
        stack, gens = [], set()
        for line in code.split("\n"):
            st = line.strip()
            if not st:
                continue
            ind = len(line) - len(line.rstrip() and line.lstrip() or line)
            while stack and ind <= stack[-1][0]:
                stack.pop()
            if st.startswith("def "):
                stack.append((ind, st[4:].split("(")[0]))
                continue
            if st == "yield" or st.startswith("yield ") or st.startswith("yield("):
                if stack:
                    gens.add(stack[-1][1])
        for i, line in enumerate(code.split("\n"), 1):
            st = line.strip()
            if st.startswith("def ") or "yield from" in st or "task.run" in st:
                continue
            for g in gens:
                if (g + "(") in st:
                    bad_calls.append("%s:%d %s" % (path, i, st[:44]))
check("every generator is reached with `yield from` or task.run",
      not bad_calls, "; ".join(bad_calls[:3]))

print()
if fails:
    print("FAIL: %d" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("TASK OK")
