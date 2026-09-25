#!/usr/bin/env python3
"""Both directions of a device's MIDI, checked from the host.

    tulip OUT --DIN--> interface in  --> CoreMIDI --> here
    here --> CoreMIDI --> interface out --DIN--> tulip IN

    python3 tools/midi_bench.py --list          # what ports exist
    python3 tools/midi_bench.py                 # wire test + app test
    python3 tools/midi_bench.py --wire          # ...just the wire

WHY THIS EXISTS. Reading MIDI off a monitor app and reporting what you
saw is a slow loop with a human in it, and on 2026-07-30 it was a WRONG
loop: a monitor window showed every channel-voice status byte arriving as
00 while data and system bytes came through clean, which sent me chasing
drive current and optocoupler timing through two confident, wrong
theories. Re-seating the cables and reading the port directly showed
every message perfect in both directions. So: read the wire from code,
and get the human out of the reporting path.

The order to work in, cheapest first, is DEVICE LOOPBACK (a DIN cable
from the board's OUT into its own IN — see CLAUDE.md) to prove the board,
then this to prove the path to the host. Both together localise a fault
in two runs with no guessing.

Needs python-rtmidi and pyserial, which the repo does not otherwise
depend on -- this is a bench tool, not part of a build:

    python3 -m venv /tmp/midienv && /tmp/midienv/bin/pip install python-rtmidi pyserial
    /tmp/midienv/bin/python tools/midi_bench.py
"""
import argparse
import glob
import sys
import time

try:
    import rtmidi
    import serial
except ImportError as e:
    sys.exit("%s\n\nThis is a bench tool with its own dependencies:\n"
             "  python3 -m venv /tmp/midienv && "
             "/tmp/midienv/bin/pip install python-rtmidi pyserial\n"
             "  /tmp/midienv/bin/python %s" % (e, sys.argv[0]))

# Messages worth covering, and the reason it is all of them: the failure
# this tool was written for split exactly along the spec's channel-voice
# (80-EF) / system (F0-FF) line, which no single message type would have
# shown. Keep one of each.
CASES = [("CC ch1", (0xB0, 0x01, 0x4C)),
         ("CC ch16", (0xBF, 0x01, 0x4C)),
         ("note on", (0x90, 0x40, 0x40)),
         ("prog chg", (0xC0, 0x05)),
         ("clock F8", (0xF8,)),
         ("sensing FE", (0xFE,)),
         ("sysex", (0xF0, 0x7D, 0x11, 0x22, 0x33, 0xF7))]

# ...and back the other way. Only channel messages: realtime and sysex
# never reach a midi.add subscriber, because amy routes them away from
# amy_event_midi_message_received. Their absence here is not a failure,
# and putting them in the table would say it was.
RETURN = [("CC ch1", (0xB0, 0x07, 0x55)),
          ("note on", (0x90, 0x3C, 0x64)),
          ("CC ch16", (0xBF, 0x07, 0x11))]


def find_port():
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    if not ports:
        sys.exit("no /dev/cu.usbmodem* — is the board plugged in?")
    return ports[0]


class Board:
    """The board's serial REPL. Opening the port resets it (DTR/RTS is
    the reset request on USB-Serial/JTAG), so wait for the banner before
    typing — and then send ^C until the prompt actually answers, because
    while tulip's frame loop is running one is not always enough."""

    def __init__(self, port):
        self.s = serial.Serial(port, 115200, timeout=0.2)
        self.s.dtr = False
        self.s.rts = True
        time.sleep(0.1)
        self.s.rts = False
        t, end = "", time.time() + 25
        while time.time() < end and "Welcome to Tulip 2" not in t:
            t += self.s.read(4096).decode("utf-8", "replace")
        if "Welcome to Tulip 2" not in t:
            sys.exit("the board never booted:\n" + t[-400:])
        time.sleep(3)
        got = ""
        for _ in range(8):
            self.s.write(b"\x03")
            self.s.flush()
            time.sleep(1.0)
            got += self.s.read(65536).decode("utf-8", "replace")
            if ">>>" in got:
                break
        else:
            sys.exit("never reached the repl — tulip did not yield to ^C")

    def repl(self, line, wait=1.2):
        self.s.write(line.encode() + b"\r\n")
        self.s.flush()
        time.sleep(wait)
        out = self.s.read(65536).decode("utf-8", "replace")
        return "\n".join(l for l in out.splitlines()
                         if l.strip() and l.strip() not in (line.strip(), ">>>"))

    def touch(self, x, y, phase, wait=0.9):
        self.repl("surfer._touch(%d,%d,%d); surfer.tick()" % (x, y, phase), wait)

    def close(self, reset=True):
        if reset:
            self.s.write(b"import machine; machine.reset()\r\n")
            self.s.flush()
            time.sleep(4)
        self.s.close()


def open_midi(iface):
    mi, mo = rtmidi.MidiIn(), rtmidi.MidiOut()
    ins = [n for n, p in enumerate(mi.get_ports()) if iface in p]
    outs = [n for n, p in enumerate(mo.get_ports()) if iface in p]
    if not ins or not outs:
        sys.exit("no MIDI port matching %r.\nin:  %s\nout: %s"
                 % (iface, mi.get_ports(), mo.get_ports()))
    heard = []
    mi.open_port(ins[0])
    # sysex/timing/sensing are IGNORED by default, and two of the three
    # are exactly what a channel-vs-system fault turns on
    mi.ignore_types(sysex=False, timing=False, active_sense=False)
    mi.set_callback(lambda ev, d=None: heard.append(bytes(ev[0])))
    mo.open_port(outs[0])
    return mi, mo, heard


def wire_test(b, mo, heard, fails):
    print("=== tulip  -->  host " + "=" * 40)
    b.repl("import midi, time")
    b.repl("seen = []")
    b.repl("midi.add(lambda m: seen.append(bytes(m.data)))")
    for name, msg in CASES:
        heard.clear()
        b.repl("midi.send(bytes(%r))" % (msg,), 1.5)
        want, got = bytes(msg), list(heard)
        ok = any(g == want for g in got)
        fails.append(name) if not ok else None
        print("  %-11s sent %-22s heard %-24s %s"
              % (name, want.hex(" "),
                 " | ".join(g.hex(" ") for g in got) or "-",
                 "ok" if ok else "MISMATCH"))

    print("\n=== host  -->  tulip " + "=" * 40)
    for name, msg in RETURN:
        b.repl("seen.clear()", 0.5)
        mo.send_message(list(msg))
        time.sleep(0.4)
        out = b.repl("time.sleep(0.2); midi.poll(); print('BACK', seen)", 1.5)
        line = [l for l in out.splitlines() if "BACK" in l]
        saw = line[0].replace("BACK", "").strip() if line else "-"
        ok = ("\\x%02x" % msg[0]) in saw.replace("\\x0", "\\x0")
        fails.append(name + " (return)") if not ok else None
        print("  %-11s sent %-22s tulip saw %-24s %s"
              % (name, bytes(msg).hex(" "), saw, "ok" if ok else "MISMATCH"))


def app_test(b, heard, fails):
    """midicontrol, driven by injected touches on the real panel: the
    whole chain from a finger to the wire."""
    print("\n=== midicontrol, end to end " + "=" * 33)
    b.repl("import surfer, ui, midicontrol", 4.0)
    who = b.repl("print('APP', ui.current().name, "
                 "len(ui.current().view['controls']))", 1.5)
    print("  %s" % (who or "(no answer)"))

    fx, top, bot = 47, 112, 380          # fader 1: x centre, top, bottom
    for label, y, want in (("fader 1 top", top, 127),
                           ("fader 1 bottom", bot, 0),
                           ("fader 1 middle", (top + bot) // 2, None)):
        heard.clear()
        b.touch(fx, y, 0)
        b.touch(fx, y, 2)
        got = list(heard)
        ok = bool(got) and got[-1][0] == 0xB0 and got[-1][1] == 1 \
            and (want is None or got[-1][2] == want)
        fails.append(label) if not ok else None
        print("  %-16s heard %-24s %s"
              % (label, " | ".join(g.hex(" ") for g in got) or "-",
                 "ok" if ok else "MISMATCH"))

    heard.clear()                        # knob 1 is CC 17 by default
    b.touch(47, 412, 0)
    b.touch(47, 396, 1)
    b.touch(47, 396, 2)
    got = list(heard)
    ok = bool(got) and got[-1][0] == 0xB0 and got[-1][1] == 17
    fails.append("knob 1") if not ok else None
    print("  %-16s heard %-24s %s"
          % ("knob 1 drag", " | ".join(g.hex(" ") for g in got) or "-",
             "ok" if ok else "MISMATCH"))

    # ...and the reassignment the little readouts do, without the window
    b.repl("_c = ui.current().view['controls'][0]", 0.8)
    b.repl("_c['cfg']['cc'] = 64; _c['last'] = -1", 0.8)
    heard.clear()
    b.touch(fx, top + 40, 0)
    b.touch(fx, top + 40, 2)
    got = list(heard)
    ok = bool(got) and got[-1][1] == 64
    fails.append("reassigned cc") if not ok else None
    print("  %-16s heard %-24s %s"
          % ("fader 1 as CC 64", " | ".join(g.hex(" ") for g in got) or "-",
             "ok" if ok else "MISMATCH"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=None, help="the board's serial port")
    ap.add_argument("--iface", default="USB Midi", help="MIDI port substring")
    ap.add_argument("--list", action="store_true", help="show MIDI ports")
    ap.add_argument("--wire", action="store_true", help="skip the app test")
    a = ap.parse_args()

    if a.list:
        mi, mo = rtmidi.MidiIn(), rtmidi.MidiOut()
        print("inputs: ", mi.get_ports())
        print("outputs:", mo.get_ports())
        return 0

    mi, mo, heard = open_midi(a.iface)
    print("listening on %r\n" % mi.get_port_name(
        [n for n, p in enumerate(mi.get_ports()) if a.iface in p][0]))
    b = Board(a.port or find_port())
    fails = []
    try:
        wire_test(b, mo, heard, fails)
        if not a.wire:
            app_test(b, heard, fails)
    finally:
        b.close()
        mi.close_port()
        mo.close_port()
    print()
    if fails:
        print("FAIL: %s" % ", ".join(fails))
        return 1
    print("MIDI BENCH OK — both directions, and the app on the glass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
