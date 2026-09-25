"""bt — a Bluetooth LE keyboard, typing into surfer's key queue.

    bt.pair()          # scan for a keyboard in pairing mode and connect
    bt.status()        # what it is doing, in a sentence
    bt.forget()        # drop the bond; the keyboard is a stranger again

A state machine POLLED from tulip.py's tick beside wifi.poll(), because
nothing here may block a frame: the radio is the ESP32-C6 on the far
end of the SDIO link and every call is an RPC over it. It starts when
the `bt_enabled` pref says so (off by default), remembers ONE keyboard
(its address and the keys the pairing made), and reconnects to it on
its own whenever it advertises -- so a keyboard put to sleep and woken
comes back without a word.

THE RADIO IS BLE ONLY. The C6 has no Classic Bluetooth, so an Apple
Magic Keyboard, or a Keychron K series, never appears here at all
(both measured; docs/bluetooth_exploration.md). The 8BitDo Retro
keyboard is the one this was brought up on.

What arrives from the keyboard is a HID INPUT REPORT, and there are two
dialects: the 8-byte BOOT report (modifiers, reserved, six usage codes)
that drivers/usb_input.c already decodes, and the keyboard's own
REPORT-protocol layout, described by its Report Map -- the 8BitDo's is
a 16-byte bitmap, one bit per key. Boot protocol is asked for when the
keyboard offers it (Protocol Mode 0x2A4E plus Boot Keyboard Input
0x2A22), because it cannot be misparsed; otherwise the Report Map is
read and a small parser turns each input report into the same thing:
a modifier byte and the set of usages down. From there the decode is
usb_input.c's, in Python: the same usage-to-key table, the same
ctrl+letter control characters, ^C as the VM's interrupt, ctrl/alt+Tab
as the app switch, and the same repeat timing -- a chord that works on
a USB keyboard and not over Bluetooth is the exact shape of the bug the
USB driver already carries a note about.

Bonds are kept in appdata ("bt"), not in NimBLE's NVS: MicroPython's
`bluetooth` module hands the keys to Python (_IRQ_GET/SET_SECRET) and
stores nothing itself. The IRQ handler runs on NimBLE's task with the
GIL; it decodes and emits keys right there (surf_key_event is built to
be called from another task -- it is what the USB driver does), and
leaves anything that touches the filesystem or issues GATT calls to
poll(), which runs on the main thread.
"""
import sys
import time

try:
    import bluetooth
except ImportError:                      # desktop, web: no BLE here
    bluetooth = None
import surfer

# ---- constants ------------------------------------------------------
_IRQ_SCAN_RESULT, _IRQ_SCAN_DONE = 5, 6
_IRQ_PERIPHERAL_CONNECT, _IRQ_PERIPHERAL_DISCONNECT = 7, 8
_IRQ_GATTC_SERVICE_RESULT, _IRQ_GATTC_SERVICE_DONE = 9, 10
_IRQ_GATTC_CHARACTERISTIC_RESULT, _IRQ_GATTC_CHARACTERISTIC_DONE = 11, 12
_IRQ_GATTC_DESCRIPTOR_RESULT, _IRQ_GATTC_DESCRIPTOR_DONE = 13, 14
_IRQ_GATTC_READ_RESULT, _IRQ_GATTC_READ_DONE = 15, 16
_IRQ_GATTC_WRITE_DONE, _IRQ_GATTC_NOTIFY = 17, 18
_IRQ_MTU_EXCHANGED = 21
_IRQ_ENCRYPTION_UPDATE = 28
_IRQ_GET_SECRET, _IRQ_SET_SECRET, _IRQ_PASSKEY_ACTION = 29, 30, 31

if bluetooth:
    _U_HID = bluetooth.UUID(0x1812)
    _U_REPORT = bluetooth.UUID(0x2A4D)
    _U_REPORT_MAP = bluetooth.UUID(0x2A4B)
    _U_PROTO = bluetooth.UUID(0x2A4E)
    _U_BOOT_KBD_IN = bluetooth.UUID(0x2A22)
    _U_CCCD = bluetooth.UUID(0x2902)
    _U_REPREF = bluetooth.UUID(0x2908)

PAIR_SCAN_MS = 60000        # how long `pair()` looks for a keyboard
RECONNECT_INTERVAL_US = 640000   # a low-duty background scan for the
RECONNECT_WINDOW_US = 30000      # ...bonded keyboard: 5% of the air
CONNECT_MS = 8000
STEP_MS = 6000              # any one GATT step longer than this failed
REPEAT_DELAY_MS = 350       # usb_input.c's numbers
REPEAT_RATE_MS = 55

_ble = None
_st = {"status": "off", "why": "", "conn": None, "peer": None,
       "found": {}, "enc": False, "step": None, "wait": None, "since": 0,
       "next_try": 0, "log": []}
_bond = {"addr": None, "addr_type": 0, "name": "", "secrets": {}}
_dirty = [False]
# GATT findings for the connected keyboard
_g = {}
# decode state, shared by the IRQ (writes) and poll() (repeat)
_k = {"down": set(), "mods": 0, "held": 0, "held_mods": 0,
      "held_since": 0, "last_rep": 0}


# ---- the keyboard's HID usages -> surfer keys (usb_input.c's tables) --
_BASE = {}
_SHIFT = {}
for _i, _c in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _BASE[0x04 + _i] = _c
    _SHIFT[0x04 + _i] = _c.upper()
for _i, _c in enumerate("1234567890"):
    _BASE[0x1e + _i] = _c
    _SHIFT[0x1e + _i] = "!@#$%^&*()"[_i]
_BASE[0x2c] = _SHIFT[0x2c] = " "
for _i, _c in enumerate("-=[]\\"):
    _BASE[0x2d + _i] = _c
    _SHIFT[0x2d + _i] = "_+{}|"[_i]
for _i, _c in enumerate(";'`,./"):
    _BASE[0x33 + _i] = _c
    _SHIFT[0x33 + _i] = ':"~<>?'[_i]
_NAMED = {0x28: surfer.KEY_ENTER, 0x29: surfer.KEY_ESC,
          0x2a: surfer.KEY_BACKSPACE, 0x4a: surfer.KEY_HOME,
          0x4b: surfer.KEY_PGUP, 0x4c: surfer.KEY_DELETE,
          0x4d: surfer.KEY_END, 0x4e: surfer.KEY_PGDN,
          0x4f: surfer.KEY_RIGHT, 0x50: surfer.KEY_LEFT,
          0x51: surfer.KEY_DOWN, 0x52: surfer.KEY_UP}


def _kbd_int(_):
    raise KeyboardInterrupt


def _emit(u, mods):
    """One key going DOWN (or repeating): usb_input.c's emit_usage."""
    ctrl = (mods & 0x11) != 0
    alt = (mods & 0x44) != 0
    shift = (mods & 0x22) != 0
    if (ctrl or alt) and u == 0x2b:          # ctrl/alt+Tab: switch app
        surfer._key(surfer.KEY_TEXT, "\x1e", False, False)
        return
    if ctrl:
        if u == 0x06:                        # ^C: the VM's interrupt
            import micropython
            micropython.schedule(_kbd_int, None)
            return
        if u == 0x04:                        # ^A / ^E: readline's
            surfer._key(surfer.KEY_HOME, "", False, False)
            return
        if u == 0x08:
            surfer._key(surfer.KEY_END, "", False, False)
            return
        if 0x04 <= u <= 0x1d:                # ^letter: its control char
            surfer._key(surfer.KEY_TEXT, chr(u - 0x04 + 1), False, False)
            return
    kind = _NAMED.get(u)
    if kind is not None:
        surfer._key(kind, "", shift, ctrl)
        return
    if u == 0x2b:                            # tab, as a terminal sends it
        surfer._key(surfer.KEY_TEXT, "\t", shift, ctrl)
        return
    ch = (_SHIFT if shift else _BASE).get(u)
    if ch:
        surfer._key(surfer.KEY_TEXT, ch, shift, False)


def _keys_changed(down, mods):
    """A decoded report: the set of usages down and the modifier byte."""
    now = time.ticks_ms()
    for u in down:
        if u not in _k["down"]:
            _emit(u, mods)
            _k["held"], _k["held_mods"] = u, mods
            _k["held_since"] = _k["last_rep"] = now
    if _k["held"] and _k["held"] not in down:
        _k["held"] = 0
    _k["down"], _k["mods"] = down, mods


# ---- HID report map: just enough to find the keyboard's keys ----------
def _parse_report_map(data):
    """-> {report_id: [(bit_offset, size, count, is_var, usages_or_range)]}
    for INPUT fields on the Keyboard/Keypad page (7). usages_or_range is
    a list of usages (array fields and enumerated bitmaps) or a
    (min, max) tuple."""
    fields = {}
    i = 0
    page = size = count = rid = 0
    umin = umax = None
    usages = []
    offs = {}                       # per report id, bits used so far
    n = len(data)
    while i < n:
        b = data[i]
        i += 1
        if b == 0xFE:               # long item: skip
            ln = data[i]
            i += 2 + ln
            continue
        bsize = (0, 1, 2, 4)[b & 3]
        btype = (b >> 2) & 3
        tag = b >> 4
        v = 0
        for j in range(bsize):
            v |= data[i + j] << (8 * j)
        i += bsize
        if btype == 1:              # global
            if tag == 0:
                page = v
            elif tag == 7:
                size = v
            elif tag == 8:
                rid = v
            elif tag == 9:
                count = v
        elif btype == 2:            # local
            if tag == 0:
                usages.append(v & 0xFFFF)
            elif tag == 1:
                umin = v & 0xFFFF
            elif tag == 2:
                umax = v & 0xFFFF
        elif btype == 0:            # main
            if tag in (8, 9, 11):   # input / output / feature
                bits = size * count
                off = offs.get(rid, 0)
                if tag == 8 and not (v & 1) and page == 7:
                    if umin is not None and umax is not None:
                        rng = (umin, umax)
                    else:
                        rng = list(usages)
                    fields.setdefault(rid, []).append(
                        (off, size, count, bool(v & 2), rng))
                offs[rid] = off + bits
            usages = []
            umin = umax = None
    return fields


def _decode_report(rid, data):
    """-> (down_set, mods) from one input report: via the parsed map
    where there is one, else by SHAPE. A keyboard that only speaks the
    minimum MTU (the 8BitDo: 23) hands MicroPython's single-read
    gattc_read the first 22 bytes of its map and no more, which is the
    header and never an Input item -- but those 22 bytes say what the
    rest is: report 1 opens with the eight modifier bits, and the
    16-byte reports that follow are that byte plus a BITMAP, bit n of
    the rest meaning usage n (QMK's own NKRO layout; the morning's
    capture of random mashing decodes to g h f r j k e u n 2 3 4 6 7).
    An 8-byte report is the boot layout."""
    fields = _g.get("map", {}).get(rid)
    if not fields:
        if len(data) == 8:
            return _decode_boot(data)
        if len(data) >= 9:
            down = set()
            for i in range(1, len(data)):
                b = data[i]
                if not b:
                    continue
                for bit in range(8):
                    if b & (1 << bit):
                        u = (i - 1) * 8 + bit
                        if u >= 4:
                            down.add(u)
            return down, data[0]
        return None
    down = set()
    mods = 0
    total = len(data) * 8
    for off, size, count, is_var, rng in fields:
        for c in range(count):
            bit = off + c * size
            if bit + size > total:
                break
            val = 0
            for j in range(size):
                val |= ((data[(bit + j) >> 3] >> ((bit + j) & 7)) & 1) << j
            if is_var:
                if not val:
                    continue
                u = (rng[0] + c) if isinstance(rng, tuple) else \
                    (rng[c] if c < len(rng) else 0)
            else:
                u = val
            if 0xE0 <= u <= 0xE7:
                mods |= 1 << (u - 0xE0)
            elif u >= 4:
                down.add(u)
    return down, mods


def _decode_boot(data):
    if len(data) < 8:
        return None
    return set(u for u in data[2:8] if u >= 4), data[0]


# ---- the IRQ: NimBLE's task, GIL held ---------------------------------
def _adv_fields(adv):
    out = {}
    i = 0
    while i + 1 < len(adv):
        ln = adv[i]
        if ln == 0:
            break
        out.setdefault(adv[i + 1], []).append(bytes(adv[i + 2:i + 1 + ln]))
        i += 1 + ln
    return out


def _is_keyboard(f):
    u16 = b"".join(f.get(2, []) + f.get(3, []))
    app = f.get(0x19, [b""])[0]
    return b"\x12\x18" in u16 or app == b"\xc1\x03"


def _name_of(f):
    for t in (9, 8):
        if t in f:
            return f[t][0].decode("utf-8", "replace")
    return ""


def _irq(ev, data):
    if ev == _IRQ_SCAN_RESULT:
        addr_type, addr, adv_type, rssi, adv = data
        addr = bytes(addr)
        f = _adv_fields(bytes(adv))
        e = _st["found"].get(addr)
        if e is None:
            if not _is_keyboard(f) and addr != _bond["addr"]:
                return
            e = _st["found"][addr] = {"type": addr_type, "rssi": rssi,
                                      "name": "", "seen": time.ticks_ms()}
        e["rssi"], e["seen"] = rssi, time.ticks_ms()
        n = _name_of(f)
        if n:
            e["name"] = n
    elif ev == _IRQ_SCAN_DONE:
        _st["wait"] = None
    elif ev == _IRQ_PERIPHERAL_CONNECT:
        _st["conn"] = data[0]
        _st["wait"] = None
    elif ev == _IRQ_PERIPHERAL_DISCONNECT:
        _st["conn"] = None
        _st["enc"] = False
        _st["step"] = "lost"
        _k["down"], _k["held"] = set(), 0
    elif ev == _IRQ_GATTC_SERVICE_RESULT:
        conn, start, end, uuid = data
        if uuid == _U_HID:
            _g["svc"] = (start, end)
    elif ev == _IRQ_GATTC_CHARACTERISTIC_RESULT:
        conn, end_handle, value_handle, props, uuid = data
        _g.setdefault("chars", []).append(
            (value_handle, props, bluetooth.UUID(uuid)))   # ONE reused UUID object: copy it
    elif ev == _IRQ_GATTC_DESCRIPTOR_RESULT:
        conn, dsc_handle, uuid = data
        _g.setdefault("dscs", []).append((dsc_handle, bluetooth.UUID(uuid)))
    elif ev in (_IRQ_GATTC_SERVICE_DONE, _IRQ_GATTC_CHARACTERISTIC_DONE,
                _IRQ_GATTC_DESCRIPTOR_DONE):
        _st["wait"] = None
    elif ev == _IRQ_GATTC_READ_RESULT:
        conn, vh, nd = data
        _g.setdefault("read", {})[vh] = _g.get("read", {}).get(vh, b"") + bytes(nd)
    elif ev == _IRQ_GATTC_READ_DONE:
        _g["read_status"] = data[2]
        _st["wait"] = None
    elif ev == _IRQ_GATTC_WRITE_DONE:
        _g["write_status"] = data[2]
        _st["wait"] = None
    elif ev == _IRQ_GATTC_NOTIFY:
        conn, vh, nd = data
        kind = _g.get("inputs", {}).get(vh)
        if kind is None:
            return
        d = bytes(nd)
        r = _decode_boot(d) if kind == "boot" else _decode_report(kind, d)
        if r:
            _keys_changed(r[0], r[1])
    elif ev == _IRQ_MTU_EXCHANGED:
        _g["mtu"] = data[1]
        _st["wait"] = None
    elif ev == _IRQ_ENCRYPTION_UPDATE:
        conn, encrypted, authenticated, bonded, key_size = data
        _st["enc"] = bool(encrypted)
        _st["wait"] = None
    elif ev == _IRQ_GET_SECRET:
        sec_type, index, key = data
        if key is None:
            ks = [v for (t, k), v in _bond["secrets"].items() if t == sec_type]
            return ks[index] if index < len(ks) else None
        return _bond["secrets"].get((sec_type, bytes(key)))
    elif ev == _IRQ_SET_SECRET:
        sec_type, key, value = data
        if value is None:
            _bond["secrets"].pop((sec_type, bytes(key)), None)
        else:
            _bond["secrets"][(sec_type, bytes(key))] = bytes(value)
        _dirty[0] = True
        return True
    elif ev == _IRQ_PASSKEY_ACTION:
        # A keyboard that insists on a code would ask us to DISPLAY one
        # (we declare a display, it has keys). Not reached by the
        # keyboards seen so far; MicroPython 1.28 also drops this event
        # for connections we initiate (docs/mpy-1.28-passkey-central.patch).
        conn, action, passkey = data
        if action == 3:
            _st["why"] = "type 123456 on the keyboard, then Enter"
            _ble.gap_passkey(conn, action, 123456)
        elif action == 4:
            _ble.gap_passkey(conn, action, True)


# ---- the public face ------------------------------------------------
def supported():
    """Is there a BLE host here? The desktop and the browser have the
    host OS's own Bluetooth, which pairs keyboards itself."""
    return bluetooth is not None


def status():
    s = _st["status"]
    if s == "ready":
        return "%s connected" % (_bond["name"] or "keyboard")
    if s == "off":
        return "off"
    if _st["why"]:
        return "%s: %s" % (s, _st["why"])
    return s


def state():
    """The whole thing, for a UI: status, the keyboard we remember, and
    what a pairing scan has found so far."""
    return {"status": _st["status"], "why": _st["why"],
            "bond": dict(addr=_bond["addr"], name=_bond["name"]),
            "found": [(a, e["name"], e["rssi"], e["type"])
                      for a, e in _st["found"].items()],
            "connected": _st["status"] == "ready"}


def devices():
    """[(name, address, connected)] -- one at most, today."""
    if not _bond["addr"]:
        return []
    return [(_bond["name"] or "keyboard", _hex(_bond["addr"]),
             _st["status"] == "ready")]


def _hex(a):
    return ":".join("%02x" % b for b in a) if a else ""


def _say(msg):
    """A word on the GLASS: pairing is something a person does with a
    keyboard in one hand, so the instruction goes where they are looking.
    ui.alert is the machine's one modal, a tap dismisses it, and a second
    replaces the first -- exactly right for 'hold the button' followed by
    'connected'. Netted: bt must not depend on a screen existing."""
    try:
        import ui
        ui.alert(msg)
    except Exception:
        pass


def _load_bond():
    import appdata
    d = appdata.load("bt", None)
    if isinstance(d, dict) and d.get("addr"):
        _bond["addr"] = bytes(d["addr"])
        _bond["addr_type"] = int(d.get("addr_type", 0))
        _bond["name"] = str(d.get("name", ""))
        _bond["secrets"] = dict(d.get("secrets", {}))


def _identity_from_secrets():
    """The peer's identity address from the stored keys (Python byte
    order, plus its type), or None before a pairing has landed."""
    for (t, k), v in _bond["secrets"].items():
        if t == 2 and len(k) == 7:
            return bytes(reversed(k[1:7])), k[0]
    return None


def _save_bond():
    import appdata
    _dirty[0] = False
    ident = _identity_from_secrets()
    if ident and ident[0] != _bond["addr"]:
        _bond["addr"], _bond["addr_type"] = ident
    if not _bond["addr"]:
        appdata.forget("bt")
        return
    appdata.save("bt", {"addr": _bond["addr"], "addr_type": _bond["addr_type"],
                        "name": _bond["name"], "secrets": _bond["secrets"]})


def start():
    """Bring the host up if the pref says so. tulip.py calls this once at
    boot; returns False when there is nothing to do. The actual
    activate() happens in poll(), with retries -- at boot the SDIO link
    to the C6 may not be up yet (wifi.py's lesson)."""
    if not supported():
        return False
    import prefs
    if not prefs.get("bt_enabled"):
        return False
    return enable()


def enable():
    global _ble
    if not supported():
        return False
    if _ble is None:
        _ble = bluetooth.BLE()
    _load_bond()
    _st["status"], _st["why"], _st["next_try"] = "starting", "", 0
    return True


def disable():
    """Off: drop the connection and the host. The bond is kept."""
    if _ble is None:
        return
    try:
        if _st["conn"] is not None:
            _ble.gap_disconnect(_st["conn"])
        _ble.active(False)
    except Exception as e:
        print("bt: off: %s" % e)
    _st["status"], _st["conn"], _st["step"], _st["wait"] = "off", None, None, None
    _st["enc"] = False
    _st["found"] = {}


def pair(seconds=None):
    """Look for a keyboard in pairing mode and connect to the first one.
    A UI that wants to CHOOSE reads state()["found"] while this scans
    and calls connect(addr) itself."""
    if _st["status"] == "off":
        enable()
    _st["pairing"] = True
    _st["want_connect"] = False
    _st["pair_until"] = time.ticks_add(time.ticks_ms(), int((seconds or PAIR_SCAN_MS / 1000) * 1000))
    _st["found"] = {}
    _st["why"] = "hold the keyboard's pair button"
    _say("Bluetooth: hold the keyboard's pair button until its light\n"
         "blinks fast. Looking for it for the next minute...")
    if _st["status"] in ("idle", "watching"):
        _begin_scan(active=True)
    return True


def connect(addr, addr_type=None, name=""):
    """Connect to this address (bytes) -- from a pairing scan, or a UI."""
    e = _st["found"].get(addr)
    _bond["addr"] = bytes(addr)
    _bond["addr_type"] = int(addr_type if addr_type is not None else (e["type"] if e else 1))
    _bond["name"] = name or (e["name"] if e else "") or _bond["name"]
    if e is not None and _st.get("pairing"):
        _bond["secrets"] = {}       # a fresh pairing: fresh keys
    _st["want_connect"] = True


def forget():
    """The keyboard is a stranger again."""
    if _st["conn"] is not None and _ble:
        try:
            _ble.gap_disconnect(_st["conn"])
        except Exception:
            pass
    _bond["addr"], _bond["name"], _bond["secrets"] = None, "", {}
    _save_bond()
    _st["status"] = "idle" if _st["status"] != "off" else "off"


# ---- the state machine, one frame at a time --------------------------
def _now():
    return time.ticks_ms()


def _begin_scan(active):
    _st["found"] = {}
    if active:
        _ble.gap_scan(0, 30000, 30000, True)
    else:
        _ble.gap_scan(0, RECONNECT_INTERVAL_US, RECONNECT_WINDOW_US, False)
    _st["status"] = "scanning" if active else "watching"
    _st["scan_active"] = active


def _stop_scan():
    try:
        _ble.gap_scan(None)
    except Exception:
        pass


def _fail(why):
    _st["why"] = why
    _st["log"].append(why)
    if _st.get("pairing"):
        _st["found"] = {}
    if _st["conn"] is not None:
        try:
            _ble.gap_disconnect(_st["conn"])
        except Exception:
            pass
    _st["conn"], _st["step"], _st["wait"] = None, None, None
    _st["status"] = "idle"
    _st["next_try"] = time.ticks_add(_now(), 2000)


def _wait_for(step, ms=STEP_MS):
    _st["step"], _st["wait"] = step, step
    _st["since"] = time.ticks_add(_now(), ms)


def _waited_out():
    return _st["wait"] is not None and time.ticks_diff(_now(), _st["since"]) > 0


def _repeat():
    if not _k["held"] or _st["status"] != "ready":
        return
    now = _now()
    if time.ticks_diff(now, _k["held_since"]) > REPEAT_DELAY_MS and \
            time.ticks_diff(now, _k["last_rep"]) > REPEAT_RATE_MS:
        _k["last_rep"] = now
        _emit(_k["held"], _k["held_mods"])


def poll():
    """One frame of the state machine. Nothing here blocks."""
    if _ble is None or _st["status"] == "off":
        return
    if _dirty[0]:
        _save_bond()
    s = _st["status"]
    if s == "starting":
        if time.ticks_diff(_now(), _st["next_try"]) < 0:
            return
        try:
            _ble.irq(_irq)
            _ble.active(True)
            _ble.config(gap_name="Tulip 2")
            # gattc_read is ONE ATT read, so a characteristic comes back
            # cut at MTU-1: at the default 23 that is the first 22 bytes
            # of a Report Map, which is its header and not one Input item
            # (measured -- the parser found no keys at all). Ask for room.
            _ble.config(mtu=256)
            # bonding on; no MITM, since a keyboard is what we are pairing
            # and a host with no display pairs Just Works (the 8BitDo's
            # own choice). io=0 says we could DISPLAY one if asked.
            _ble.config(bond=True, mitm=False, le_secure=True, io=0)
        except Exception as e:
            _st["why"] = "radio not up yet (%s)" % e
            _st["next_try"] = time.ticks_add(_now(), 1000)
            return
        _st["status"], _st["why"] = "idle", ""
        return
    if s == "idle":
        if _st.get("want_connect"):
            _connect_now()
        elif _st.get("pairing"):
            _begin_scan(active=True)
        elif _bond["addr"] and time.ticks_diff(_now(), _st["next_try"]) >= 0:
            _begin_scan(active=False)
        _repeat()
        return
    if s in ("scanning", "watching"):
        if _st.get("want_connect"):
            _stop_scan()
            _connect_now()
            return
        if s == "scanning" and time.ticks_diff(_now(), _st["pair_until"]) > 0:
            _stop_scan()
            _st["pairing"] = False
            _st["status"], _st["why"] = "idle", "no keyboard seen"
            _say("Bluetooth: no keyboard seen. Put it in pairing mode and\n"
                 "try `pair...` again.")
            return
        if s == "scanning":
            # pair(): take the first keyboard that shows up
            best = None
            for a, e in _st["found"].items():
                if best is None or e["rssi"] > _st["found"][best]["rssi"]:
                    best = a
            if best is not None and time.ticks_diff(_now(), _st["found"][best]["seen"]) < 3000:
                e = _st["found"][best]
                if e["name"] or time.ticks_diff(_now(), e["seen"]) > 800:
                    connect(best)
        else:
            e = _st["found"].get(_bond["addr"])
            if e is not None:
                _st["want_connect"] = True
        return
    if s == "connecting":
        if _st["conn"] is not None:
            _st["status"], _st["why"] = "setting up", ""
            _g.clear()
            _gatt_next(None)
        elif _waited_out():
            try:
                _ble.gap_connect(None)
            except Exception:
                pass
            _fail("could not connect")
        return
    if s == "setting up":
        if _st["step"] == "lost":
            _fail("keyboard went away")
            return
        if _st["wait"] is None:
            _gatt_next(_st["step"])
        elif _waited_out():
            _fail("%s timed out" % _st["step"])
        return
    if s == "ready":
        if _st["step"] == "lost":
            _st["status"], _st["why"] = "idle", "keyboard went away"
            _st["step"] = None
            _st["next_try"] = 0
            return
        _repeat()


def _connect_now():
    _st["want_connect"] = False
    _st["status"], _st["why"] = "connecting", ""
    _st["conn"] = None
    try:
        _ble.gap_connect(_bond["addr_type"], _bond["addr"], CONNECT_MS)
    except Exception as e:
        _fail("connect: %s" % e)
        return
    _wait_for("connect", CONNECT_MS + 2000)


# The GATT setup as a ladder of steps, each ONE call, each answered by
# an IRQ that clears _st["wait"]; poll() climbs a rung a frame.
def _gatt_next(done):
    conn = _st["conn"]
    if done is None:
        # encryption first: the HID characteristics refuse a plain link
        if _st["enc"]:
            return _gatt_next("pair")
        try:
            _ble.gap_pair(conn)
        except OSError as e:
            if e.errno != 120:           # EALREADY: the keyboard asked first
                return _fail("pair: %s" % e)
        _wait_for("pair", 15000)
    elif done == "pair":
        if not _st["enc"]:
            return _fail("pairing failed")
        _dirty[0] = True
        _ble.gattc_exchange_mtu(conn)
        _wait_for("mtu")
    elif done == "mtu":
        _ble.gattc_discover_services(conn)
        _wait_for("services")
    elif done == "services":
        if "svc" not in _g:
            return _fail("no HID service")
        _ble.gattc_discover_characteristics(conn, *_g["svc"])
        _wait_for("characteristics")
    elif done == "characteristics":
        _ble.gattc_discover_descriptors(conn, *_g["svc"])
        _wait_for("descriptors")
    elif done == "descriptors":
        # pair every descriptor with the characteristic value it follows
        chars = sorted(_g.get("chars", []))
        byvh = {}
        for dh, du in sorted(_g.get("dscs", [])):
            owner = None
            for vh, props, uu in chars:
                if vh < dh:
                    owner = vh
            if owner is not None:
                byvh.setdefault(owner, {})[du] = dh
        _g["byvh"] = byvh
        proto = [vh for vh, p, u in chars if u == _U_PROTO]
        boot = [vh for vh, p, u in chars if u == _U_BOOT_KBD_IN and (p & 0x10)]
        _g["reports"] = [vh for vh, p, u in chars if u == _U_REPORT and (p & 0x10)]
        _g["inputs"] = {}
        # REPORT protocol, always. Boot protocol looked like the safe
        # choice -- an 8-byte layout nothing can misparse -- and the
        # 8BitDo accepted the mode switch, read back 0, and then sent
        # NOTHING on its boot report; in report mode it types. So the
        # Report Map is read and parsed whenever there is one, and the
        # boot report is subscribed as well, decoded by its own shape
        # if a keyboard ever uses it.
        _g["mode"] = "report"
        if proto:
            _ble.gattc_write(conn, proto[0], b"\x01", 0)   # Protocol Mode = report
        if boot:
            _g["inputs"][boot[0]] = "boot"
        rmap = [vh for vh, p, u in chars if u == _U_REPORT_MAP]
        if not rmap:
            if not boot:
                return _fail("no report map and no boot report")
            _g["mode"] = "boot"
            _g["todo"] = [byvh.get(boot[0], {}).get(_U_CCCD)]
            return _gatt_next("subscribe")
        _g["read"] = {}
        _ble.gattc_read(conn, rmap[0])
        _g["rmap_vh"] = rmap[0]
        _wait_for("report map")
    elif done == "report map":
        data = _g.get("read", {}).get(_g["rmap_vh"], b"")
        if not data:
            return _fail("empty report map")
        _g["rmap"] = data
        _g["map"] = _parse_report_map(data)
        # which report id each Report characteristic carries: its
        # Report Reference descriptor, read one at a time
        _g["refs"] = [(vh, _g["byvh"].get(vh, {}).get(_U_REPREF)) for vh in _g["reports"]]
        _g["refs"] = [(vh, dh) for vh, dh in _g["refs"] if dh]
        return _gatt_next("ref")
    elif done == "ref":
        if _g.get("ref_vh") is not None:
            v = _g.get("read", {}).get(_g["ref_dh"], b"")
            if len(v) >= 2 and v[1] == 1:          # an INPUT report
                _g["inputs"][_g["ref_vh"]] = v[0]
        if _g["refs"]:
            vh, dh = _g["refs"].pop(0)
            _g["ref_vh"], _g["ref_dh"] = vh, dh
            _g["read"] = {}
            _ble.gattc_read(conn, dh)
            _wait_for("ref")
            return
        if not _g["inputs"]:
            return _fail("no input report")
        _g["todo"] = [_g["byvh"].get(vh, {}).get(_U_CCCD) for vh in _g["inputs"]]
        return _gatt_next("subscribe")
    elif done == "subscribe":
        todo = [h for h in _g.get("todo", []) if h]
        if todo:
            _g["todo"] = todo[1:]
            _ble.gattc_write(conn, todo[0], b"\x01\x00", 1)   # notify on
            _wait_for("subscribe")
            return
        _st["status"], _st["why"], _st["step"] = "ready", "", None
        _st["pairing"] = False
        _dirty[0] = True
        print("bt: %s connected (%s protocol)" % (_bond["name"] or "keyboard", _g["mode"]))
        _say("Bluetooth: %s connected - type away." % (_bond["name"] or "keyboard"))
