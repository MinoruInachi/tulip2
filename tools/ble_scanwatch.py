"""BENCH PROBE (needs the BT trial image on the P4X: docs/bluetooth_exploration.md).
Runs from the repo root; bails Tulip to the serial REPL, does its thing, hard-resets.
"""
import sys, time, subprocess
sys.path.insert(0, "tools")
from p4x_serial import Board, esptool_cmd
PORT = "/dev/cu.usbmodem3114101"
b = Board(PORT)
code = r'''
import bluetooth, time
ble = bluetooth.BLE(); ble.active(True)
T0 = time.ticks_ms()
seen = {}
def fields(adv):
    out = {}; i = 0
    while i + 1 < len(adv):
        n = adv[i]
        if n == 0: break
        out.setdefault(adv[i+1], []).append(bytes(adv[i+2:i+1+n])); i += 1 + n
    return out
def irq(ev, data):
    if ev == 5:
        at, addr, typ, rssi, adv = data
        k = bytes(addr); adv = bytes(adv); f = fields(adv)
        mfr = b"".join(f.get(0xff, []))
        if mfr[:2] == b"\x4c\x00": return          # apple beacons
        e = seen.get(k)
        name = ""
        for t in (9, 8):
            if t in f: name = f[t][0].decode("utf-8", "replace")
        u16 = b"".join(f.get(2, []) + f.get(3, [])); app = f.get(0x19, [b""])[0]
        if e is None:
            seen[k] = [rssi, name, u16, app, adv]
            print("[%5d ms] NEW %s type=%d rssi=%d name=%r uuids=%s app=%s%s" % (time.ticks_diff(time.ticks_ms(), T0), k.hex(), at, rssi, name, u16.hex(), app.hex(), "  <-- HID" if (b"\x12\x18" in u16 or app == b"\xc1\x03") else ""))
        elif name and not e[1]:
            e[1] = name; print("[%5d ms]  name for %s: %r uuids=%s app=%s" % (time.ticks_diff(time.ticks_ms(), T0), k.hex(), name, (e[2] + u16).hex(), (e[3] or app).hex()))
ble.irq(irq)
ble.gap_scan(90000, 30000, 30000, True)
time.sleep_ms(91000)
print("scan over:", len(seen), "non-apple advertisers")
ble.active(False)
'''
out, err, wedged = b.raw(code, timeout=130)
print("=== OUT ===\n" + out); print("=== ERR ===\n" + err); print("wedged:", wedged)
try: b.s.close()
except Exception: pass
time.sleep(2)
r = subprocess.run(esptool_cmd() + ["--port", PORT, "--after", "hard_reset", "read_mac"], capture_output=True, timeout=90)
print("hard reset rc", r.returncode)
