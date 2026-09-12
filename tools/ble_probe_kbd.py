"""BENCH PROBE (needs the BT trial image on the P4X: docs/bluetooth_exploration.md).
Runs from the repo root; bails Tulip to the serial REPL, does its thing, hard-resets.
"""
import sys, time, subprocess
sys.path.insert(0, "tools")
from p4x_serial import Board, esptool_cmd
PORT = "/dev/cu.usbmodem3114101"
MODE = sys.argv[1] if len(sys.argv) > 1 else "justworks"     # or "passkey"
b = Board(PORT)
code = r'''
import bluetooth, time
MODE = "%s"
HID_SVC = bluetooth.UUID(0x1812)
U_REPORT, U_REPORT_MAP, U_PROTO, U_BOOT_KBD_IN, U_HID_INFO = (bluetooth.UUID(x) for x in (0x2A4D, 0x2A4B, 0x2A4E, 0x2A22, 0x2A4A))
U_CCCD, U_REPREF = bluetooth.UUID(0x2902), bluetooth.UUID(0x2908)
T0 = time.ticks_ms()
def ts(): return "[%%5d ms]" %% time.ticks_diff(time.ticks_ms(), T0)
secrets = {}
try:
    secrets = eval(open("/bt_secrets.py").read()); print("loaded", len(secrets), "stored keys")
except Exception as e:
    print("no stored keys:", e)
ble = bluetooth.BLE(); ble.active(True)
if MODE == "passkey":
    ble.config(bond=True, mitm=True, le_secure=True, io=0)    # DISPLAY_ONLY: we show 123456, the keyboard types it
else:
    ble.config(bond=True, mitm=False, le_secure=True, io=3)   # NO_INPUT_OUTPUT: Just Works
st = {"adv": {}, "conn": None, "svc": None, "chars": [], "dscs": {}, "enc": None,
      "wdone": [], "rd": {}, "rdone": None, "notes": [], "disc": False, "secrets": secrets, "pk": None}
def adv_fields(adv):
    out = {}; i = 0
    while i + 1 < len(adv):
        n = adv[i]
        if n == 0: break
        out.setdefault(adv[i+1], []).append(bytes(adv[i+2:i+1+n])); i += 1 + n
    return out
def adv_name(adv):
    f = adv_fields(adv)
    for t in (9, 8):
        if t in f: return f[t][0].decode("utf-8", "replace")
    return ""
def is_kbd(adv):
    f = adv_fields(adv)
    u16 = b"".join(f.get(2, []) + f.get(3, []))
    app = f.get(0x19, [b""])[0]
    return (b"\x12\x18" in u16) or (app == b"\xc1\x03")
def irq(ev, data):
    if ev == 5:
        at, addr, typ, rssi, adv = data
        e = st["adv"].setdefault(bytes(addr), [at, rssi, b""]); e[2] += bytes(adv)
    elif ev == 6: st["sdone"] = True
    elif ev == 7: st["conn"] = data[0]
    elif ev == 8: st["disc"] = True
    elif ev == 9:
        conn, start, end, uuid = data
        if uuid == HID_SVC: st["svc"] = (start, end)
        st.setdefault("svcs", []).append((start, end, bluetooth.UUID(uuid)))
    elif ev == 11:
        conn, end_handle, value_handle, props, uuid = data
        st["chars"].append((value_handle, props, bluetooth.UUID(uuid)))   # the IRQ reuses one UUID object: copy it
    elif ev == 12: st["cdone"] = True
    elif ev == 13:
        conn, dsc_handle, uuid = data
        st["dscs"].setdefault(st["_cur"], []).append((dsc_handle, bluetooth.UUID(uuid)))
    elif ev == 14: st["ddone"] = True
    elif ev == 15:
        conn, vh, nd = data; st["rd"][vh] = bytes(nd)
    elif ev == 16: st["rdone"] = data[2]
    elif ev == 17: st["wdone"].append((data[1], data[2]))
    elif ev == 18:
        conn, vh, nd = data; st["notes"].append((time.ticks_diff(time.ticks_ms(), T0), vh, bytes(nd)))
    elif ev == 28:
        st["enc"] = tuple(data[1:]); print(ts(), "encryption update", st["enc"])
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
    elif ev == 31:
        conn, action, passkey = data
        print(ts(), "PASSKEY action", action, "passkey", passkey)
        if action == 4: ble.gap_passkey(conn, action, True)
        elif action == 3:
            st["pk"] = 123456; ble.gap_passkey(conn, action, 123456); print(ts(), ">>> TYPE 123456 THEN ENTER ON THE KEYBOARD <<<")
        elif action == 2: print("peer wants us to type a passkey - cannot")
ble.irq(irq)
def wait(fn, ms):
    t0 = time.ticks_ms()
    while not fn() and time.ticks_diff(time.ticks_ms(), t0) < ms: time.sleep_ms(50)
    return fn()
st["sdone"] = False
ble.gap_scan(90000, 30000, 30000, True)
t0 = time.ticks_ms()
while time.ticks_diff(time.ticks_ms(), t0) < 90000:
    time.sleep_ms(100)
    if any(is_kbd(v[2]) for v in st["adv"].values()):
        time.sleep_ms(1500)          # let the scan response with the name land
        break
ble.gap_scan(None)
wait(lambda: st["sdone"], 3000)
print(ts(), "scan stopped")
kbds = [(k, v) for k, v in st["adv"].items() if is_kbd(v[2])]
print("advertisers:", len(st["adv"]), "HID keyboards:", len(kbds))
for k, (at, rssi, adv) in kbds:
    print("  KBD %%s type=%%d rssi=%%d name=%%r" %% (k.hex(), at, rssi, adv_name(adv)))
strong = sorted([(k, v) for k, v in st["adv"].items() if v[1] >= -68 and not is_kbd(v[2])], key=lambda kv: -kv[1][1])
print("strong advertisers (>= -68 dB), raw:")
for k, (at, rssi, adv) in strong[:12]:
    print("  %%s type=%%d rssi=%%d %%r %%s" %% (k.hex(), at, rssi, adv_name(adv), adv.hex()))
named = [(k, v) for k, v in st["adv"].items() if adv_name(v[2]) and not is_kbd(v[2]) and v[1] < -68]
for k, (at, rssi, adv) in named[:40]:
    f = adv_fields(adv)
    print("  other %%s rssi=%%d %%r app=%%s uuids=%%s" %% (k.hex(), rssi, adv_name(adv), f.get(0x19, [b""])[0].hex(), b"".join(f.get(2, []) + f.get(3, [])).hex()))
KEYS = {4+i: chr(97+i) for i in range(26)}
KEYS.update({30+i: "1234567890"[i] for i in range(10)}); KEYS.update({40: "<enter>", 41: "<esc>", 42: "<bksp>", 43: "<tab>", 44: " "})
def decode(nd):
    if len(nd) == 8:
        return "mods=%%02x keys=%%s" %% (nd[0], "".join(KEYS.get(u, "[%%d]" %% u) for u in nd[2:] if u))
    return ""
if kbds:
    k, (at, rssi, adv) = max(kbds, key=lambda kv: kv[1][1])
    for attempt in range(3):
        print(ts(), "connecting to", adv_name(adv) or k.hex(), "attempt", attempt + 1)
        try: ble.gap_connect(at, k, 10000)
        except Exception as e: print("gap_connect raised", e)
        if wait(lambda: st["conn"] is not None, 11000): break
        try: ble.gap_connect(None)
        except Exception: pass
        time.sleep_ms(500)
    if st["conn"] is None: print(ts(), "connect: timeout after 3 attempts")
    else:
        conn = st["conn"]; print(ts(), "connected, handle", conn)
        ble.gattc_discover_services(conn); wait(lambda: st["svc"] is not None, 5000); print("hid service:", st["svc"])
        if st["svc"]:
            ble.gattc_discover_characteristics(conn, *st["svc"]); wait(lambda: st.get("cdone"), 5000)
            for vh, props, uuid in st["chars"]: print("  char", uuid, "vh", vh, "props", hex(props))
        print(ts(), "pairing (%%s)..." %% MODE)
        try: ble.gap_pair(conn)
        except Exception as e: print("gap_pair raised", e)
        wait(lambda: st["enc"] is not None, 90000); print(ts(), "encryption:", st["enc"])
        if st["enc"] and st["enc"][0]:
            reps = [(vh, props) for vh, props, uuid in st["chars"] if uuid == U_REPORT or uuid == U_BOOT_KBD_IN]
            for vh, props in reps:
                st["_cur"] = vh; st["ddone"] = False
                ble.gattc_discover_descriptors(conn, vh, vh + 3); wait(lambda: st["ddone"], 3000)
                cccd = [h for h, u in st["dscs"].get(vh, []) if u == U_CCCD]
                ref = [h for h, u in st["dscs"].get(vh, []) if u == U_REPREF]
                refv = b""
                if ref:
                    st["rdone"] = None; ble.gattc_read(conn, ref[0]); wait(lambda: st["rdone"] is not None, 3000); refv = st["rd"].get(ref[0], b"")
                if cccd and (props & 0x10):
                    n0 = len(st["wdone"]); ble.gattc_write(conn, cccd[0], b"\x01\x00", 1); wait(lambda: len(st["wdone"]) > n0, 3000)
                    print("  report vh", vh, "ref", refv.hex(), "subscribe ->", st["wdone"][-1] if st["wdone"] else None)
            print(ts(), "listening 40 s: type on the keyboard")
            t0 = time.ticks_ms(); seen = 0
            while time.ticks_diff(time.ticks_ms(), t0) < 40000:
                time.sleep_ms(50)
                while seen < len(st["notes"]):
                    t, vh, nd = st["notes"][seen]; seen += 1
                    print("  [%%5d ms] vh %%d %%s %%s" %% (t, vh, nd.hex(), decode(nd)))
            print("notifications:", len(st["notes"]))
        ble.gap_disconnect(conn); wait(lambda: st["disc"], 3000)
print("secrets stored:", len(st["secrets"]))
if st["secrets"]:
    try: open("/bt_secrets.py", "w").write(repr(st["secrets"])); print("keys saved")
    except Exception as e: print("could not save keys:", e)
ble.active(False)
''' % MODE
out, err, wedged = b.raw(code, timeout=200)
print("=== OUT ===\n" + out); print("=== ERR ===\n" + err); print("wedged:", wedged)
try: b.s.close()
except Exception: pass
time.sleep(2)
r = subprocess.run(esptool_cmd() + ["--port", PORT, "--after", "hard_reset", "read_mac"], capture_output=True, timeout=90)
print("hard reset rc", r.returncode)
