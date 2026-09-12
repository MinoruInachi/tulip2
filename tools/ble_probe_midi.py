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
MIDI_SVC = bluetooth.UUID("03B80E5A-EDE8-4B33-A751-6CE34EC4C700")
MIDI_CHR = bluetooth.UUID("7772E5DB-3868-4112-A1A9-F2669D106BF3")
SVC_LE = bytes(reversed(bytes.fromhex("03B80E5AEDE84B33A7516CE34EC4C700")))
ble = bluetooth.BLE()
ble.active(True)
ble.config(bond=True, mitm=True, le_secure=True, io=4)   # KEYBOARD_DISPLAY -> numeric comparison with a mac
T0 = time.ticks_ms()
def ts(): return "[%5d ms]" % time.ticks_diff(time.ticks_ms(), T0)
secrets = {}
try:
    secrets = eval(open("/bt_secrets.py").read())
    print("loaded", len(secrets), "stored keys")
except Exception as e:
    print("no stored keys:", e)
st = {"adv": {}, "conn": None, "svc": None, "chr": None, "cccd": None,
      "enc": None, "wdone": [], "notes": [], "disc": False, "secrets": secrets}
def adv_name(adv):
    i = 0
    while i + 1 < len(adv):
        n = adv[i]
        if n == 0: break
        if adv[i+1] in (8, 9):
            return adv[i+2:i+1+n].decode("utf-8", "replace")
        i += 1 + n
    return ""
def irq(ev, data):
    if ev == 5:
        at, addr, typ, rssi, adv = data
        k = bytes(addr)
        e = st["adv"].setdefault(k, [at, rssi, b""])
        e[2] += bytes(adv)
    elif ev == 7:
        st["conn"] = data[0]
    elif ev == 8:
        st["disc"] = True
    elif ev == 9:
        conn, start, end, uuid = data
        if uuid == MIDI_SVC: st["svc"] = (start, end)
    elif ev == 11:
        conn, end_handle, value_handle, props, uuid = data
        if uuid == MIDI_CHR: st["chr"] = (value_handle, props)
    elif ev == 13:
        conn, dsc_handle, uuid = data
        if uuid == bluetooth.UUID(0x2902): st["cccd"] = dsc_handle
    elif ev == 17:
        st["wdone"].append((data[1], data[2]))
    elif ev == 18:
        conn, vh, nd = data
        st["notes"].append(bytes(nd))
    elif ev == 31:
        conn, action, passkey = data
        print(ts(), "PASSKEY action", action, "passkey", passkey)
        if action == 4:
            ble.gap_passkey(conn, action, True)      # numeric comparison: accept
        elif action == 3:
            ble.gap_passkey(conn, action, 123456)    # we display: 123456
        elif action == 2:
            print("mac wants us to TYPE a passkey; cannot from here")
    elif ev == 15:
        st["rd"] = (data[1], bytes(data[2]))
    elif ev == 16:
        st["rdone"] = data[2]
    elif ev == 28:
        conn, encrypted, authenticated, bonded, key_size = data
        st["enc"] = (encrypted, authenticated, bonded, key_size)
        print(ts(), "encryption update", st["enc"])
    elif ev == 29:
        sec_type, index, key = data
        if key is None:
            ks = [v for (t, k), v in st["secrets"].items() if t == sec_type]
            return ks[index] if index < len(ks) else None
        return st["secrets"].get((sec_type, bytes(key)))
    elif ev == 30:
        sec_type, key, value = data
        if value is None: st["secrets"].pop((sec_type, bytes(key)), None)
        else: st["secrets"][(sec_type, bytes(key))] = bytes(value)
        return True
ble.irq(irq)
def wait(fn, ms):
    t0 = time.ticks_ms()
    while not fn() and time.ticks_diff(time.ticks_ms(), t0) < ms:
        time.sleep_ms(50)
    return fn()
ble.gap_scan(4000, 30000, 30000, True)
time.sleep_ms(4600)
midi = [(k, v) for k, v in st["adv"].items() if SVC_LE in v[2]]
print("advertisers:", len(st["adv"]), "with MIDI service:", len(midi))
for k, (at, rssi, adv) in midi:
    print("  MIDI %s type=%d rssi=%d name=%r" % (k.hex(), at, rssi, adv_name(adv)))
if not midi:
    named = [(k, v) for k, v in st["adv"].items() if adv_name(v[2])]
    for k, (at, rssi, adv) in named[:10]:
        print("  named %s rssi=%d %r" % (k.hex(), rssi, adv_name(adv)))
else:
    k, (at, rssi, adv) = max(midi, key=lambda kv: kv[1][1])
    print("connecting to", adv_name(adv) or k.hex())
    ble.gap_connect(at, k, 8000)
    if not wait(lambda: st["conn"] is not None, 9000):
        print("connect: timeout")
    else:
        conn = st["conn"]; print("connected, handle", conn)
        ble.gattc_discover_services(conn)
        wait(lambda: st["svc"] is not None, 5000); print("midi service:", st["svc"])
        if st["svc"]:
            ble.gattc_discover_characteristics(conn, st["svc"][0], st["svc"][1])
            wait(lambda: st["chr"] is not None, 5000); print("midi char:", st["chr"])
        if st["chr"]:
            vh = st["chr"][0]
            ble.gattc_discover_descriptors(conn, vh, vh + 2)
            wait(lambda: st["cccd"] is not None, 3000); print("cccd:", st["cccd"])
            print("pairing... (a dialog with a 6-digit code should appear on the mac: click Connect)")
            try:
                ble.gap_pair(conn)
            except Exception as e:
                print("gap_pair raised", e)
            wait(lambda: st["enc"] is not None, 240000); print(ts(), "encryption:", st["enc"])
            if st["enc"] and not st["enc"][0]:
                print(ts(), "pairing failed; retrying once in 3 s")
                time.sleep(3); st["enc"] = None
                try: ble.gap_pair(conn)
                except Exception as e: print("gap_pair raised", e)
                wait(lambda: st["enc"] is not None, 120000); print(ts(), "encryption:", st["enc"])
            ble.gattc_read(conn, vh)
            wait(lambda: "rdone" in st, 5000); print("read midi char status:", st.get("rdone"), st.get("rd"))
            if st["cccd"]:
                ble.gattc_write(conn, st["cccd"], b"\x01\x00", 1)
                wait(lambda: len(st["wdone"]) > 0, 5000); print("subscribe write:", st["wdone"])
            # a BLE-MIDI packet: header, timestamp, note on C4; then note off
            ble.gattc_write(conn, vh, b"\x80\x80\x90\x3c\x7f", 0)
            time.sleep_ms(400)
            ble.gattc_write(conn, vh, b"\x80\x80\x80\x3c\x00", 0)
            print("sent note on/off to the mac; listening 20 s for anything it sends")
            wait(lambda: len(st["notes"]) > 0, 20000)
            print("notifications:", len(st["notes"]), [n.hex() for n in st["notes"][:6]])
        ble.gap_disconnect(conn)
        wait(lambda: st["disc"], 3000); print("disconnected:", st["disc"])
print("secrets stored:", len(st["secrets"]))
try:
    open("/bt_secrets.py", "w").write(repr(st["secrets"]))
    print("keys saved to /bt_secrets.py")
except Exception as e:
    print("could not save keys:", e)
ble.active(False)
'''
out, err, wedged = b.raw(code, timeout=330)
print("=== OUT ===\n" + out); print("=== ERR ===\n" + err); print("wedged:", wedged)
try: b.s.close()
except Exception: pass
time.sleep(2)
r = subprocess.run(esptool_cmd() + ["--port", PORT, "--after", "hard_reset", "read_mac"], capture_output=True, timeout=90)
print("hard reset rc", r.returncode)
