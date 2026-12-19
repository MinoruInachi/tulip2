"""btmidi -- Bluetooth MIDI: the Tulip as a BLE MIDI device.

Switch it on in settings (Devices, "Bluetooth MIDI") and the Tulip
advertises as "Tulip 2" with the standard MIDI-over-Bluetooth-LE service,
the one macOS, iOS and iPadOS speak. On a Mac: Audio MIDI Setup, Window,
Show MIDI Studio, the Bluetooth button, Connect. On an iPhone or iPad:
any app with a Bluetooth MIDI devices screen (GarageBand has one). After
that it is a MIDI port on that machine, both ways:

    midi.add(fn, port=midi.BLE)       # what the computer or phone sends
    midi.send(data, port=midi.BLE)    # to it alone; midi.send(data) too

What arrives plays AMY like any other MIDI in (midi.to_synth(midi.BLE,
False) stops that) and reaches every midi.add subscriber tagged midi.BLE.

The Tulip is the PERIPHERAL here and the computer connects to it, which
is the opposite role from bt.py's keyboards and mice. Both share the one
BLE host: bt.py owns it, brings it up and hands this module its three
events (a central connecting, leaving, and writing). One computer or
phone at a time.

Not carried: sysex, either way (midi.py's own line), and MIDI that AMY
itself sends (a MIDI oscillator, clock out) does not go out over
Bluetooth -- midi.send() does.

The wire format (the MIDI Association's BLE-MIDI spec): every packet
opens with a header byte, each message is preceded by a timestamp byte,
both with the top bit set and a 13-bit millisecond clock split between
them; running status is allowed and several messages may share a packet.
"""
import time

try:
    import bluetooth
except ImportError:
    bluetooth = None

_IRQ_CENTRAL_CONNECT, _IRQ_CENTRAL_DISCONNECT, _IRQ_GATTS_WRITE = 1, 2, 3
_FLAG_READ, _FLAG_WRITE_NO_RESPONSE, _FLAG_NOTIFY = 0x0002, 0x0004, 0x0010

SERVICE = "03B80E5A-EDE8-4B33-A751-6CE34EC4C700"
IO = "7772E5DB-3868-4112-A1A9-F2669D106BF3"
ADV_INTERVAL_US = 100000
NAME = "Tulip 2"

_s = {"ble": None, "handle": None, "conn": None, "adv": False,
      "status": "off", "rx": 0, "tx": 0, "dropped": 0}
_rx = []                     # packets as they arrived, for poll()
_parse_state = {"status": 0, "sysex": False}


def _need(status):
    """Data bytes a status byte takes; -1 for one this does not carry."""
    hi = status & 0xF0
    if hi in (0x80, 0x90, 0xA0, 0xB0, 0xE0):
        return 2
    if hi in (0xC0, 0xD0):
        return 1
    if status in (0xF1, 0xF3):
        return 1
    if status == 0xF2:
        return 2
    return 0


def parse(pkt, st=None):
    """A BLE-MIDI packet -> [message bytes, ...]. `st` carries running
    status and an open sysex from one packet to the next."""
    if st is None:
        st = {"status": 0, "sysex": False}
    out = []
    n = len(pkt)
    if n < 3 or not pkt[0] & 0x80:
        return out
    i = 1
    while i < n:
        b = pkt[i]
        if b & 0x80:                 # a timestamp, then maybe a status
            i += 1
            if i >= n:
                break
            b = pkt[i]
            if b & 0x80:
                i += 1
                if b == 0xF0:
                    st["sysex"] = True
                    continue
                if b == 0xF7:
                    st["sysex"] = False
                    continue
                if b >= 0xF8:        # realtime: leaves running status be
                    out.append(bytes((b,)))
                    continue
                st["sysex"] = False
                st["status"] = b
                if _need(b) == 0:
                    out.append(bytes((b,)))
                    continue
        if st["sysex"]:
            while i < n and not pkt[i] & 0x80:
                i += 1
            continue
        s = st["status"]
        k = _need(s) if s else 0
        if k and i + k <= n and not any(pkt[j] & 0x80 for j in range(i, i + k)):
            out.append(bytes((s,)) + bytes(pkt[i:i + k]))
            i += k
        elif i < n and not pkt[i] & 0x80:
            i += 1                   # a data byte nothing claims
    return out


def frame(data, ms=None):
    """One MIDI message -> one BLE-MIDI packet."""
    if ms is None:
        ms = time.ticks_ms()
    return bytes((0x80 | ((ms >> 7) & 0x3F), 0x80 | (ms & 0x7F))) + bytes(data)


def _advertise():
    ble = _s["ble"]
    if ble is None or _s["conn"] is not None or _s.get("closing"):
        return
    uuid = bytes(bluetooth.UUID(SERVICE))
    name = NAME.encode()
    adv = (b"\x02\x01\x06" + bytes((len(uuid) + 1, 0x07)) + uuid
           + bytes((len(name) + 1, 0x09)) + name)
    try:
        ble.gap_advertise(ADV_INTERVAL_US, adv_data=adv)
        _s["adv"] = True
        _s["status"] = "waiting for a computer or phone"
    except Exception as e:
        _s["adv"] = False
        _s["status"] = "could not advertise (%s)" % e


def up(ble):
    """bt.py calls this once the host is active, before anything has
    connected: registering services resets the GATT server."""
    if bluetooth is None:
        return False
    _s["ble"] = ble
    try:
        ((h,),) = ble.gatts_register_services((
            (bluetooth.UUID(SERVICE),
             ((bluetooth.UUID(IO),
               _FLAG_READ | _FLAG_WRITE_NO_RESPONSE | _FLAG_NOTIFY),)),))
        ble.gatts_set_buffer(h, 256)
        ble.gatts_write(h, b"")
    except Exception as e:
        _s["status"] = "could not start (%s)" % e
        _s["ble"] = None
        return False
    _s["handle"], _s["conn"] = h, None
    _advertise()
    return True


def hangup():
    """The first half of going down: stop advertising and ask whoever is
    connected to leave. bt.py waits for connected() to go False (the
    disconnect arrives as an event) before it takes the host down --
    powering the host off under a live connection reset the board."""
    ble = _s["ble"]
    if ble is None:
        return
    _s["closing"] = True
    _unhook()
    try:
        ble.gap_advertise(None)
    except Exception:
        pass
    _s["adv"] = False
    if _s["conn"] is not None:
        try:
            ble.gap_disconnect(_s["conn"])
        except Exception:
            _s["conn"] = None
    _s["status"] = "stopping"


def down():
    """bt.py calls this just before it takes the host down."""
    ble = _s["ble"]
    if ble is not None:
        try:
            ble.gap_advertise(None)
        except Exception:
            pass
    _unhook()
    _s["ble"], _s["handle"], _s["conn"], _s["adv"] = None, None, None, False
    _s["status"] = "off"
    _s["closing"] = False
    del _rx[:]


def _hook():
    import midi
    midi._ble_send = send


def _unhook():
    try:
        import midi
        midi._ble_send = None
    except Exception:
        pass


def irq(ev, data):
    """On NimBLE's task: note it and return."""
    if _s["ble"] is None:
        return
    if ev == _IRQ_CENTRAL_CONNECT:
        _s["conn"] = data[0]
        _s["adv"] = False
        _s["status"] = "connected"
        _parse_state["status"], _parse_state["sysex"] = 0, False
        _hook()
    elif ev == _IRQ_CENTRAL_DISCONNECT:
        if data[0] == _s["conn"]:
            _s["conn"] = None
            if not _s.get("closing"):
                _s["status"] = "waiting for a computer or phone"
            _unhook()
    elif ev == _IRQ_GATTS_WRITE:
        if data[1] == _s["handle"]:
            if len(_rx) < 64:
                _rx.append(bytes(_s["ble"].gatts_read(_s["handle"])))
            else:
                _s["dropped"] += 1


def poll():
    """On the main thread, once a frame: hand what arrived to midi.py
    and put the advertisement back after a disconnect."""
    if _s["ble"] is None:
        return
    if _rx:
        import midi
        while _rx:
            for m in parse(_rx.pop(0), _parse_state):
                _s["rx"] += 1
                midi.inject(m, port=midi.BLE)
    if _s["conn"] is None and not _s["adv"] \
            and time.ticks_diff(time.ticks_ms(), _s.get("adv_try", 0)) > 1000:
        _s["adv_try"] = time.ticks_ms()
        _advertise()


def send(data):
    """One message to the connected computer or phone. False with nobody
    there, and for sysex."""
    ble, conn = _s["ble"], _s["conn"]
    if ble is None or conn is None or not data or data[0] == 0xF0:
        return False
    try:
        ble.gatts_notify(conn, _s["handle"], frame(data))
    except Exception:
        _s["dropped"] += 1
        return False
    _s["tx"] += 1
    return True


def connected():
    return _s["conn"] is not None


def status():
    return _s["status"]


def stats():
    return {"rx": _s["rx"], "tx": _s["tx"], "dropped": _s["dropped"],
            "connected": connected(), "status": _s["status"]}
