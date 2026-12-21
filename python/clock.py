"""clock — what time it is here, and how the machine finds out.

    clock.local()                  # a localtime tuple in THIS machine's zone
    clock.offset()                 # minutes east of UTC
    clock.set_offset(-5 * 60)      # ...settable, and saved by prefs
    clock.sync(done=fn)            # ask an NTP server, without blocking
    clock.poll()                   # once a frame, from tulip.py's tick

TWO MACHINES, TWO PROBLEMS, and mixing them up is the whole trap here.

A laptop and a browser already know the time AND the zone: the host OS
keeps both, `time.localtime()` is local, and there is nothing for Tulip
to set or correct. Applying an offset there would double-count it — 5 pm
in New York would read as noon — so on those targets this module is a
pass-through and the settings app says so rather than offering a control
that would make the clock wrong.

The DEVICE has neither. A P4 with no RTC battery boots at 2000-01-01,
and once NTP has told it the time, what it knows is UTC. A zone is not
derivable from the network — geolocation is a service, not a fact — so
it is a SETTING, kept as minutes east of UTC because that is the only
form that needs no database. `prefs.tz_offset` is the number; -300 is
New York in winter, 60 is Berlin, 330 is Kolkata. Nothing here knows
about daylight saving: a fixed offset is a machine that is right until
the clocks change and then an hour out until you say so, which is
honest, and the alternative is shipping a tz database to a device that
has 6 MiB of user filesystem.

THE SYNC IS NON-BLOCKING, for `net.py`'s reason and by the same means.
`ntptime.settime()` is frozen into the esp32 port and would do this in
one line — and it BLOCKS on a UDP round trip, up to its socket timeout,
inside whatever frame called it. This module sends the packet, returns,
and reads the reply on a later tick. One UDP datagram out, 48 bytes
back, and the name lookup runs on net.py's resolver thread (`net.lookup`), net.py's
documented residue and costs ~41 ms once per boot here.

It fires ITSELF when wifi comes up, which is the point: a board that
joins a network should not need to be told to find out what time it is.
`poll()` watches for the rising edge, so the first sync happens as soon
as there is a route and then once a day after that.
"""
import sys
import time

try:
    import socket
except ImportError:                  # web: no sockets at all
    socket = None

import prefs

# pool.ntp.org is the volunteer pool everything uses; it resolves to a
# nearby server. No fallback list, because the failure this can actually
# have is "no route", not "that one host is down" — and a machine with
# no route is not going to reach the second name either.
HOST = "pool.ntp.org"
PORT = 123
TIMEOUT_MS = 4000
RETRY_MS = 60 * 1000                 # after a failure
AGAIN_MS = 24 * 60 * 60 * 1000       # after a success: drift, not doubt

# NTP counts seconds from 1900 and MicroPython's epoch is not the same
# everywhere — 2000 on the bare-metal ports, 1970 on unix. Ask rather
# than assume: gmtime(0) is the epoch, by definition.
def _delta():
    return 3155673600 if time.gmtime(0)[0] == 2000 else 2208988800


def host_zone():
    """Is the local zone the HOST's business rather than ours?

    True on the desktop and in a browser, where `time.localtime()` is
    already local and there is nothing to correct. Deliberately the same
    shape as prefs.wifi_supported(): a question the UI asks before it
    offers a control."""
    return sys.platform in ("linux", "darwin", "webassembly", "win32")


def offset():
    """Minutes east of UTC. 0 where the host owns the zone, because the
    correction is already in `time.localtime()` and adding it twice is
    the bug this function exists to prevent."""
    if host_zone():
        return 0
    try:
        return int(prefs.get("tz_offset") or 0)
    except (TypeError, ValueError):
        return 0


def set_offset(minutes):
    """In memory; prefs.save() makes it last. Clamped to the range real
    zones occupy (UTC-12 to UTC+14 — Kiritimati is the +14)."""
    m = max(-12 * 60, min(14 * 60, int(minutes)))
    prefs.set("tz_offset", m)
    return m


def offset_text(minutes=None):
    """"UTC-05:00" — what a settings row and a status line both want."""
    m = offset() if minutes is None else int(minutes)
    return "UTC%s%02d:%02d" % ("-" if m < 0 else "+", abs(m) // 60, abs(m) % 60)


def local():
    """A localtime tuple for THIS machine's zone.

    On a host that is just `time.localtime()`. On the device the RTC
    holds UTC, so this is the offset applied on the way out — which also
    means the RTC is never written in local time, and a zone change is
    one number rather than a clock that has to be set again."""
    if host_zone():
        return time.localtime()
    return time.localtime(time.time() + offset() * 60)


# --------------------------------------------------------------- syncing
_state = {"sock": None, "deadline": 0, "next": 0, "error": None,
          "synced": False, "wifi": False, "then": [], "lookup": None}


def synced():
    """Has an NTP answer landed this session? Always true where the host
    owns the clock — there is nothing for us to have fetched."""
    return True if host_zone() else _state["synced"]


def error():
    return _state["error"]


def sync(done=None):
    """Ask for the time. Returns AT ONCE; `done(ok)` fires from poll().

    A second call while one is in flight joins it rather than opening a
    second socket — a UI with a "sync now" button must not be able to
    stack requests by being tapped twice."""
    if done:
        _state["then"].append(done)
    if host_zone() or socket is None:
        _finish(True)                # nothing to do, and it is not a failure
        return
    if _state["sock"] is not None or _state["lookup"] is not None:
        return                       # already asking
    # the name is looked up on net.py's resolver thread; poll() sends
    # the datagram when the address lands
    import net
    _state["lookup"] = net.lookup(HOST, PORT, socket.getaddrinfo)
    _state["error"] = None
    _state["deadline"] = time.ticks_add(time.ticks_ms(), TIMEOUT_MS)
    _ask()


def _ask():
    """Send the request once the address is known. True when the name is
    still being looked up."""
    import net
    got = net.lookup_poll(_state["lookup"], HOST, PORT)
    if got is None:
        return True
    _state["lookup"] = None
    addr, err = got
    if addr is None:
        _state["error"] = "dns: %s" % (err,)
        _finish(False)
        return False
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setblocking(False)
        pkt = bytearray(48)
        pkt[0] = 0x1B                # LI 0, version 3, client
        s.sendto(pkt, addr)
    except Exception as e:           # no route, no DNS, no radio
        _state["error"] = repr(e)
        _finish(False)
        return False
    _state["sock"] = s
    _state["deadline"] = time.ticks_add(time.ticks_ms(), TIMEOUT_MS)
    return False


def _finish(ok):
    _state["next"] = time.ticks_add(time.ticks_ms(),
                                    AGAIN_MS if ok else RETRY_MS)
    if _state["sock"] is not None:
        try:
            _state["sock"].close()
        except Exception:
            pass
        _state["sock"] = None
    fns, _state["then"] = _state["then"], []
    for fn in fns:
        try:
            fn(ok)
        except Exception as e:
            print("clock: callback failed (%r)" % (e,))


def _settime(secs):
    """Write UTC into the RTC. `machine.RTC().datetime()` is the only
    thing that moves the clock on esp32 — `time.time()` is read-only —
    and its tuple order is not `localtime`'s, which is worth the four
    lines rather than a comment saying 'careful'."""
    try:
        import machine
        t = time.gmtime(secs)
        # (year, month, day, weekday, hour, minute, second, subsecond)
        machine.RTC().datetime((t[0], t[1], t[2], t[6], t[3], t[4], t[5], 0))
        return True
    except Exception as e:
        _state["error"] = repr(e)
        return False


def poll():
    """One frame's worth. tulip.py calls this from its tick, beside
    midi.poll() and wifi.poll(); nothing else needs to."""
    if host_zone() or socket is None:
        return

    # The rising edge of the radio. A board that has just joined a
    # network should find out what time it is without being asked, and a
    # board that never joins one should not be trying every minute.
    try:
        import wifi
        on = wifi.connected()
    except Exception:
        on = False
    if on and not _state["wifi"]:
        _state["next"] = 0           # ask now
    _state["wifi"] = on

    if _state["lookup"] is not None:
        if _ask() and time.ticks_diff(time.ticks_ms(),
                                      _state["deadline"]) >= 0:
            _state["lookup"] = None
            _state["error"] = "no address for %s" % HOST
            _finish(False)
        return

    s = _state["sock"]
    if s is None:
        if on and time.ticks_diff(time.ticks_ms(), _state["next"]) >= 0:
            sync()
        return

    try:
        data = s.recv(48)
    except Exception:
        data = None                  # EAGAIN: nothing yet, come back
    if data and len(data) >= 44:
        secs = int.from_bytes(data[40:44], "big") - _delta()
        _state["synced"] = _settime(secs)
        _finish(_state["synced"])
        return
    if time.ticks_diff(time.ticks_ms(), _state["deadline"]) >= 0:
        _state["error"] = "no reply from %s" % HOST
        _finish(False)
