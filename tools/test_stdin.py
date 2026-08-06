"""The terminal as a second keyboard: `_Stdin` in tulip.py.

Run by `make test-stdin`. Like test_crash.py this is EXEC'd at the tulip
prompt rather than run as a script, because the thing under test lives
in the host and `import tulip` at a plain REPL would BOOT a second one.

What a screenshot cannot show, and what a hand test would not either:

  * THE METERING. surfer's key ring is 64 deep and drops silently when
    it is full — "typing outran the reader", keys.c — and a key event
    carries `char utf8[8]`, so a pasted line cannot ride in one. Push a
    500-character paste in at once and about 64 of it arrives, with no
    error anywhere and no way to tell which end was lost. That is the
    whole reason there is a buffer and a per-frame budget, and it is
    invisible in every way except this test.
  * that what goes in comes out as ORDINARY TYPING, in order, so it
    lands wherever a keystroke lands rather than only at the prompt.
  * a newline meaning Enter, and \r\n meaning ONE Enter and not two.
  * EOF turning it off for good. A closed stdin polls readable for ever
    and reads "", so getting this wrong is a hot loop on every frame for
    the rest of the session — and it is the state every piped
    invocation ends in, `make test` included.
"""
import sys

import surfer

_t = sys.modules["tulip"]
_fails = []


def check(what, ok, detail=""):
    if not ok:
        _fails.append(what)
    sys.stdout.write("%-58s %s%s\n" % (what, "ok" if ok else "FAIL",
                                       "" if ok else "  " + str(detail)))


class Fake:
    """Just enough of a stream: read(1), and an EOF at the end."""

    def __init__(self, s):
        self.s = s

    def read(self, _n):
        if not self.s:
            return ""
        ch, self.s = self.s[0], self.s[1:]
        return ch


def drain():
    """Everything the queue has, as (kind, text) — the app's own view."""
    return [(k[0], k[1]) for k in surfer.keys()]


# A fake stream means no platform check and no select: the constructor
# would refuse a StringIO on a device and correctly refuses to guess
# here, so the poll is stubbed and only the metering is under test.
st = _t._Stdin(Fake(""))
st.poll = None

drain()                                   # start from an empty queue
st.pending = "hello"
st.tick()
got = drain()
check("what is typed at the terminal arrives as typing",
      [t for _k, t in got] == list("hello"), str(got))
check("...as KEY_TEXT, which is what makes it reach the app on screen",
      all(k == surfer.KEY_TEXT for k, _t2 in got), str(got))

st.pending = "hi\n"
st.tick()
got = drain()
check("a newline is Enter", got[-1][0] == surfer.KEY_ENTER, str(got))
st.pending = "hi\r\n"
st.tick()
got = drain()
check("...and \\r\\n is ONE Enter, not two",
      len([1 for k, _x in got if k == surfer.KEY_ENTER]) == 1, str(got))

# THE ONE THAT MATTERS. 500 characters is eight times the ring, so a
# version without the budget passes every check above and loses four
# fifths of a paste here.
st.pending = "x" * 500
st.tick()
got = drain()
check("a big paste is METERED under surfer's 64-deep ring",
      len(got) == st.PER_FRAME, str(len(got)))
check("...and the rest is kept, not dropped",
      len(st.pending) == 500 - st.PER_FRAME, str(len(st.pending)))

n, guard = len(got), 0
while st.pending and guard < 200:
    st.tick()
    n += len(drain())
    guard += 1
check("...and every character of it arrives, over as many frames as it takes",
      n == 500 and not st.pending, "%d, %d left" % (n, len(st.pending)))

# EOF: readable for ever, reading "". Without the latch this is a hot
# loop on every frame for the rest of the session — and it is the state
# every piped invocation ends in.
class AlwaysReadable:
    def poll(self, _ms):
        return [(0, 1)]


st2 = _t._Stdin(Fake("ab"))
st2.poll = AlwaysReadable()
drain()
st2.tick()
got = drain()
check("a stream is read to its end", [t for _k, t in got] == ["a", "b"],
      str(got))
check("...and EOF turns it OFF rather than polling for ever",
      st2.poll is None)
check("...and a tick after that does nothing at all",
      (st2.tick() is None) and not drain())

sys.stdout.write("STDIN-TEST %s\n" % ("OK" if not _fails else "FAIL"))
