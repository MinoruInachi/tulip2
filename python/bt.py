"""bt — Bluetooth LE keyboards and mice, into surfer's key queue and pointer.

    bt.pair()          # scan for a keyboard or mouse in pairing mode
    bt.status()        # what it is doing, in a sentence
    bt.devices()       # [(name, kind, address, connected)]
    bt.forget()        # drop every bond; forget("mouse") drops one
    bt.log("mouse")    # the last raw input reports, for a decode question

A state machine POLLED from tulip.py's tick beside wifi.poll(), because
nothing here may block a frame: the radio is the ESP32-C6 on the far
end of the SDIO link and every call is an RPC over it. It starts when
the `bt_enabled` pref says so (off by default), remembers ONE KEYBOARD
AND ONE MOUSE (each its address, kind and name; the keys the pairings
made in one shared store), and reconnects to each on its own whenever
it advertises -- so a device put to sleep and woken comes back without
a word. NimBLE here allows four connections, so both at once is fine.

THE RADIO IS BLE ONLY. The C6 has no Classic Bluetooth, so an Apple
Magic Keyboard, a Magic Mouse or a Keychron K series never appears here
at all (docs/bluetooth_exploration.md). Brought up on the 8BitDo Retro
keyboard and the Microsoft Bluetooth Mouse (RJN-00001).

Each device is a PEER: its own connection, its own GATT setup ladder
(encrypt, MTU, discover the HID service, read the Report Map and the
Report References, subscribe to the inputs), and its own decode. Only
one peer connects or sets up at a time -- NimBLE takes one pending
gap_connect, and a pairing's keys are attributed to the peer that is
pairing -- and the scan is shared: an active one while pair() looks, a
low-duty passive one while a remembered device is away.

WHAT A PEER IS comes from its Report Map's first collection (Generic
Desktop, usage 6 keyboard or 2 mouse), and from the advertisement's
appearance (0x03C1 / 0x03C2) before there is a map to read.

KEYBOARDS: a HID input report has two dialects, the 8-byte BOOT report
(modifiers, reserved, six usages) that drivers/usb_input.c decodes, and
the keyboard's own REPORT-protocol layout from its Report Map -- the
8BitDo's is a 16-byte bitmap, one bit per key. Report protocol is
asked for, the map is read and parsed where it can be, and otherwise
each report is decoded by its shape. From there the decode is
usb_input.c's, in Python: the same usage table, the same ctrl+letter
control characters, ^C as the VM's interrupt, ctrl/alt+Tab as the app
switch, and the same repeat timing.

MICE: the pointer is the USB mouse's own, in C -- c_panel.mouse_feed()
moves it and c_panel.mouse_present() counts this mouse in, so the
arrow, a click as a touch, the right button as a second finger and the
wheel need nothing new above drivers/usb_input.c. Both devices seen so
far allow only the minimum MTU (23), so a single gattc_read returns
22 bytes of the Report Map: the header, which names the pointer's
report id, and not the field widths. So the pointer report is decoded
BY SHAPE (_decode_mouse, from the reports the Microsoft mouse sends).

Bonds are kept in appdata ("bt"), not in NimBLE's NVS: MicroPython's
`bluetooth` module hands the keys to Python (_IRQ_GET/SET_SECRET) and
stores nothing itself. The IRQ handler runs on NimBLE's task with the
GIL; it decodes right there (surf_key_event and the pointer feed are
built to be called from another task -- the USB driver does), and
leaves anything that touches the filesystem or issues GATT calls to
poll(), which runs on the main thread.
"""
import sys
import time

try:
    import bluetooth
except ImportError:                      # desktop, web: no BLE here
    bluetooth = None
try:
    import c_panel
    if not hasattr(c_panel, "mouse_feed"):
        c_panel = None
except ImportError:
    c_panel = None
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
    _U_BOOT_MOUSE_IN = bluetooth.UUID(0x2A33)
    _U_CCCD = bluetooth.UUID(0x2902)
    _U_REPREF = bluetooth.UUID(0x2908)

PAIR_SCAN_MS = 60000        # how long `pair()` looks for a device
RECONNECT_INTERVAL_US = 640000   # a low-duty background scan for the
RECONNECT_WINDOW_US = 30000      # ...remembered devices: 5% of the air
CONNECT_MS = 8000
# THE LINK'S PACE. With no interval given MicroPython asks for NimBLE's
# INITIAL one, 30-50 ms: a mouse on it reports in clumps every few
# frames, and the pointer visibly trails the hand. 7.5 ms is the BLE
# floor and what a mouse is built for; a keyboard is happy there too.
CONN_ITVL_MIN_US = 7500
CONN_ITVL_MAX_US = 15000
STEP_MS = 6000              # any one GATT step longer than this failed
REPEAT_DELAY_MS = 350       # usb_input.c's numbers
REPEAT_RATE_MS = 55
LOG_N = 48                  # raw input reports kept per peer, for log()
KINDS = ("keyboard", "mouse")

_ble = None
# the radio and the shared scan
_st = {"status": "off", "why": "", "found": {}, "scan": None,
       "pairing": False, "pair_until": 0, "busy": None, "next_try": 0}
_secrets = {}               # (type, key) -> value, every bond's together
_dirty = [False]
_peers = []                 # Peer objects: at most one per kind
# keyboard decode state, shared by the IRQ (writes) and poll() (repeat)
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


def _decode_report(rid, data, rmap):
    """-> (down_set, mods) from one keyboard input report: via the
    parsed map where there is one, else by SHAPE. A keyboard that only
    speaks the minimum MTU (the 8BitDo: 23) hands MicroPython's
    single-read gattc_read the first 22 bytes of its map and no more,
    which is the header and never an Input item -- but those 22 bytes
    say what the rest is: report 1 opens with the eight modifier bits,
    and the 16-byte reports that follow are that byte plus a BITMAP,
    bit n of the rest meaning usage n (QMK's own NKRO layout). An
    8-byte report is the boot layout."""
    fields = (rmap or {}).get(rid)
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




# ---- a mouse report, by shape -----------------------------------------
def _s16(lo, hi):
    v = lo | (hi << 8)
    return v - 0x10000 if v & 0x8000 else v


def _s12(v):
    return v - 0x1000 if v & 0x800 else v


def _s8(v):
    return v - 0x100 if v & 0x80 else v


def _decode_mouse(data):
    """-> (dx, dy, buttons, wheel) from one pointer report, BY SHAPE --
    the Report Map that would say the field widths is cut off at 22
    bytes on a minimum-MTU link. The first byte is the buttons on every
    layout seen (the map's header says so: Button page, usage 1 up,
    before X), and what follows is told apart by length:

        4 / 5   boot-like: dx, dy, wheel (, pan) as int8
        6       dx and dy as 12-bit fields packed in three bytes
        7, 8    dx and dy as int16, then wheel and pan as int8
        9+      dx, dy, wheel and pan, all int16 -- the Microsoft
                Bluetooth Mouse, read off its live reports 2026-10-06:
                byte 0 is 1 / 2 / 4 for left / right / middle, and a
                wheel notch is ffff or 0100 in bytes 5-6"""
    n = len(data)
    if n < 3:
        return None
    b = data[0]
    if n <= 5:
        return _s8(data[1]), _s8(data[2]), b, _s8(data[3]) if n > 3 else 0
    if n == 6:
        dx = _s12(data[1] | ((data[2] & 0x0F) << 8))
        dy = _s12((data[2] >> 4) | (data[3] << 4))
        return dx, dy, b, _s8(data[4])
    if n >= 9:
        return _s16(data[1], data[2]), _s16(data[3], data[4]), b, _s16(data[5], data[6])
    return _s16(data[1], data[2]), _s16(data[3], data[4]), b, _s8(data[5])


def _decode_boot_mouse(data):
    if len(data) < 3:
        return None
    return _s8(data[1]), _s8(data[2]), data[0], _s8(data[3]) if len(data) > 3 else 0


def _map_kind(data):
    """'keyboard' / 'mouse' from a Report Map's first Generic Desktop
    usage, None where it does not say."""
    for i in range(len(data) - 3):
        if data[i] == 0x05 and data[i + 1] == 0x01 and data[i + 2] == 0x09:
            u = data[i + 3]
            if u == 0x06:
                return "keyboard"
            if u == 0x02:
                return "mouse"
    return None


def _map_pointer_id(data):
    """The report id of a mouse map's first collection (the 0x85 item
    after usage 2), which the header carries even when the fields are
    cut off -- 1 on the Microsoft mouse."""
    seen_mouse = False
    for i in range(len(data) - 1):
        if data[i] == 0x09 and data[i + 1] == 0x02:
            seen_mouse = True
        elif seen_mouse and data[i] == 0x85:
            return data[i + 1]
    return None


# ---- advertisements ---------------------------------------------------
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


def _adv_kind(f):
    """'keyboard' / 'mouse' / 'hid' / None from an advertisement."""
    app = f.get(0x19, [b""])[0]
    if app == b"\xc1\x03":
        return "keyboard"
    if app == b"\xc2\x03":
        return "mouse"
    u16 = b"".join(f.get(2, []) + f.get(3, []))
    return "hid" if b"\x12\x18" in u16 else None


def _name_of(f):
    for t in (9, 8):
        if t in f:
            return f[t][0].decode("utf-8", "replace")
    return ""



# ---- one remembered device ---------------------------------------------
class Peer:
    def __init__(self, addr, addr_type, kind, name="", keys=()):
        self.addr = bytes(addr)
        self.addr_type = int(addr_type)
        self.kind = kind
        self.name = name
        self.keys = set(keys)        # which entries of _secrets are this one's
        self.status = "idle"         # idle / connecting / setting up / ready
        self.why = ""
        self.conn = None
        self.enc = False
        self.step = None
        self.wait = None
        self.since = 0
        self.next_try = 0
        self.want_connect = False
        self.fresh = False           # being paired now: keys are new
        self.g = {}
        self.log = []
        self.mouse_on = False        # counted in at c_panel.mouse_present
        self.c_fed = False           # its pointer report is decoded in C

    def label(self):
        return self.name or self.kind

    def record(self):
        return {"addr": self.addr, "addr_type": self.addr_type,
                "kind": self.kind, "name": self.name,
                "keys": sorted(self.keys)}


def _peer_by_conn(conn):
    for p in _peers:
        if p.conn == conn:
            return p
    return None


def _peer_by_addr(addr):
    addr = bytes(addr)
    for p in _peers:
        if p.addr == addr:
            return p
    return None


def _peer_of(kind):
    for p in _peers:
        if p.kind == kind:
            return p
    return None


def _arm_c_mouse(p, on):
    """Hand the pointer report to C (drivers/port_p4.c's NimBLE GAP
    listener), which decodes it on the radio stack's own task: the
    Python IRQ waits for the GIL, which the host loop holds for all of
    surfer.tick(), so a Python-fed pointer moves once a frame at best and
    trails the hand. Python keeps the event for log() either way."""
    if c_panel is None or not hasattr(c_panel, "ble_mouse"):
        p.c_fed = False
        return
    try:
        if on:
            vh = None
            for h, k in p.g.get("inputs", {}).items():
                if k == p.g.get("pointer"):
                    vh = h
            if vh is None or p.conn is None:
                p.c_fed = False
                return
            p.c_fed = c_panel.ble_mouse(p.conn, vh) is not None
        else:
            c_panel.ble_mouse(None)
            p.c_fed = False
    except Exception as e:
        print("bt: the C pointer path: %s" % e)
        p.c_fed = False


def _mouse_count(p, on):
    if not on and p.c_fed:
        _arm_c_mouse(p, False)
    if c_panel is None or p.mouse_on == on:
        return
    p.mouse_on = on
    try:
        c_panel.mouse_present(on)
    except Exception:
        pass


# ---- the IRQ: NimBLE's task, GIL held ---------------------------------
def _irq(ev, data):
    if ev <= 3:                      # a central: that is Bluetooth MIDI
        if _st.get("midi"):
            import btmidi
            btmidi.irq(ev, data)
        return
    if ev == _IRQ_SCAN_RESULT:
        addr_type, addr, adv_type, rssi, adv = data
        addr = bytes(addr)
        f = _adv_fields(bytes(adv))
        e = _st["found"].get(addr)
        if e is None:
            kind = _adv_kind(f)
            if kind is None and _peer_by_addr(addr) is None:
                return
            e = _st["found"][addr] = {"type": addr_type, "rssi": rssi,
                                      "name": "", "kind": kind,
                                      "seen": time.ticks_ms()}
        e["rssi"], e["seen"] = rssi, time.ticks_ms()
        n = _name_of(f)
        if n:
            e["name"] = n
        return
    if ev == _IRQ_SCAN_DONE:
        _st["scan"] = None
        return
    if ev == _IRQ_PERIPHERAL_CONNECT:
        conn, addr_type, addr = data
        p = _peer_by_addr(addr) or _st["busy"]
        if p is not None:
            p.conn = conn
            p.wait = None
        return
    if ev == _IRQ_GET_SECRET:
        sec_type, index, key = data
        if key is None:
            ks = [v for (t, k), v in _secrets.items() if t == sec_type]
            return ks[index] if index < len(ks) else None
        return _secrets.get((sec_type, bytes(key)))
    if ev == _IRQ_SET_SECRET:
        sec_type, key, value = data
        k = (sec_type, bytes(key))
        if value is None:
            _secrets.pop(k, None)
        else:
            _secrets[k] = bytes(value)
            if _st["busy"] is not None:
                _st["busy"].keys.add(k)   # a pairing's keys are its peer's
        _dirty[0] = True
        return True
    if ev == _IRQ_PASSKEY_ACTION:
        # A device that insists on a code would ask us to DISPLAY one
        # (we declare a display). Not reached by the devices seen so far;
        # MicroPython 1.28 also drops this event for connections we
        # initiate (docs/mpy-1.28-passkey-central.patch).
        conn, action, passkey = data
        if action == 3:
            _st["why"] = "type 123456 on the keyboard, then Enter"
            _ble.gap_passkey(conn, action, 123456)
        elif action == 4:
            _ble.gap_passkey(conn, action, True)
        return
    # everything else names its connection first
    p = _peer_by_conn(data[0])
    if p is None:
        return
    if ev == _IRQ_PERIPHERAL_DISCONNECT:
        p.conn = None
        p.enc = False
        p.step = "lost"
        if p.kind == "keyboard":
            _k["down"], _k["held"] = set(), 0
        elif p.mouse_on and c_panel is not None:
            try:
                c_panel.mouse_feed(0, 0, 0)       # nothing left pressed
            except Exception:
                pass
            _mouse_count(p, False)
    elif ev == _IRQ_GATTC_SERVICE_RESULT:
        conn, start, end, uuid = data
        if uuid == _U_HID:
            p.g["svc"] = (start, end)
    elif ev == _IRQ_GATTC_CHARACTERISTIC_RESULT:
        conn, end_handle, value_handle, props, uuid = data
        p.g.setdefault("chars", []).append(
            (value_handle, props, bluetooth.UUID(uuid)))   # ONE reused UUID object: copy it
    elif ev == _IRQ_GATTC_DESCRIPTOR_RESULT:
        conn, dsc_handle, uuid = data
        p.g.setdefault("dscs", []).append((dsc_handle, bluetooth.UUID(uuid)))
    elif ev in (_IRQ_GATTC_SERVICE_DONE, _IRQ_GATTC_CHARACTERISTIC_DONE,
                _IRQ_GATTC_DESCRIPTOR_DONE):
        p.wait = None
    elif ev == _IRQ_GATTC_READ_RESULT:
        conn, vh, nd = data
        r = p.g.setdefault("read", {})
        r[vh] = r.get(vh, b"") + bytes(nd)
    elif ev == _IRQ_GATTC_READ_DONE:
        p.g["read_status"] = data[2]
        p.wait = None
    elif ev == _IRQ_GATTC_WRITE_DONE:
        p.g["write_status"] = data[2]
        p.wait = None
    elif ev == _IRQ_GATTC_NOTIFY:
        conn, vh, nd = data
        kind = p.g.get("inputs", {}).get(vh)
        if kind is None:
            return
        d = bytes(nd)
        p.log.append((time.ticks_ms(), kind, d))
        if len(p.log) > LOG_N:
            p.log.pop(0)
        if p.kind == "mouse":
            if kind == "boot":
                r = _decode_boot_mouse(d)
            elif kind == p.g.get("pointer"):
                r = _decode_mouse(d)
            else:
                r = None
            # the pointer report itself is decoded in C, on NimBLE's
            # task, when that is armed (p.c_fed) -- see _arm_c_mouse
            if r and c_panel is not None and p.mouse_on and not (
                    p.c_fed and kind == p.g.get("pointer")):
                c_panel.mouse_feed(r[0], r[1], r[2], r[3])
        else:
            rmap = p.g.get("map")
            r = _decode_boot(d) if kind == "boot" else _decode_report(kind, d, rmap)
            if r:
                _keys_changed(r[0], r[1])
    elif ev == _IRQ_MTU_EXCHANGED:
        p.g["mtu"] = data[1]
        p.wait = None
    elif ev == _IRQ_ENCRYPTION_UPDATE:
        conn, encrypted, authenticated, bonded, key_size = data
        p.enc = bool(encrypted)
        p.wait = None


# ---- the public face ------------------------------------------------
def supported():
    """Is there a BLE host here? The desktop and the browser have the
    host OS's own Bluetooth, which pairs keyboards and mice itself."""
    return bluetooth is not None


def status():
    s = _st["status"]
    if s == "off":
        return "off"
    if _st["pairing"]:
        return "scanning: %s" % (_st["why"] or "hold the pair button")
    parts = []
    for p in _peers:
        if p.status == "ready":
            parts.append("%s connected" % p.label())
        elif p.why:
            parts.append("%s: %s" % (p.label(), p.why))
        else:
            parts.append("%s %s" % (p.label(), p.status))
    if parts:
        return ", ".join(parts)
    if s == "starting":
        return "starting" + (": " + _st["why"] if _st["why"] else "")
    return _st["why"] or "idle"


def state():
    """The whole thing, for a UI. `status` and `bond` keep the shape the
    settings page reads (the first remembered device stands for 'the
    bond'); `devices` is everything."""
    if _st["status"] == "off":
        top = "off"
    elif _st["pairing"]:
        top = "scanning"
    elif any(p.status == "ready" for p in _peers):
        top = "ready"
    else:
        top = _st["status"]
    first = _peers[0] if _peers else None
    return {"status": top, "why": _st["why"],
            "bond": dict(addr=first.addr if first else None,
                         name=first.label() if first else ""),
            "found": [(a, e["name"], e["rssi"], e["type"])
                      for a, e in _st["found"].items()
                      if e.get("kind")],
            "connected": any(p.status == "ready" for p in _peers),
            "devices": devices()}


def devices():
    """[(name, kind, address, connected)] for every remembered device."""
    return [(p.label(), p.kind, _hex(p.addr), p.status == "ready")
            for p in _peers]


def log(kind="mouse"):
    """That device's last raw input reports: [(ms, report id, bytes)].
    For the question a by-shape decode leaves open -- move the mouse,
    then read what it actually sent. While the C pointer path is armed
    the MOUSE's pointer report never reaches Python (drivers/port_p4.c
    keeps it from the GIL), so its log holds the other reports only;
    c_panel.ble_mouse() counts the pointer ones."""
    p = _peer_of(kind)
    return list(p.log) if p else []


def _hex(a):
    return ":".join("%02x" % b for b in a) if a else ""


def _say(msg):
    """A word on the GLASS: pairing is something a person does with a
    device in one hand, so the instruction goes where they are looking.
    ui.alert is the machine's one modal, a tap dismisses it, and a second
    replaces the first. Netted: bt must not depend on a screen."""
    try:
        import ui
        ui.alert(msg)
        _said[0] = ui._alert[0]
    except Exception:
        pass


_said = [None]          # the alert _say put up last


def _unsay():
    """Take our message down, if it is still the one on the glass."""
    try:
        import ui
        if _said[0] is not None and ui._alert[0] is _said[0]:
            ui._ask_dismiss()
    except Exception:
        pass
    _said[0] = None


def _load_bonds():
    """appdata "bt": {"devices": [...], "secrets": {...}}, or the older
    one-keyboard shape {"addr", "addr_type", "name", "secrets"}, which
    becomes a keyboard holding every key there was."""
    import appdata
    del _peers[:]
    _secrets.clear()
    d = appdata.load("bt", None)
    if not isinstance(d, dict):
        return
    _secrets.update(d.get("secrets", {}) or {})
    if "devices" in d:
        for r in d["devices"] or ():
            try:
                _peers.append(Peer(r["addr"], r.get("addr_type", 0),
                                   r.get("kind", "keyboard"), r.get("name", ""),
                                   [tuple(k) for k in r.get("keys", ())]))
            except Exception as e:
                print("bt: a remembered device was unreadable: %s" % e)
    elif d.get("addr"):
        _peers.append(Peer(d["addr"], d.get("addr_type", 0), "keyboard",
                           d.get("name", ""), list(_secrets.keys())))


def _identity(p):
    """The peer's identity address from ITS keys (Python byte order,
    plus its type), or None. A keyboard can change its air address on
    every pairing (the 8BitDo does); the identity is what is stored."""
    for t, k in p.keys:
        if t == 2 and len(k) == 7:
            return bytes(reversed(k[1:7])), k[0]
    return None


def _save_bonds():
    import appdata
    _dirty[0] = False
    for p in _peers:
        ident = _identity(p)
        if ident and ident[0] != p.addr and p.conn is None:
            p.addr, p.addr_type = ident
    if not _peers and not _secrets:
        appdata.forget("bt")
        return
    appdata.save("bt", {"devices": [p.record() for p in _peers],
                        "secrets": dict(_secrets)})


def start():
    """Bring the host up if the pref says so. tulip.py calls this once at
    boot; returns False when there is nothing to do. The actual
    activate() happens in poll(), with retries -- at boot the SDIO link
    to the C6 may not be up yet (wifi.py's lesson)."""
    if not supported():
        return False
    import prefs
    if not (prefs.get("bt_enabled") or prefs.get("bt_midi")):
        return False
    return enable()


def apply():
    """Make the radio match the two prefs: bt_enabled (keyboards and
    mice) and bt_midi (Bluetooth MIDI, btmidi.py). The host is cycled,
    because the MIDI service can only be registered on a host with
    nothing connected; a remembered keyboard reconnects on its own."""
    if not supported():
        return False
    import prefs
    want = bool(prefs.get("bt_enabled") or prefs.get("bt_midi"))
    if _ble is None or _st["status"] == "off":
        return enable() if want else False
    disable(restart=want)
    return want


def enable():
    global _ble
    if not supported():
        return False
    import prefs
    if _ble is None:
        _ble = bluetooth.BLE()
    _load_bonds()
    # the bonds are loaded either way (saving must not forget them); the
    # keyboard and mouse work in poll() only runs with its pref on
    _st["hid"] = bool(prefs.get("bt_enabled"))
    _st["midi"] = bool(prefs.get("bt_midi"))
    _st["status"], _st["why"], _st["next_try"] = "starting", "", 0
    return True


STOP_MS = 1500              # how long a shutdown waits for goodbyes
STOP_SETTLE_MS = 300        # ...and the least it waits after asking


def disable(restart=False):
    """Off: drop the connections and the host. The bonds are kept.

    IN TWO STEPS, the second from poll(): everything connected is asked
    to leave here, and the host is only powered off once the MIDI
    central has gone (or STOP_MS has passed). Powering it off in the
    same breath, under a live connection, reset the board -- reported
    as "I unchecked Bluetooth MIDI and Tulip rebooted". `restart` brings
    it straight back up afterwards, which is how apply() changes what
    the host is carrying."""
    if _ble is None or _st["status"] == "off":
        if restart:
            enable()
        return
    if _st["status"] == "stopping":
        _st["restart"] = restart
        return
    had = _st["status"] != "starting"     # was the host ever up?
    if _st["scan"] is not None:
        try:
            _ble.gap_scan(None)
        except Exception:
            pass
    for p in _peers:
        try:
            if p.conn is not None:
                _ble.gap_disconnect(p.conn)
        except Exception:
            pass
        _mouse_count(p, False)
        p.conn, p.step, p.wait, p.enc, p.status = None, None, None, False, "idle"
    if _st.get("midi"):
        import btmidi
        btmidi.hangup()
    _st["scan"], _st["busy"] = None, None
    _st["found"] = {}
    _st["pairing"] = False
    _st["restart"] = restart
    _st["was_up"] = had
    _st["stop_asked"] = _now()
    _st["status"] = "stopping"


def _stop_poll():
    """poll()'s half of disable()."""
    waited = time.ticks_diff(_now(), _st["stop_asked"])
    if _st["was_up"]:
        if waited < STOP_SETTLE_MS:
            return
        if _st.get("midi") and waited < STOP_MS:
            import btmidi
            if btmidi.connected():
                return
    if _st.get("midi"):
        import btmidi
        btmidi.down()
    try:
        _ble.active(False)
    except Exception as e:
        print("bt: off: %s" % e)
    _st["status"] = "off"
    if _st.get("restart"):
        _st["restart"] = False
        enable()
        _st["next_try"] = time.ticks_add(_now(), 500)


def pair(seconds=None):
    """Look for a keyboard or mouse in pairing mode and connect to the
    first one seen. A new device of a kind already remembered REPLACES
    that one: one keyboard and one mouse."""
    if _st["status"] == "off":
        enable()
    elif _st["status"] == "stopping":
        _st["restart"] = True
        return False
    _st["hid"] = True
    _st["pairing"] = True
    _st["pair_until"] = time.ticks_add(time.ticks_ms(), int((seconds or PAIR_SCAN_MS / 1000) * 1000))
    _st["found"] = {}
    _st["why"] = "hold the pair button"
    _say("Bluetooth: hold the keyboard's or mouse's pair button until\n"
         "its light blinks. Looking for it for the next minute...")
    if _st["scan"] == "watch":
        _stop_scan()
    return True


def connect(addr, addr_type=None, name="", kind=None):
    """Connect to this address (bytes) -- from a pairing scan, or a UI."""
    addr = bytes(addr)
    e = _st["found"].get(addr)
    kind = kind or (e and e.get("kind")) or "keyboard"
    if kind == "hid":
        kind = "keyboard"          # settled by the Report Map once read
    p = _peer_by_addr(addr)
    if p is None:
        old = _peer_of(kind)
        if old is not None:
            _drop(old)
        p = Peer(addr, addr_type if addr_type is not None else (e["type"] if e else 1),
                 kind, name or (e["name"] if e else ""))
        _peers.append(p)
    if _st["pairing"]:
        # a fresh pairing: the device has forgotten us or never knew us,
        # so whatever keys we held for it are dead
        for k in list(p.keys):
            _secrets.pop(k, None)
        p.keys = set()
        p.fresh = True
    p.want_connect = True
    _st["pairing"] = False
    _dirty[0] = True
    return p


def _drop(p):
    if p.conn is not None and _ble:
        try:
            _ble.gap_disconnect(p.conn)
        except Exception:
            pass
    _mouse_count(p, False)
    for k in p.keys:
        _secrets.pop(k, None)
    if p in _peers:
        _peers.remove(p)
    if _st["busy"] is p:
        _st["busy"] = None


def forget(kind=None):
    """That device is a stranger again; every device with no argument."""
    for p in list(_peers):
        if kind is None or p.kind == kind:
            _drop(p)
    if kind is None:
        _secrets.clear()
    _save_bonds()


# ---- the state machine, one frame at a time --------------------------
def _now():
    return time.ticks_ms()


def _begin_scan(active):
    if active:
        _ble.gap_scan(0, 30000, 30000, True)
    else:
        _ble.gap_scan(0, RECONNECT_INTERVAL_US, RECONNECT_WINDOW_US, False)
    _st["scan"] = "active" if active else "watch"


def _stop_scan():
    try:
        _ble.gap_scan(None)
    except Exception:
        pass
    _st["scan"] = None


def _fail(p, why):
    p.why = why
    if p.conn is not None:
        try:
            _ble.gap_disconnect(p.conn)
        except Exception:
            pass
    _mouse_count(p, False)
    p.conn, p.step, p.wait = None, None, None
    p.status = "idle"
    p.fresh = False
    p.next_try = time.ticks_add(_now(), 2000)
    if _st["busy"] is p:
        _st["busy"] = None


def _wait_for(p, step, ms=STEP_MS):
    p.step, p.wait = step, step
    p.since = time.ticks_add(_now(), ms)


def _waited_out(p):
    return p.wait is not None and time.ticks_diff(_now(), p.since) > 0


def _repeat():
    kb = _peer_of("keyboard")
    if not _k["held"] or kb is None or kb.status != "ready":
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
    if _st["status"] == "stopping":
        _stop_poll()
        return
    if _dirty[0] and _st["busy"] is None:
        _save_bonds()
    if _st["status"] == "starting":
        if time.ticks_diff(_now(), _st["next_try"]) < 0:
            return
        try:
            _ble.irq(_irq)
            _ble.active(True)
            _ble.config(gap_name="Tulip 2")
            # gattc_read is ONE ATT read, so a characteristic comes back
            # cut at MTU-1: ask for room. Both devices seen so far refuse
            # and stay at 23 -- which is why the decodes go by shape.
            _ble.config(mtu=256)
            # bonding on; no MITM, since a keyboard or mouse is what we
            # pair and a host with no display pairs Just Works (both
            # devices' own choice). io=0 says we could DISPLAY one if asked.
            _ble.config(bond=True, mitm=False, le_secure=True, io=0)
        except Exception as e:
            _st["why"] = "radio not up yet (%s)" % e
            _st["next_try"] = time.ticks_add(_now(), 1000)
            return
        _st["status"], _st["why"] = "on", ""
        if _st.get("midi"):
            import btmidi
            btmidi.up(_ble)
        return

    if _st.get("midi"):
        import btmidi
        btmidi.poll()
    if not _st.get("hid", True):
        return                       # MIDI only: no keyboards, no scans

    # each peer's own work: its setup ladder, or noticing it went away
    for p in _peers:
        _peer_poll(p)
    _repeat()

    busy = _st["busy"]
    if busy is not None:
        return                       # one connect / setup at a time

    # someone to connect to?
    for p in _peers:
        if p.want_connect and p.status == "idle":
            if _st["scan"] is not None:
                _stop_scan()
            _connect_now(p)
            return

    if _st["pairing"]:
        if time.ticks_diff(_now(), _st["pair_until"]) > 0:
            _stop_scan()
            _st["pairing"] = False
            _st["why"] = "nothing seen"
            _say("Bluetooth: no keyboard or mouse seen. Put it in pairing\n"
                 "mode and try `pair...` again.")
            return
        if _st["scan"] != "active":
            if _st["scan"] is not None:
                _stop_scan()
            _st["found"] = {}
            _begin_scan(active=True)
            return
        # take the strongest device in pairing range that is not already
        # one of ours and up
        best = None
        for a, e in _st["found"].items():
            if not e.get("kind"):
                continue
            q = _peer_by_addr(a)
            if q is not None and q.status == "ready":
                continue
            if time.ticks_diff(_now(), e["seen"]) > 3000:
                continue
            if best is None or e["rssi"] > _st["found"][best]["rssi"]:
                best = a
        if best is not None:
            e = _st["found"][best]
            if e["name"] or time.ticks_diff(_now(), e["seen"]) > 800:
                _stop_scan()
                connect(best)
        return

    # a remembered device away: watch for it, quietly
    away = [p for p in _peers if p.status == "idle" and not p.want_connect
            and time.ticks_diff(_now(), p.next_try) >= 0]
    if away:
        if _st["scan"] is None:
            _st["found"] = {}
            _begin_scan(active=False)
        for p in away:
            if p.addr in _st["found"]:
                del _st["found"][p.addr]
                p.want_connect = True
    elif _st["scan"] == "watch":
        _stop_scan()


def _peer_poll(p):
    if p.status == "connecting":
        if p.conn is not None:
            p.status, p.why = "setting up", ""
            p.g = {}
            _gatt_next(p, None)
        elif _waited_out(p):
            try:
                _ble.gap_connect(None)
            except Exception:
                pass
            _fail(p, "could not connect")
    elif p.status == "setting up":
        if p.step == "lost":
            _fail(p, "went away")
        elif p.wait is None:
            _gatt_next(p, p.step)
        elif _waited_out(p):
            _fail(p, "%s timed out" % p.step)
    elif p.status == "ready":
        if p.step == "lost":
            p.status, p.why, p.step = "idle", "went away", None
            p.next_try = 0
            _mouse_count(p, False)


def _connect_now(p):
    p.want_connect = False
    p.status, p.why = "connecting", ""
    p.conn = None
    _st["busy"] = p
    try:
        _ble.gap_connect(p.addr_type, p.addr, CONNECT_MS,
                         CONN_ITVL_MIN_US, CONN_ITVL_MAX_US)
    except Exception as e:
        _fail(p, "connect: %s" % e)
        return
    _wait_for(p, "connect", CONNECT_MS + 2000)


# The GATT setup as a ladder of steps, each ONE call, each answered by
# an IRQ that clears p.wait; poll() climbs a rung a frame.
def _gatt_next(p, done):
    conn = p.conn
    g = p.g
    if done is None:
        # encryption first: the HID characteristics refuse a plain link
        if p.enc:
            return _gatt_next(p, "pair")
        try:
            _ble.gap_pair(conn)
        except OSError as e:
            if e.errno != 120:           # EALREADY: the device asked first
                return _fail(p, "pair: %s" % e)
        _wait_for(p, "pair", 15000)
    elif done == "pair":
        if not p.enc:
            return _fail(p, "pairing failed")
        _dirty[0] = True
        _ble.gattc_exchange_mtu(conn)
        _wait_for(p, "mtu")
    elif done == "mtu":
        _ble.gattc_discover_services(conn)
        _wait_for(p, "services")
    elif done == "services":
        if "svc" not in g:
            return _fail(p, "no HID service")
        _ble.gattc_discover_characteristics(conn, *g["svc"])
        _wait_for(p, "characteristics")
    elif done == "characteristics":
        _ble.gattc_discover_descriptors(conn, *g["svc"])
        _wait_for(p, "descriptors")
    elif done == "descriptors":
        # pair every descriptor with the characteristic value it follows
        chars = sorted(g.get("chars", []))
        byvh = {}
        for dh, du in sorted(g.get("dscs", [])):
            owner = None
            for vh, props, uu in chars:
                if vh < dh:
                    owner = vh
            if owner is not None:
                byvh.setdefault(owner, {})[du] = dh
        g["byvh"] = byvh
        proto = [vh for vh, pr, u in chars if u == _U_PROTO]
        bootk = [vh for vh, pr, u in chars if u == _U_BOOT_KBD_IN and (pr & 0x10)]
        bootm = [vh for vh, pr, u in chars if u == _U_BOOT_MOUSE_IN and (pr & 0x10)]
        g["reports"] = [vh for vh, pr, u in chars if u == _U_REPORT and (pr & 0x10)]
        g["inputs"] = {}
        # REPORT protocol, always. Boot protocol looked like the safe
        # choice and the 8BitDo accepted the switch, read back 0, and
        # then sent NOTHING on its boot report; in report mode it types.
        # The boot inputs are subscribed as well, decoded by their own
        # shape if a device ever uses them.
        g["mode"] = "report"
        if proto:
            _ble.gattc_write(conn, proto[0], b"\x01", 0)   # Protocol Mode = report
        boot = bootm if p.kind == "mouse" else bootk
        if boot:
            g["inputs"][boot[0]] = "boot"
        rmap = [vh for vh, pr, u in chars if u == _U_REPORT_MAP]
        if not rmap:
            if not boot:
                return _fail(p, "no report map and no boot report")
            g["mode"] = "boot"
            g["todo"] = [byvh.get(boot[0], {}).get(_U_CCCD)]
            return _gatt_next(p, "subscribe")
        g["read"] = {}
        _ble.gattc_read(conn, rmap[0])
        g["rmap_vh"] = rmap[0]
        _wait_for(p, "report map")
    elif done == "report map":
        data = g.get("read", {}).get(g["rmap_vh"], b"")
        if not data:
            return _fail(p, "empty report map")
        g["rmap"] = data
        kind = _map_kind(data)
        if kind and kind != p.kind:
            # the map outranks the advertisement: one of each kind
            old = _peer_of(kind)
            if old is not None and old is not p:
                _drop(old)
            p.kind = kind
            _dirty[0] = True
        if p.kind == "mouse":
            g["pointer"] = _map_pointer_id(data) or 1
            # the mouse's inputs: its boot input is the boot MOUSE one
            for vh in list(g["inputs"]):
                if g["inputs"][vh] == "boot":
                    del g["inputs"][vh]
            bm = [vh for vh, pr, u in g.get("chars", [])
                  if u == _U_BOOT_MOUSE_IN and (pr & 0x10)]
            if bm:
                g["inputs"][bm[0]] = "boot"
        else:
            g["map"] = _parse_report_map(data)
        # which report id each Report characteristic carries: its
        # Report Reference descriptor, read one at a time
        refs = [(vh, g["byvh"].get(vh, {}).get(_U_REPREF)) for vh in g["reports"]]
        g["refs"] = [(vh, dh) for vh, dh in refs if dh]
        return _gatt_next(p, "ref")
    elif done == "ref":
        if g.get("ref_vh") is not None:
            v = g.get("read", {}).get(g["ref_dh"], b"")
            if len(v) >= 2 and v[1] == 1:          # an INPUT report
                g["inputs"][g["ref_vh"]] = v[0]
        if g["refs"]:
            vh, dh = g["refs"].pop(0)
            g["ref_vh"], g["ref_dh"] = vh, dh
            g["read"] = {}
            _ble.gattc_read(conn, dh)
            _wait_for(p, "ref")
            return
        if not g["inputs"]:
            return _fail(p, "no input report")
        g["todo"] = [g["byvh"].get(vh, {}).get(_U_CCCD) for vh in g["inputs"]]
        return _gatt_next(p, "subscribe")
    elif done == "subscribe":
        todo = [h for h in g.get("todo", []) if h]
        if todo:
            g["todo"] = todo[1:]
            _ble.gattc_write(conn, todo[0], b"\x01\x00", 1)   # notify on
            _wait_for(p, "subscribe")
            return
        p.status, p.why, p.step = "ready", "", None
        p.fresh = False
        if _st["busy"] is p:
            _st["busy"] = None
        _dirty[0] = True
        if p.kind == "mouse":
            _mouse_count(p, True)
            _arm_c_mouse(p, True)
        print("bt: %s connected (%s, %s protocol%s)" % (
            p.label(), p.kind, g["mode"], ", decoded in C" if p.c_fed else ""))
        # a mouse says it is there by the pointer appearing
        if p.kind == "mouse":
            _unsay()
        else:
            _say("Bluetooth: %s connected - type away." % p.label())
