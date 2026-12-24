"""wifi — getting on a network without stopping the picture.

    import wifi
    wifi.scan()                      # [(ssid, rssi, secure), ...]
    wifi.connect("ssid", "password") # returns AT ONCE; watch wifi.status()
    wifi.status()                    # "off" "connecting" "on" "failed"
    wifi.ip()                        # "192.168.1.44" once it is up
    wifi.forget()                    # disconnect and stop the radio

The P4 has no radio. Both EV boards carry an **ESP32-C6 over SDIO**
running Espressif's ESP-Hosted slave firmware, and `esp_wifi_remote`
presents the ordinary esp_wifi API on this side — so `network.WLAN` here
is the real thing and nothing above this module can tell the difference.
On the desktop and in a browser the host already has networking and
there is nothing to connect, so `supported()` is False and everything
below is a no-op that reports "on".

**CONNECT DOES NOT BLOCK, AND THAT IS THE WHOLE DESIGN.** Associating
plus DHCP takes seconds, and tulip2's host owns the frame loop — an app
builds its UI and returns, and `tulip.py` drives `ui.tick()` sixty times
a second. A `while not wlan.isconnected(): sleep(1)` would freeze the
panel, the task bar and every other running app for the duration. So
`connect()` starts the radio and returns immediately, and `poll()` is
called once a frame from the host's tick, right beside `midi.poll()` —
the same shape, for the same reason, and it is not a coincidence: both
are "something slow is happening elsewhere, tell me when it lands".

The state machine is small on purpose. `network.WLAN` already does the
retrying; what this adds is a DEADLINE (a wrong password otherwise sits
in "connecting" forever, which looks exactly like a weak signal) and a
`done` callback so a UI can react without polling a poller.

WHAT THIS DOES NOT SOLVE, and it is worth being plain about it: once you
are connected, `requests.get()` is still a BLOCKING call. It is fine at
the REPL and fine in a button handler if you accept a pause, and it will
stall every app on the machine if you put it in a `frame()`. Making the
transfer itself non-blocking is a separate piece of work — see the note
at the bottom of this file.
"""
import sys

import time               # MODULE level: see tulip.py's _cache_builtins

try:
    import network
except ImportError:                  # a build with no networking at all
    network = None

try:
    import c_panel
except ImportError:                  # desktop, web: no panel driver
    c_panel = None

# THE RADIO AND THE BATTERY CHARGER DO NOT FIT IN ONE USB PORT AT ONCE,
# on the Tab5. Powered from a USB hub's port (500 mA), the charger takes
# about half of it (258 mA at 7.9 V into the pack, measured) and the C6
# coming up and associating takes the rest and more: the 3.3 V rail
# fell below the P4's 2.6 V brownout level and the machine reset, one to
# three times every boot, in a loop (measured 2026-12-18, boot sound and
# boot screen off made no difference). With the charger held off at boot
# the same three boots had no brownout at all. So the machine pauses the
# charger while the radio is busy -- a join or a scan -- and lets it run
# again CHARGE_SETTLE_MS after, which is what unplugging the cable for
# the join used to do by hand. The charger starts OFF (drivers/tab5.c)
# and this module is what turns it on; c_panel.charge() answers None and
# does nothing on every other board.
#
# ...AND WHILE A TRANSFER IS IN FLIGHT. A World download browned the
# Tab5 out with the battery FULL: the INA226 read no current into the
# pack, yet with the charger enabled a loop of 380 KB downloads into
# MEMORY reset the machine on the 1st and the 3rd, and with it disabled
# ten ran clean (measured 2026-12-24). Writing 24 MB to the SD card with
# the radio idle never did, so it is the C6's receive current, not the
# card. poll() pauses the charger whenever net.busy() and lets it run
# again CHARGE_SETTLE_MS after the last request lands.
CHARGE_SETTLE_MS = 3000

# How long to give an association before calling it failed. Long enough
# for a slow AP and a DHCP lease, short enough that a typo in the
# password does not look like a hardware problem.
TIMEOUT_MS = 20000
CHECK_MS = 250           # how often a join in progress is asked about


# A FAILED CALL IS NOT A FAILED NETWORK, and on this machine that
# distinction is the difference between wifi working at boot and not.
#
# The P4 has no radio: `active(True)` and `connect()` are RPCs over SDIO
# to the ESP32-C6 running ESP-Hosted. At boot that link is not
# necessarily up yet -- tulip.py calls start() while the console is
# still being built -- so the call itself raises `Wifi Internal Error`
# (ESP_ERR_WIFI_INTERNAL) rather than failing to associate. Treating
# that as terminal latched status at "failed", and poll() only advances
# a "connecting", so nothing ever tried again: the machine never
# auto-joined, and pressing Connect in settings worked *because by then
# the link had come up*. Reported exactly that way, and the P4X hid it
# by winning the race (400 MHz, and a different slave firmware).
#
# So the call is RETRIED, backing off, until the same deadline that
# already tells a wrong password from a weak signal. A radio that is
# genuinely absent still ends at "failed"; it just takes 20 seconds
# instead of no time at all.
RETRY_MS = 500          # first retry, doubling
RETRY_MAX_MS = 2000     # ...capped low enough to fit ~10 tries in the deadline

_state = {"want": None, "status": "off", "since": 0, "done": None,
          "error": None, "pw": "", "next_try": 0, "backoff": RETRY_MS,
          "charge_at": 0, "net_busy": False}


def _charge(on):
    """Pause the charger now, or let it run again after the settle time.
    Never raises: a charger that cannot be reached is not a wifi error."""
    if c_panel is None or not hasattr(c_panel, "charge"):
        return
    if on:
        if _state["net_busy"]:
            return               # poll() lets it run once the transfer ends
        _state["charge_at"] = time.ticks_add(_now(), CHARGE_SETTLE_MS) or 1
        return
    _state["charge_at"] = 0
    try:
        c_panel.charge(False)
    except Exception:          # noqa: BLE001
        pass


def _net_poll():
    """Pause the charger while any request is in flight. Edges only: a
    resume scheduled every idle frame would never arrive."""
    n = sys.modules.get("net")
    busy = bool(n is not None and n.busy())
    if busy == _state["net_busy"]:
        return
    if busy:
        _charge(False)
        _state["net_busy"] = True
    else:
        _state["net_busy"] = False
        if _state["status"] != "connecting":
            _charge(True)


def _charge_poll():
    at = _state["charge_at"]
    if at and time.ticks_diff(_now(), at) >= 0:
        _state["charge_at"] = 0
        try:
            c_panel.charge(True)
        except Exception:      # noqa: BLE001
            pass
_wlan = [None]


def supported():
    """Is there a radio here for us to drive?

    The desktop and the browser have the host's own networking and
    nothing to connect — `requests` already works there, so an app should
    check this before putting a wifi UI on screen rather than offering a
    control that cannot do anything. This is the same shape as
    prefs.wifi_supported(), which answers the narrower question of
    whether to SHOW the settings fields."""
    return network is not None and hasattr(network, "WLAN")


def _sta():
    if not supported():
        return None
    if _wlan[0] is None:
        _wlan[0] = network.WLAN(network.STA_IF)
    return _wlan[0]


def _now():
    return time.ticks_ms()


def scan():
    """Every AP in earshot: (ssid, rssi, secure). Sorted strongest first.

    This one IS blocking — a scan takes a second or so and there is no
    partial answer to hand back. Call it from a button, not from a
    frame. It returns [] rather than raising where there is no radio, so
    a caller can show an empty list instead of a traceback."""
    sta = _sta()
    if sta is None:
        return []
    _charge(False)
    try:
        return _scan(sta)
    finally:
        # a join in progress keeps the charger paused until it resolves
        if _state["status"] != "connecting":
            _charge(True)


def _scan(sta):
    if not sta.active():
        sta.active(True)
    out = []
    try:
        for net in sta.scan():
            ssid = net[0].decode() if isinstance(net[0], bytes) else str(net[0])
            if ssid:
                out.append((ssid, net[3], net[4] != 0))
    except OSError as e:
        _state["error"] = str(e)
        return []
    out.sort(key=lambda n: -n[1])
    # de-dup: one AP per name, the strongest of any repeats
    seen, uniq = {}, []
    for n in out:
        if n[0] not in seen:
            seen[n[0]] = True
            uniq.append(n)
    return uniq


def connect(ssid, password="", done=None):
    """Start associating. Returns AT ONCE — watch status(), or pass a
    `done(ok)` callback, which is called from poll() on the VM's own
    thread where running Python is legal."""
    if not supported():
        _state["status"] = "on"      # the host is already on a network
        if done:
            done(True)
        return True
    if not ssid:
        return False
    _state["want"] = ssid
    _state["pw"] = password
    _state["done"] = done
    _state["error"] = None
    _state["since"] = _now()
    _state["status"] = "connecting"
    _state["backoff"] = RETRY_MS
    _state["next_try"] = 0        # first attempt is now, not in 500 ms
    _charge(False)                # until the join resolves; see above
    _try_associate()
    # True means "started trying", which is all this call has ever
    # promised — the answer arrives through status()/done().
    return True


def _try_associate():
    """One attempt at active()+connect(). Never raises; a failure just
    schedules the next go. Returns True if the calls went through."""
    sta = _sta()
    if sta is None:
        return False
    try:
        if not sta.active():
            sta.active(True)
        sta.connect(_state["want"], _state["pw"])
    except OSError as e:
        # Keep the reason for the settings screen, but stay "connecting":
        # this is very often just the C6 link not being ready yet.
        _state["error"] = str(e)
        _state["next_try"] = _now() + _state["backoff"]
        if _state["backoff"] < RETRY_MAX_MS:
            _state["backoff"] *= 2
        return False
    # THE DEADLINE STARTS HERE, not when connect() was called. Otherwise
    # the retries and the association share one 20 s budget and a link
    # that took fifteen seconds to come up leaves five to associate in —
    # measured, that failed at eight retries while the radio was fine.
    # Waiting for the C6 and waiting for an AP are different waits.
    _state["since"] = _now()
    _state["error"] = None
    return True


def forget():
    """Disconnect and stop the radio."""
    _state["want"] = None
    _state["done"] = None
    _state["status"] = "off"
    _charge(True)
    sta = _sta()
    if sta is not None:
        try:
            sta.disconnect()
            sta.active(False)
        except OSError:
            pass


def status():
    """"off", "connecting", "on" or "failed"."""
    return _state["status"]


def error():
    """Why the last attempt failed, or None."""
    return _state["error"]


def ip():
    """This machine's address, or None when there isn't one."""
    if not supported():
        return None
    sta = _sta()
    if sta is None or not sta.isconnected():
        return None
    try:
        return sta.ifconfig()[0]
    except OSError:
        return None


def connected():
    return status() == "on"


def poll():
    """One frame's worth of watching. tulip.py calls this from its tick,
    beside midi.poll(); nothing else needs to.

    A callback that RAISES is dropped with one traceback, for the reason
    midi.py drops one: this runs inside the host's tick, and throwing
    sixty times a second would bury the console and take the frame with
    it."""
    _net_poll()
    _charge_poll()
    if _state["status"] != "connecting" or not supported():
        return
    # A FEW TIMES A SECOND, NOT EVERY FRAME. `isconnected()` is an RPC
    # to the C6 over the hosted link while it is associating, and it
    # measured 95-128 ms a call on the P4X -- asked every frame it
    # capped the whole boot at 7 fps for the two seconds the join took,
    # which is exactly the two seconds the startup screen plays in
    # (tulip.boot_frames named it). Four checks a second notice the
    # join within a quarter second, which nobody can tell from at once.
    now = _now()
    if time.ticks_diff(now, _state.get("check_at", 0)) < 0:
        return
    _state["check_at"] = time.ticks_add(now, CHECK_MS)
    sta = _sta()
    ok = None
    try:
        if sta.isconnected():
            ok = True
    except OSError as e:
        # isconnected() itself can fail while the C6 link is still coming
        # up. Same rule as the connect call: a broken RPC is not a broken
        # network, so retry rather than latch — the deadline below is
        # what ends it.
        _state["error"] = str(e)
    if ok is None and _state["next_try"] and \
            time.ticks_diff(_now(), _state["next_try"]) >= 0:
        _state["next_try"] = 0
        _try_associate()
    if ok is None:
        # A wrong password does not fail, it just never associates — so
        # the deadline is the only thing that tells the two apart.
        if time.ticks_diff(_now(), _state["since"]) > TIMEOUT_MS:
            ok = False
            if _state["error"] is None:
                _state["error"] = "timed out"
    if ok is None:
        return
    _state["status"] = "on" if ok else "failed"
    _charge(True)
    cb, _state["done"] = _state["done"], None
    if cb:
        try:
            cb(ok)
        except Exception as e:
            print("wifi: callback raised %r" % (e,))
            sys.print_exception(e)


def start():
    """Connect using whatever settings hold, if they hold anything.

    tulip.py calls this once at boot. Returns False and does nothing when
    there is no radio or no saved network, which is the usual case and
    not worth a message."""
    if not supported():
        _charge(True)
        return False
    import prefs
    ssid = prefs.get("wifi_ssid")
    if not ssid:
        _charge(True)            # the charger starts off; see CHARGE_SETTLE_MS
        return False
    return connect(ssid, prefs.get("wifi_password") or "")


# ---------------------------------------------------------------------
# ...and the part that is still blocking.
#
# `requests.get()` is frozen into every build and works the moment this
# module says "on" — but it blocks until the whole response has arrived,
# so a frame() that calls it stalls the machine.
#
# The fix is a transfer that reports progress the way this module reports
# association: a non-blocking socket plus select.poll(), driven from the
# same tick, handing bytes to a callback. That is a real piece of work
# rather than a wrapper, mostly because TLS over a non-blocking socket
# means driving mbedtls's handshake by hand.
#
# Worth knowing before designing it: tulipcc solved the same problem for
# WEB, where there is no choice — a browser has no sockets, only fetch,
# and the MicroPython VM must never suspend. Its answer was `js.fetch`
# returning a Promise with `.then()`, i.e. a CALLBACK. So an API shaped
# like `get(url, done=fn)` is not just the non-blocking shape here, it is
# the only shape web can implement at all — which makes it the one to
# design to if the same app code is ever to run on both.
