# Tulip 2 on iOS — experimental, parked

> **This build is experimental and is not kept up to date.** Nothing in
> this repository builds it any more — CI included — and changes to the
> rest of Tulip 2 are not checked against it. It worked in September
> 2026 (boot, the REPL, AMY with sound, CoreMIDI, multitouch, TestFlight
> uploads) and was set aside before the first public release so that
> the desktop and web builds get the attention. Expect it to need work.

It is the desktop build cross-compiled for iOS: the same MicroPython
unix port, the same surfer SDL display layer, AMY on miniaudio and
CoreMIDI, wrapped in an app bundle.

## Trying it again

1. Add `include ios/ios.mk` to the bottom of the top-level `Makefile`.
   That file holds the old targets exactly as they were.
2. You need full Xcode (with `xcode-select -s` pointing at it, not at
   the Command Line Tools), `cmake` and `ninja`.
3. `make ios-sim` builds for the Simulator; `make ios` for a device;
   `make ios-install` signs the device build and installs it on whatever
   `xcrun devicectl` sees plugged in (signing needs an Apple ID signed in
   to Xcode once; `sign.sh` says so when it is missing).
4. Build output lands in `build/ios/`. The app's stdout is written to
   `Documents/console.txt` inside the app's container.

Likely first failures: an AMY source added upstream since (the list in
`tulip5ios/micropython.mk` names them one by one), or a new driver the
desktop build gained.

## Design notes

What follows is the section the project's developer notes carried while
the build was maintained, kept as it was written. It describes the
state of things at the time.


`make ios-sim` and `make ios` built Tulip 5 as a real iPad/iPhone app —
the DESKTOP build cross-compiled: the same unix port, the same surfer
SDL hal, the same amy on miniaudio and CoreMIDI, in a .app. `ios/` holds
the pieces; artifacts land in `build/ios/`; `make ios-install` signs the
device build and puts it on whatever `devicectl` sees plugged in.
Nothing is frozen — the bundle carries the Python tree like the mac
.app does, under **`py/` and NEVER `tulip/`**: SDL chdirs into the
bundle, the unix port puts the cwd on `sys.path`, and a directory named
`tulip` beside the binary is what `import tulip` then silently imports —
an empty module, exit 0, black screen, no error anywhere (the amyworld
nesting bug's exact shape, one layer down).

The pieces, and why each exists:

- **SDL2 is built from source per flavor** (simulator/device), shallow-
  cloned by `ios/build.sh` and patched with `ios/sdl2-tulip.patch` —
  two lines exporting `SDL_tulip_kb_height_pt`, the keyboard height
  UIKit tells SDL and SDL tells nobody. The hal fits its view into the
  space the keyboard leaves; without the patch that number is
  unreachable from C.
- **`ios/main_ios.c`** is the entry: SDL owns startup on iOS (nothing
  SDL runs before UIApplicationMain), so `main()` hands to
  `SDL_UIKitRunApp`, which calls back once UIKit is up; the callback
  sets MICROPYPATH from the bundle and calls the port's own main,
  renamed to `mp_ios_main` by `-Dmain=` — and the whole build carries
  `-DSDL_MAIN_HANDLED`, or SDL_main.h's own `#define main` collides
  with ours under -Werror. stdout/stderr are freopen'd to
  `Documents/console.txt`, the one place an iOS app's prints can
  actually be read.
- **`ios/variant/`** is the port config, outside the pinned tree.
  `system()` is __IOS_PROHIBITED and ports/unix/modos.c calls it —
  `ios/ios_prefix.h` force-includes stdlib then renames the CALL to a
  stub. And `MICROPY_USE_INTERNAL_PRINTF (0)`, which is load-bearing:
  MP's internal printf exports global vsnprintf/snprintf, statically
  linked SDL bound its SDL_vsnprintf to it, and mp_vprintf strlen()s
  the NULL %s SDL passes building controller-mapping strings — a
  SIGSEGV seconds after boot, and the mac never sees it because SDL is
  a dylib there. THE GENERAL LESSON: static third-party C in a
  MicroPython binary meets MP's libc-shadowing symbols.
- **Two Objective-C prebuilds**: miniaudio must be compiled AS
  Objective-C on iOS (it includes AVFoundation headers there), and
  amy's macos_midi.m — CoreMIDI is the same framework on iOS — needs
  only `ios/cg_shim.h` for a vestigial CGEventSource. MP's build
  compiles .c only, so both arrive as objects, the mac build's own
  trick.
- **`ios/shell/`** is a minimal Xcode project whose ONLY job is
  signing: built once with `-allowProvisioningUpdates` and a signed-in
  Apple ID, it mints the Apple Development certificate, registers the
  bundle id and downloads the team profile — the three things no
  hand-rolled codesign can conjure. `ios/sign.sh` then signs the real
  app with the shell's certificate, entitlements and embedded profile.
  Reinstalls MUST re-sign after every rebundle or devicectl refuses
  with "integrity could not be verified".

- **`c_ios.screen()`** is the viewport in UIKit POINTS, and ui.py asks
  for it before `surfer.init` — so the machine is sized to the phone
  rather than the phone being letterboxed around a 1024x600 machine.
  What it subtracts is what the machine will not get: the key bar, the
  home indicator, and the island. That is not tidiness — surfer fits
  the framebuffer into what is left and snaps to a whole multiple where
  it can, so asking for the whole 402x874 of an iPhone lands on 2.876x,
  which is nearest-neighbour: some rows of a glyph three pixels tall
  and some four, on every letter on the screen. Asking for what is
  actually free lands on exactly 3.

  **THE SAFE AREA HAS TO BE ASKED FOR BEFORE THERE IS A WINDOW.**
  `UIScreen` carries bounds and no insets, and at the moment this runs
  the scene exists with **no windows in it** — measured on an iPhone 16
  Pro, `scenes=1 wins=0`, so walking the scene's windows finds nothing
  and every inset reads 0, which is exactly the answer that puts the
  machine's first line under the Dynamic Island. So `safe_insets()`
  MAKES one: a UIWindow on the scene with a root controller, shown, has
  real insets the moment it is in the hierarchy (62/34 on that phone),
  and hiding it again leaves SDL's own window to become key a moment
  later. It is kept in a static rather than released — under ARC the
  local would be the last reference, and a window that has been key is
  not one to deallocate to save an allocation at boot.

  **THE ORIENTATION AT LAUNCH IS THE MACHINE'S SHAPE.** Held upright a
  phone boots a 402-wide Tulip; held sideways, an 874-wide one. UIDevice
  is asked rather than the bounds, because with no window yet there is
  no interface orientation to read. The insets move with it: in portrait
  the island is at the top, and turned it is at one SIDE, so its inset
  comes off the WIDTH — subtracting `safe.top` there subtracts nothing
  (UIKit reports top=0 in landscape) and the island sits on the machine,
  which is what the first landscape boot did. Measured: 402x670 upright,
  750x335 turned, both at an exact 3x.

  **AND TURNING IT WHILE IT RUNS CAN DO NOTHING, so it says so.** The
  framebuffer is allocated once and SDL locks the app to its aspect
  (above), so a rotation is silently ignored — indistinguishable from a
  machine that has hung. The key bar grows an orange **↻** when the
  device is held the other way, and it goes again if you turn back.
  Tapping it REBOOTS THE MACHINE IN PLACE — the app never goes away.
  `c_ios.reboot` raises SystemExit, the machine unwinds out of `import
  tulip`, `mp_ios_main` returns, and the loop in `ios/main_ios.c`
  starts a FRESH VM. That is the whole mechanism, and it has to be a
  fresh one: every layout number in the system (`ui.W`, the bar's
  height, an app's own constants) was computed when its module was
  imported, so re-laying-out means re-importing, which asks
  `c_ios.screen()` again. `tulip.reboot()` is the same call, and
  `c_ios.reboot_asked()` is polled in `_host_chrome_tick` beside the
  pad button — a latch, for the pad button's reason.

  Nothing else restarts. AMY guards its own start and keeps playing;
  surfer re-shapes its display rather than rebuilding it
  (`surfer_port_resize`, which is what the submodule gained for this);
  the key bar is dropped by hand between runs, because its view belongs
  to the window. A LOOP rather than a return, because SDL deliberately
  does not exit when the machine's main returns ("we don't actually
  exit to support applications that do setup in their main function",
  SDL_uikitappdelegate.m) — returning leaves a live app with a dead
  machine on the glass, which is what a black screen after a fed REPL
  turned out to be.

  **THE FIRST VERSION TORE THE DISPLAY DOWN AND CRASHED ON THE SECOND
  ROTATION.** Destroying the SDL window destroys its view controller,
  and a keyboard notification then arrived at one that had gone:
  `objc_retain` under `-[SDL_uikitviewcontroller updateKeyboard]`,
  SIGSEGV inside UIKit, from an observer nothing in this repo can see.
  Once was fine and twice was fatal, which is the shape of a teardown
  race. surfer re-shapes in place now and the class is gone. Verified
  on the simulator: two reboots in one process, three boots, no crash
  report.

  **THE TOP INSET IS PAID ONCE, and it took a real phone to get there.**
  surfer reserves the island's band now
  (`surf_host_chrome_top_q16`, set beside the key bar's own fraction in
  `place_bar` — measured in UIKit's coordinate space, and 0 in
  landscape where the island is at the side instead). The machine is
  402x732 upright.

  It was doubled before: surfer CENTRES what it fits, so clearance at
  the top had to be bought with slack, and slack is split — 62 points
  of island cost 62 at the bottom. That was merely wasteful in the
  simulator and **wrong on hardware**, which is what a photo from a
  real iPhone showed: with the KEYBOARD UP the fit is against the short
  band above it, there is no slack at all, and the machine landed hard
  against the top of the screen with the second line of its banner
  behind the pill. A band that has to be clear has to be RESERVED; the
  old note is kept below because the reasoning is what made the
  difference.

  **THE TOP INSET WAS PAID TWICE**, and that was surfer's centring rather
  than a mistake: `update_view` fits the framebuffer into what the host
  chrome leaves and CENTRES it, so the only way to buy clearance at the
  top is to leave slack, and slack is split. 62 points of island costs
  62 at the bottom, where it lands as a band above the key bar. The
  machine comes out 402x670 of a 402x874 screen, at an exact 3x. The
  alternative is a top reservation in surfer to match the bottom one it
  already has (`surf_host_chrome_q16`), which would recover those
  points — a change to a shared library, and so not tulip5's to make on
  the way past.

What the port proved about the shared code: the machine runs unmodified
— boot, REPL, task bar, AMY with sound, CoreMIDI, real multitouch into
`surfer.touches()` — and it found two real surfer bugs the desktop
could not see (the contact table handing out window points, fixed, and
the screen-keyboard lifecycle, now the kb/pd bar buttons + vpad.py).
The keyboard bar button and the vpad overlay draw only where
`surfer.screen_keyboard()` answers, so every other target's bar is
untouched. A hardware keyboard case types through the hal's iOS
key-down synthesis (usb_input.c's HID answer, one layer up), including
ctrl chords; long pastes are still bounded by surfer's 64-deep key ring.

Debugging notes that earned their keep: the port STRIPS the binary
(`STRIP=true` keeps symbols); the wrapper and libraries ride in LDFLAGS
where make cannot see them, so `build.sh` deletes the binary before
every port make — a stale binary shipped once; and a simulator run is
fully drivable headless (`simctl install/launch`, screenshots,
`Documents/console.txt`), which is how all of this was brought up.

