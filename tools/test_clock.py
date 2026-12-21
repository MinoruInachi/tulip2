"""What time the machine thinks it is, headlessly.  `make test-clock`

The clock has two behaviours and the whole risk is picking the wrong
one: on a laptop `time.localtime()` is ALREADY local, so adding an
offset makes it wrong, and on the device the RTC holds UTC and not
adding one leaves it wrong. Nothing on screen distinguishes those — a
clock four hours out looks exactly like a clock four hours out — so this
drives both shapes with the platform question stubbed.

The NTP exchange is driven through a fake socket module rather than the
network: what is worth testing is the packet, the epoch arithmetic and
the state machine, none of which need a server, and a test that reaches
the internet is a test that fails on a train.
"""
import sys
import time

import clock                    # noqa: E402
import prefs                    # noqa: E402

fails = []


def check(what, ok, detail=""):
    print("%-56s %s" % (what, "ok" if ok else "FAIL"))
    if not ok:
        fails.append(what + (": " + detail if detail else ""))


# ---------------------------------------------------------- the zone
clock.host_zone = lambda: True
prefs.set("tz_offset", -300)
check("a host owns its own zone, so the offset is 0", clock.offset() == 0)
check("...and local() is just localtime()",
      clock.local()[:5] == time.localtime()[:5])
check("...and there is nothing to sync", clock.synced())

clock.host_zone = lambda: False
check("on a machine that keeps UTC, the setting is the offset",
      clock.offset() == -300, str(clock.offset()))
check("...and local() applies it",
      clock.local()[3] == time.localtime(time.time() - 300 * 60)[3])
check("...and it is spelled the way a clock is",
      clock.offset_text() == "UTC-05:00", clock.offset_text())
check("...both ways", clock.offset_text(330) == "UTC+05:30",
      clock.offset_text(330))
check("...and zero is a plus", clock.offset_text(0) == "UTC+00:00")

# The half hours are real zones (Kolkata, Adelaide), and the ends are
# real too: -12 is Baker Island and +14 is Kiritimati.
check("the range is clamped to zones that exist",
      clock.set_offset(99 * 60) == 14 * 60
      and clock.set_offset(-99 * 60) == -12 * 60)
clock.set_offset(0)


# ------------------------------------------------------------- ntp
class FakeSock:
    """Enough socket for clock.py: sendto, a recv that answers when the
    test says so, and a close."""
    sent = []
    reply = [None]

    def setblocking(self, _b):
        pass

    def sendto(self, pkt, addr):
        FakeSock.sent.append((bytes(pkt), addr))

    def recv(self, _n):
        r = FakeSock.reply[0]
        if r is None:
            raise OSError(11)        # EAGAIN: nothing yet
        FakeSock.reply[0] = None
        return r

    def close(self):
        pass


class FakeSocket:
    AF_INET = 2
    SOCK_DGRAM = 2

    @staticmethod
    def getaddrinfo(host, port):
        return [(2, 2, 0, "", (host, port))]

    @staticmethod
    def socket(_af, _kind):
        return FakeSock()


clock.socket = FakeSocket
# the name lookup runs on net.py's resolver thread; with no thread it
# is made in line, which is what lets this test stay one call deep
import net
net._thread = None
net._dns.clear()
_set = []
clock._settime = lambda secs: (_set.append(secs), True)[1]

answered = []
clock.sync(done=lambda ok: answered.append(ok))
check("sync sends one NTP packet and returns", len(FakeSock.sent) == 1,
      str(len(FakeSock.sent)))
pkt, addr = FakeSock.sent[0]
check("...48 bytes, LI 0 / version 3 / client",
      len(pkt) == 48 and pkt[0] == 0x1B, repr(pkt[:1]))
check("...to port 123", addr[1] == 123, str(addr))
check("...and it has NOT blocked waiting for a reply", not answered)

# a second call while one is in flight must not open a second socket
clock.sync()
check("a second sync joins the first", len(FakeSock.sent) == 1,
      str(len(FakeSock.sent)))

# 2024-07-04 12:00:00 UTC, as NTP counts it. Written as the UNIX time
# plus the 1900->1970 constant rather than as one number, because one
# number is a number nobody can check and I got it wrong by 17 days the
# first time.
NTP_2024 = 1720094400 + 2208988800
reply = bytearray(48)
reply[40:44] = NTP_2024.to_bytes(4, "big")
FakeSock.reply[0] = bytes(reply)
clock.poll()
check("a reply sets the clock", len(_set) == 1, str(_set))
if _set:
    got = time.gmtime(_set[0])
    check("...to the time the server said (2024-07-04 12:00 UTC)",
          got[:6] == (2024, 7, 4, 12, 0, 0), str(got[:6]))
check("...and the caller hears about it", answered == [True], str(answered))
check("...and it counts as synced", clock.synced())

# ...and a silence times out rather than hanging on to the socket
answered[:] = []
clock._state["next"] = 0
clock.sync(done=lambda ok: answered.append(ok))
clock._state["deadline"] = time.ticks_add(time.ticks_ms(), -1)
clock.poll()
check("a server that never answers fails, once", answered == [False],
      str(answered))
check("...and the socket is let go", clock._state["sock"] is None)
check("...and it says why", bool(clock.error()), str(clock.error()))

print()
if fails:
    print("FAIL: %d" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("CLOCK OK")
