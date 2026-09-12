# Bluetooth on the P4X — an exploration

*2026-09-12. Keyboards, mice and MIDI over Bluetooth; off by default,
switched on from settings' Devices tab, with a small pairing UI. Written
as an exploration in the morning; by the afternoon the KEYBOARD half
shipped, in Python (`python/bt.py`, CLAUDE.md's "A Bluetooth keyboard"),
after the design below. The C driver it recommends is still the road
for mice and MIDI.*

## Where the radio is, and what kind

The ESP32-P4 has no radio. Both EV boards carry an **ESP32-C6** over
SDIO running Espressif's ESP-Hosted slave firmware, and that is how wifi
already works here (`boards/TULIP_P4/sdkconfig.wifi`). Bluetooth goes
through exactly the same link: the C6 runs the **controller**, the P4
runs the **host stack**, and HCI packets ride the SDIO transport
multiplexed with the wifi traffic ("Hosted HCI", esp_hosted's
`host/drivers/bt/vhci_drv.c`, which plugs into NimBLE's
`ble_transport_*` seam). Nothing new has to be wired; the host side is
already COMPILED into every P4 image — `sdkconfig.p4_wifi_common`
enables it — and `sdkconfig.wifi` switches it off in five lines, for
flash. That file's own comment says "turn it back on the day something
wants it, and check the partition table in the same breath".

**The C6 is BLE only.** No Classic Bluetooth (BR/EDR) on any ESP chip
but the original ESP32, and the slave firmware's own defaults confirm it
(`CONFIG_BT_CONTROLLER_ONLY=y`, BLE controller). That decides which
peripherals can ever work:

| works (BLE / "Bluetooth 4+" HID) | never works (Classic) |
|---|---|
| Logitech K380/K780/MX Keys/Pebble, MX Master 2S+, MX Anywhere 2S+ | Apple Magic Keyboard, Magic Mouse 2, Magic Trackpad 2 |
| boards built on Nordic nRF52 (ZMK, most small-brand wireless boards), Microsoft Designer/Surface | **Keychron K7 — measured, see below**; assume the whole K series and the QMK Pro/Q/V wireless boards are Classic until one is seen in a BLE scan | older Logitech (MX Master 1, K800), PS4/PS3 controllers |
| Microsoft Designer/Surface/Bluetooth Mouse & Keyboard | Wii remotes, most classic game pads |
| BLE MIDI: Yamaha MD-BT01, KORG microKEY Air/nanoKEY Studio, CME WIDI, Roland A-49 BT, Akai LPK25 Wireless, Xkey Air | anything "Bluetooth MIDI" that is really an SPP serial bridge |

Apple's own peripherals being out is the one that will be asked about;
it is a fact about the radio, not about this design.

**A "Bluetooth 5.1" label does not mean BLE, and the Keychron K7 on
the bench proved it (2026-09-12).** Classic Bluetooth has a 5.1 too.
Over four scans totalling about two and a half minutes — including a
90 s watch that reported every non-Apple advertiser as it appeared,
49 of them, with the Mac's own MIDI advert at -47 dB as the control —
the K7 never advertised over BLE in any state: slot switch, the
slot-key blinking after a long hold, or idle. It pairs over Classic
HID, which no ESP chip but the original ESP32 can do. The way to know
before buying or asking: put the keyboard in pairing mode and look for
it in a BLE scanner app (nRF Connect on a phone); if it is not there,
the C6 will never see it. The safe bets are the nRF52-based boards
(anything running ZMK) and the Logitech and Microsoft BLE lines.

**The slave must have a BT controller in it.** The pre-flashed
esp_hosted slave firmware does (the P4 boot log prints `transport: -
BLE only` and `hci_stub_drv: Host BT Support: Disabled` — the second
half is us). The first bench step is reading those two lines off the
bench board; if the slave says wifi-only, esp_hosted's host-driven
slave OTA over SDIO is the fix, no cable.

## What is already on the shelf

- **NimBLE host** in IDF 5.5.3, central role, pairing, bonding, NVS
  bond store (`CONFIG_BT_NIMBLE_NVS_PERSIST`), PSRAM pools
  (`CONFIG_BT_NIMBLE_MEM_ALLOC_MODE_EXTERNAL`).
- **A BLE HID host profile, in IDF**: `components/esp_hid` has
  `nimble_hidh.c` (967 lines) — connect, discover the HID service, read
  the report map, subscribe to every input report, hand each one over
  as `ESP_HIDH_INPUT_EVENT` with `usage` (KEYBOARD/MOUSE/GAMEPAD...),
  `report_id`, `data`, `length`. It also writes Protocol Mode, so a
  device can be asked for BOOT reports — the 8-byte keyboard and
  3-byte mouse layouts `drivers/usb_input.c` already decodes. 9 KB of
  text, measured.
- **The GAP glue** for scanning and pairing over NimBLE:
  `examples/bluetooth/esp_hid_host/main/esp_hid_gap.c`, ~400 lines of
  which is the NimBLE half (scan with HID-service/appearance filter,
  the `BLE_GAP_EVENT_PASSKEY_ACTION` handler, repeat-pairing). Its
  `init_low_level` calls the local controller and must be replaced by
  `nimble_port_init()` alone on a hosted P4 — the controller is on the
  C6.
- **Our own HID decoders**: `usage_to_key`, `emit_usage`,
  `keyboard_report`, `mouse_report`, the key-repeat pump and the
  pointer position in `drivers/usb_input.c`. They are static and
  entangled with `hid_dev_t`; the refactor is to lift them into a
  `drivers/hid_decode.c` with a per-device state struct that both the
  USB host and the BLE host feed. That is the one piece of shared
  code and the one place a chord can be made to work over USB and not
  over BLE, so it should be one function.
- **MIDI in to AMY**: `amy_event_midi_message_received(msg, len, 0)`
  with whole messages, the rule usb_input.c and the gadget both keep.
  BLE MIDI needs a small framer in front of it (below).
- **The Devices tab and prefs** already have the exact shape for a
  switchable radio: `usb_*` switches in `prefs.DEFAULTS`, applied
  through `c_usb.start(**switches)` on save, and a read-only host
  list refreshed on a slow cadence.
- **`network.WLAN`'s pattern** for a thing that only exists on one
  target: `wifi.supported()` false on desktop and web, the settings row
  says so and draws nothing. On a laptop the OS pairs and CoreMIDI/SDL
  already deliver BT MIDI and BT keyboards, so the desktop needs
  nothing.

## What it costs

### Flash — measured

A trial P4X build in a scratch board dir with the five `sdkconfig.wifi`
lines flipped and `MICROPY_PY_BLUETOOTH (1)` (i.e. NimBLE host + the
hosted HCI driver + MicroPython's own `bluetooth` module — the upper
bound; the C-only design below is that minus modbluetooth plus 9 KB of
esp_hid):

| | bytes |
|---|---|
| shipping P4X image (2026-09-11) | 7,176,288 |
| app partition (`factory`) | 7,340,032 |
| headroom today | **163,744** |
| trial image with NimBLE + modbluetooth | 7,298,720 |
| **growth** | **122,432 (120 KB) — 41,312 left** |
| `libbt.a` text alone (NimBLE host, central+peripheral roles) | 197,780 |

**It fits today, by 41 KB.** That is not a comfortable number: the
emoji24 note records what one font away from not linking felt like,
and every generator in this repo grows the image a little. So the
partition question is not forced by this feature, but this feature
spends the last of the slack, and the next thing — whatever it is —
pays for both. Design B below is roughly a wash against this
measurement (about 35 KB less for no modbluetooth, about 25 KB more
for esp_hid plus our driver).

Two ways to pay for it, neither free:

1. **Grow `factory` at `vfs`'s expense.** The 16 MiB is fully
   allocated; the next 0.5 MiB has to come out of the user drawer (5
   MiB → 4.5), and CHANGING THE PARTITION TABLE REFORMATS THE BOARD
   (partitions csv comment). Two boards exist and both are on the
   bench, so this is affordable today and gets less so with every
   board shipped. If it is going to happen, do it once and generously.
2. **Trim elsewhere.** The image's big items are surfer's widget
   filmstrips (2.25 MiB, the knob's 64 frames alone 1 MiB), the fonts
   (~1.25 MiB text faces + 758 KB emoji), and amy PCM. Dropping the
   NimBLE PERIPHERAL/BROADCASTER roles (`CONFIG_BT_NIMBLE_ROLE_*`) is
   the in-family saving — a central that only ever connects out does
   not advertise — worth measuring before anything is cut.

A compile-time knob (`BT=on|off`, `tools/gen_usb.py`'s shape) keeps a
BT-less image buildable for a board that cannot afford it; the pref
below is the RUNTIME switch and stays regardless.

### RAM

NimBLE's pools are small by design (it is the stack chosen for
memory) and can be pushed to PSRAM with
`CONFIG_BT_NIMBLE_MEM_ALLOC_MODE_EXTERNAL=y`, which the P4's
`SPIRAM_USE_MALLOC` allows. Internal RAM is the tight pool on this
board (~49 KB DMA-capable free, per the NES notes), so that switch is
not optional. The host task stack is 6 KB (`sdkconfig.p4_wifi_common`
already raised it for Python IRQ handlers; C-only can take it back to
4). The trial's elf: bss grew by 136,952 bytes with
`STATIC_TO_DYNAMIC=n` — that is the host's tables as static globals in
internal RAM, which is why the shipping config wants the dynamic mode
plus external allocation instead, and why the 3-line MicroPython fix
is the better way past the mismatch if modbluetooth is ever built.

### The SDIO link

BT HCI shares the transport with wifi, and the same RX path:
`sdio_data_to_rx_buf_task` dispatches by interface type. That is the
path with the known esp_hosted 2.7.0 race on flash-boot #1 under load
(memory: `p4x-flash-boot-mesh-crash`). BLE input is a trickle — a mouse
is ~125 reports a second of a few bytes — but it is a trickle on the
frame that wifi is also using, and the one real risk is that
race widening. Watch for it; the fix is the esp_hosted bump either way.

### A version mismatch, found by the trial build

MicroPython 1.28's `extmod/nimble/modbluetooth_nimble.c` declares
`extern uint16_t ble_hs_max_attrs` (and two siblings) that IDF 5.5.3's
NimBLE turned into macros over a context struct
(`CONFIG_BT_NIMBLE_STATIC_TO_DYNAMIC`, default y). The compile fails
inside `ble_hs_priv.h`. Upstream fixed it in April 2026
(`e0bac71be`, "Remove unneeded variable decls", three deletions) —
after the 1.28 pin. Either that commit rides the next MicroPython
bump, or `CONFIG_BT_NIMBLE_STATIC_TO_DYNAMIC=n` sidesteps it (what the
trial did). **Only matters if MicroPython's `bluetooth` module is
built at all**, which the recommended design does not do.

## Two designs

### A. Python owns the stack (`bluetooth` module + a C feed shim)

`MICROPY_PY_BLUETOOTH (1)`; scan, connect, pair and the GATT client
written in Python against `ubluetooth` (aioble's shape), HID in BOOT
protocol (write Protocol Mode 0, subscribe Boot Keyboard Input 0x2A22 /
Boot Mouse Input 0x2A33), BLE MIDI as a notify subscription; a tiny
`c_hidfeed` module hands report bytes to the shared decoders.

For: the least C, and apps get a `bluetooth` module for free. Against,
and decisive: every report is a Python IRQ handler on the NimBLE task
under the GIL interlock — a mouse at 125 Hz contending with the frame
loop for the interpreter; bonds have to be stored BY PYTHON
(`_IRQ_GET/SET_SECRET` — modbluetooth on esp32 does not use NVS), so
a pairing that lands mid-frame has to be flushed to a file before the
tab or the power goes; boot protocol is optional in the HOGP spec and
a keyboard that only speaks report protocol needs a report-map parser
in Python; and the version mismatch above is on this path.

### B. C owns the stack: NimBLE + esp_hid + a BLE-MIDI client (recommended)

`MICROPY_PY_BLUETOOTH` stays 0. A new `drivers/bt_input.c` (the
sibling of `usb_input.c`, same task-and-feed shape) starts the NimBLE
host on demand, uses IDF's `esp_hidh` for HID, and carries a ~150-line
GATT client for the BLE-MIDI service. It publishes `c_bt`, and
`python/bt.py` wraps it the way `wifi.py` wraps `network`.

For: input stays in C from the radio to `surf_key_event` (the rule
usb_input.c already keeps — no VM on the input path, no GIL); bonds in
NVS through a standard knob; report-protocol devices work via
esp_hidh's report map, boot protocol is an optimisation not a
requirement; nothing in `micropython/` is touched; ~40 KB less flash.
Against: more C (~800 lines), and apps do not get a Python `bluetooth`
module — which can be added later as a separate decision, with one
owner of `nimble_port_init` to sort out when it is.

## The pieces, design B

**`drivers/bt_input.c` / `c_bt`**

```
c_bt.start()                 nimble_port_init + host task, esp_hidh_init,
                             reconnect scan for bonded devices; idempotent
c_bt.stop()                  drop connections, ble_hs_stop, host task down
c_bt.scan(seconds)           active scan, HID service (0x1812) OR BLE-MIDI
                             service in the advert; results poll out
c_bt.pair(addr, type)        connect + ble_gap_security_initiate; the
                             passkey, if one is asked for, polls out
c_bt.forget(addr)            ble_store_util_delete_peer + disconnect
c_bt.events()                drained from tulip's tick: ("found", addr,
                             type, name, kind, rssi) / ("passkey", addr,
                             digits) / ("paired", addr) / ("failed",
                             addr, why) / ("gone", addr)
c_bt.devices()               bonded + connected, (addr, name, kind,
                             connected) -- the Devices tab's rows
c_bt.mouse()                 the pointer, if a BLE mouse holds one
c_bt.stats()                 reports in, midi in, sysex dropped, reconnects
```

- **HID reports** land in `esp_hidh`'s callback (its own task) →
  `hid_decode_keyboard()` / `hid_decode_mouse()` shared with USB.
  Keyboard: ask for BOOT protocol first (`esp_hidh_dev_set_protocol`);
  a device that refuses stays in report mode, and a report whose
  `usage` is KEYBOARD and length is 8 is the boot layout by convention
  — anything else is dropped and counted, the sysex rule. Gamepads:
  out of scope for the first cut; esp_hidh tags them and the row says
  "not driven".
- **The mouse pointer** should be ONE piece of state, not two: lift
  `K.mx/my/mbuttons` and the wheel feed out of usb_input.c into the
  shared decoder file, so `port_p4.c`'s `touch_poll_with_mouse` reads
  one position whichever radio moved it. Two mice fighting is the same
  as today.
- **Pairing**: `ble_hs_cfg.sm_io_cap = BLE_HS_IO_DISPLAY_ONLY`,
  `sm_bonding = sm_mitm = sm_sc = 1`, key distribution ENC|ID both
  ways (the ID key is what lets a device that uses resolvable private
  addresses be found again). A keyboard (KeyboardOnly capability)
  then gets **passkey entry: the Tulip shows six digits, you type them
  on the keyboard and press Enter**. A mouse or a MIDI controller
  (NoInputNoOutput) is Just Works. `BLE_GAP_EVENT_REPEAT_PAIRING` is
  answered by deleting the old bond, the example's choice and the
  right one for a keyboard that was factory-reset.
- **Reconnect** is the part that decides whether it feels like a
  product. A bonded BLE keyboard advertises when a key is pressed; the
  Tulip must be SCANNING to see it. Passive scan with
  `BLE_HCI_SCAN_FILT_USE_WL` and the bonded set on the controller's
  whitelist, so only known devices' reports cross the SDIO — an
  unfiltered background scan in a busy office is a steady stream of
  advertising reports over the link for nothing. Restart it on every
  disconnect. First keypress-to-connect is 1-2 s; that is what every
  laptop does too.
- **BLE MIDI** (service `03B80E5A-EDE8-4B33-A751-6CE34EC4C700`, one
  characteristic `7772E5DB-3868-4112-A1A9-F2669D106BF3`, notify):
  discover, write the CCCD, and frame each notification — a header
  byte, then per message a timestamp byte (`0x80|low7`) followed by
  MIDI with running status permitted, sysex spanning packets. ~150
  lines that reduce to whole messages into
  `amy_event_midi_message_received`; sysex dropped and counted.
  MIDI OUT to the device (writes to the same characteristic) chains
  `amy_external_midi_output_hook` behind the gadget's and the USB
  host's — the third link in that chain, and `usb_input_amy_up()`'s
  lesson applies: hook up after `amy_start()`.
- **Bonds** in NVS: `CONFIG_BT_NIMBLE_NVS_PERSIST=y`,
  `CONFIG_BT_NIMBLE_MAX_BONDS` 3 → 8. The `nvs` partition is 24 KB and
  already there; `nvs_flash_init` runs in MicroPython's boot.
- **Threads**: esp_hidh's event loop task and NimBLE's host task both
  call the feed API, which usb_input.c already calls from its own
  task at priority 5 — the same contract. `c_bt.events()` is a ring
  drained from tulip's tick (`midi_q.h`'s shape), never a callback
  into the VM.

**`python/bt.py`** — `supported()`, `start()`, `stop()`, `poll()`
(drains `c_bt.events()` into a small state: scan results, pending
passkey, last error), `scan()`, `pair(addr)`, `forget(addr)`,
`devices()`. Started from tulip.py's boot beside `wifi.start()` iff
`prefs.get("bt_enabled")`; polled in `_tick` beside `wifi.poll()`.

**prefs** — `"bt_enabled": False`. That is the whole of "off by
default": the host stack does not start, the C6's controller sits
idle, and the SDIO carries wifi alone.

**settings, Devices tab** — a **Bluetooth** section in the left
column under the gadget switches (the right column is full: host list
+ nine I2C rows). One checkbox `Bluetooth: keyboards, mice and MIDI
controllers`, applied LIVE on save (`bt.start()`/`stop()`, the
`usb_apply` pattern), a `pair a device...` button live only while on,
and up to four rows of paired devices — `keyboard  Logitech K380  -
connected` — each with a `forget` word. On desktop and web the section
is one sentence: "your computer pairs Bluetooth devices itself".

**The pairing sheet** — a modal in `ui.pick`'s shape (scrim + panel,
one at a time, ask-then-act through `frame()`), opened by that button:

```
  Pair a Bluetooth device                      [X]
  Put the device in pairing mode.  scanning...
  ------------------------------------------------
  keyboard   Logitech K380            -62 dB   >
  mouse      MX Anywhere 3            -70 dB   >
  midi       microKEY Air             -58 dB   >
  ------------------------------------------------
                                        [ rescan ]
```

Tap a row → `connecting...` → for a keyboard the sheet becomes the
passkey: `type  4 8 2 9 1 5  on the keyboard, then Enter` in the BIG
face (it is the one thing on the screen you read from the keyboard's
distance) → `paired` and the row joins the Devices list. A failure is
a sentence on the sheet, not a dismissal. Rows are `kind` from the
advert's appearance (0x03C1 keyboard, 0x03C2 mouse, 0x03C4 gamepad)
or the MIDI service UUID, name from the scan response, filtered to
the two service UUIDs so the list is not every phone in the room.
`bt.pick_rows()` reports what was drawn, `taskbar.layout()`'s contract.

**Boot** — `c_bt.start()` is NOT in the pre-console block where
`c_usb.start()` lives: nothing enumerates on a computer here, and a
NimBLE sync over SDIO is a few hundred ms best done after the banner.
Beside `wifi.start()`, netted the same way.

## Tests and verification

Nothing in this runs on the desktop. What can:

- `make test-hid-decode` — the lifted decoders, fed report bytes,
  asserted against `surfer.keys()`: the USB path gets the test it never
  had, and it is the half a BLE keyboard shares.
- the BLE-MIDI framer, given a `c_bt._midi_feed(bytes)` back door, from
  captured packets (running status, a sysex split across two
  notifications, a timestamp wrap) — CPython-portable if the framer is
  its own file with no IDF in it, `nes_harness.c`'s argument.

**Done on the bench, 2026-09-12, on the P4X (rev v3.2):** the trial
image flashed and booted (so 137 KB more static internal RAM did not
stop it), and from the serial REPL `bluetooth.BLE().active(True)`
came up in **16 ms** with a real controller address
(`98:88:e0:72:56:4e`), a 3 s active scan returned **47 advertisers**
(all random-address, unnamed — phones and laptops in the room; nothing
was in pairing mode), and `active(False)` handed the RAM back.
Internal heap: 150,767 free before, 111,327 with the host up, 150,339
after — about 39 KB for the running host in the trial's internal
allocation mode. HCI over the SDIO link to the C6 is therefore proven
with no new code, and the slave's controller is there. Steps 1, 2 and 5
below are closed.

**BLE MIDI against a Mac, 2026-09-12, same afternoon.** With Audio
MIDI Setup advertising, the P4X found the Mac (`macOS`, public
address, the MIDI service UUID in the advert), connected, and
discovered the MIDI service and its one characteristic (read, write,
write-without-response, notify). Then four pairing attempts taught the
following, in order:

- **Just Works pairs but is not enough.** LE Secure, unauthenticated:
  encrypted and bonded in seconds, and the subscribe was refused with
  ATT error 0x05, insufficient authentication. macOS wants an
  AUTHENTICATED link for its MIDI characteristic (security mode 1
  level 3), so a keyboard-less Tulip cannot use Just Works with a Mac.
  Numeric comparison it is: declare KeyboardDisplay, ask for MITM.
- **MicroPython 1.28's `bluetooth` module drops every passkey prompt
  on a connection the Tulip initiates.** Three runs, three NimBLE
  paths (numeric comparison, LE Secure passkey display, legacy
  passkey display), and no `_IRQ_PASSKEY_ACTION` ever reached Python,
  each failing exactly 30 s later on NimBLE's SM timeout. A debug
  build showed why: NimBLE raised event 11 into
  `peripheral_gap_event_cb` (the callback for connections we make,
  named for the PEER's role), which handles only connect and
  disconnect and hands the rest to a common handler that logs
  `unknown type 11`. The passkey and repeat-pairing cases exist only
  in `central_gap_event_cb`, the advertising side. The newest fetched
  upstream revision (April 2026) has the same hole. Fifteen lines fix
  it — `docs/mpy-1.28-passkey-central.patch`, copying the two cases
  across — and it belongs upstream as a PR. Design B does not touch
  this code path at all. (Two debug detours worth keeping: MicroPython's
  own `mp_printf` from the NimBLE task with no thread state panics the
  board with a null dereference — `esp_rom_printf` is the safe sink
  there — and `make ... deploy` REBUILDS first, so an edit reverted
  before the flash never reaches the board.)
- **With the patch, the whole chain works.** Numeric comparison
  prompt at 6.2 s with code 917515, the same code on the Mac's
  dialog, Connect clicked; encryption update `(encrypted=1,
  authenticated=1, bonded=1, key=16)`; the characteristic read with
  status 0; the CCCD subscribe accepted; a note-on and note-off
  written to the Mac; and within a second the Mac NOTIFIED three
  packets — a MIDI-CI discovery inquiry (`F0 7E 7F 0D 70 ...  F7`
  across three BLE-MIDI packets with timestamps), which is exactly
  the sysex-spanning-packets case the framer has to handle, sent by
  macOS unprompted. Two keys came back to Python to store; the test
  keeps them in `/bt_secrets.py` on the board.
- **The 30 s window is real.** NimBLE's security manager gives the
  peer 30 s to answer; a person who is not looking at the screen when
  the dialog appears gets a failed pairing with no message. The
  pairing sheet should say so, and re-try on a tap rather than make
  anybody hunt for the dialog.

**A BLE keyboard, end to end (8BitDo Retro Mechanical Keyboard,
2026-09-12).** Its manual says outright that it needs a host with
Bluetooth Low Energy, and it behaved like one: held Pair, and the
P4X saw `8BitDo Retro Keyboard` at -42 dB (random address, HID
service in the advert), connected in **2.1 s**, and the keyboard asked
for pairing itself — Just Works, `(encrypted=1, authenticated=0,
bonded=1, key=16)`, no code anywhere, which is what a keyboard-and-
no-display host wants and the opposite of what macOS demanded for
MIDI. Keystrokes arrived from 4.3 s on: **82 notifications in 40 s**,
plus a battery-level notify (75%) on a characteristic outside the HID
service. Two things about the reports matter for the driver:

- **They are 16-byte NKRO bitmaps, not 8-byte boot reports** — one
  bit per key, so a modern keyboard in report mode is not decodable
  by the USB driver's boot-report decoder as it stands. The driver
  either writes Protocol Mode = boot first (esp_hidh can, and the
  first thing to try) or reads the report map and decodes the bitmap;
  the `usage` esp_hidh attaches to each report says which shape it is.
- **The HID service had fifteen characteristics** (handles 29..77),
  the picture of a report-protocol device with several report IDs;
  esp_hidh's report-map parse is exactly what turns that into
  "keyboard input, report id 1". Doing it by hand in Python is what
  the probe had to do and is not the product path.

So the two device classes the feature is for have now both been
driven from the P4X over the C6, with no driver code written: a
keyboard (Just Works, report protocol) and BLE MIDI (authenticated,
notify with sysex spanning packets). Bench steps 3 and 4 are closed
except for the passkey-display flow, which needs a keyboard that
insists on MITM; the 8BitDo does not.

On the bench, in the order that costs least first:

1. Read `transport: - BLE only` off the boot log. Free.
2. Flip the five lines, `CONFIG_BT_NIMBLE_STATIC_TO_DYNAMIC=n`,
   `MICROPY_PY_BLUETOOTH (1)` (the trial config), flash, and at the
   prompt: `import bluetooth; b = bluetooth.BLE(); b.active(True);
   b.gap_scan(2000)`. Proves HCI over SDIO end to end with no new
   code. Also the moment to measure the SDIO race under a scan.
3. `esp_hidh` with a BLE mouse (Just Works): the cheapest real HID
   device, and it exercises the pointer merge.
4. A keyboard: passkey display, boot vs report protocol, ctrl chords
   (the drivers-agreeing rule), key repeat, reconnect after sleep.
5. A BLE MIDI controller into AMY, then `midi.send` back out.
6. Wifi under load with a mouse moving: the flash-boot race.

## Unknowns, ranked

1. **Flash**: the number above against 164 KB of headroom, and
   whether a partition reflow is acceptable now (two boards) — it only
   gets harder.
2. **The SDIO race** widening under BT traffic; esp_hosted 2.7.0 is
   MicroPython's pin, not ours.
3. **The bench C6's slave firmware**: which esp_hosted version, and
   whether its BT is on. One log line answers it.
4. **Reconnect ergonomics** with resolvable private addresses — needs
   the IRK distributed at pairing and NimBLE's resolving list; the
   example glue does not exercise it.
5. **Report-protocol-only keyboards** (no boot mode): how many, and
   whether esp_hidh's map gives enough to decode the common 8-byte
   layout without a full report-map interpreter.

## Effort

Roughly: hid_decode lift + tests, a day; bt_input.c (host lifecycle,
scan, pair, esp_hidh feed, reconnect), three to four days on the
bench; BLE MIDI in and out, a day; bt.py + prefs + Devices section +
pairing sheet, two days; partition/flash decision and the CLAUDE.md
section, a day. Call it two weeks with the bench time that pairing
edge cases always take. The 3-line MicroPython fix is only needed if
design A is chosen or the `bluetooth` module is wanted for apps later.
