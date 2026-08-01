# NOTE: adding or removing an app here also means editing FROZEN_MODULES
# in tulip.py — the boot banner lists what you can import, and MicroPython
# cannot enumerate frozen modules, so on device that list is the only way
# it knows. On the desktop the same list is scanned off sys.path.
include("$(PORT_DIR)/boards/manifest.py")
# boot straight into tulip mode (frozen main.py runs after boot.py)
module("main.py", base_path="$(BOARD_DIR)")
# Tulip 5 environment (tulip5's own tulip.py): boots on the panel
module("tulip.py", base_path="$(BOARD_DIR)/../../python")
# the user filesystem (here: the `vfs` partition MicroPython's own _boot
# already mounted at /) and the shell that browses it
# the app model: UIScreen, the task bar and the app launcher
module("ui.py", base_path="$(BOARD_DIR)/../../python")
module("midi.py", base_path="$(BOARD_DIR)/../../python")
# wifi: the C6 over SDIO, driven through network.WLAN. tulip.py imports
# this unconditionally, so it MUST be frozen or the boot dies on it.
module("wifi.py", base_path="$(BOARD_DIR)/../../python")
# the deferred/coroutine scheduler; tulip.py polls it on the tick, so
# like wifi.py it MUST be frozen or the boot dies importing it.
module("task.py", base_path="$(BOARD_DIR)/../../python")
# ...and the non-blocking fetch built on it. tulip.py polls it, so it
# is frozen for the same reason task.py and wifi.py are.
module("net.py", base_path="$(BOARD_DIR)/../../python")
# the zone, and NTP for a board with no RTC battery. tulip.py polls it
# on the tick and taskbar draws through it, so it is frozen for the same
# reason the three above are: an unfrozen import here is a dead boot.
module("clock.py", base_path="$(BOARD_DIR)/../../python")
# an app's own saved settings, one file per app under data/
module("appdata.py", base_path="$(BOARD_DIR)/../../python")
# the strip along the bottom: Apps, REPL, a slot per running app, clock
module("taskbar.py", base_path="$(BOARD_DIR)/../../python")
# an app's picture, in the bar and the launcher. appicon.py is the
# lookup (a user PNG first, then the baked atlas); app_icons.py is
# the atlas, baked by tools/gen_app_icons.py.
module("appicon.py", base_path="$(BOARD_DIR)/../../python")
# where a frame's milliseconds go, in the real host loop (framebench.py)
module("framebench.py", base_path="$(BOARD_DIR)/../../python")
# ...and its two square buttons' art: the tulip mark + a Kenney CRT,
# baked by tools/gen_taskbar_icons.py
module("taskbar_assets.py", base_path="$(BOARD_DIR)/../../build/gen")
module("app_icons.py", base_path="$(BOARD_DIR)/../../build/gen")
# who owns which AMY synth/osc/sequencer slot, so two apps can make a
# noise at once without landing on the same numbers
module("synth.py", base_path="$(BOARD_DIR)/../../python")
module("fs.py", base_path="$(BOARD_DIR)/../../python")
module("pysh.py", base_path="$(BOARD_DIR)/../../python")
# the editor: edit("file.py") — pye on a VT terminal (vt.py) on the glass
module("vt.py", base_path="$(BOARD_DIR)/../../python")
module("edit.py", base_path="$(BOARD_DIR)/../../python")
module("tulip_pye.py", base_path="$(BOARD_DIR)/../../python")
module("editor_assets.py", base_path="$(BOARD_DIR)/../../build/gen")
# ...and the launcher entry point for it: `editor` in the Apps list
module("editor.py", base_path="$(BOARD_DIR)/../../apps")
# `friend` at the prompt: the code-writing helper, all textgrid
module("friend.py", base_path="$(BOARD_DIR)/../../apps")
# the Gamma 9001 drum machine — TULIP5's real one (AMY sequencer +
# gamma drum banks); surfer keeps the silent UI demo.
module("amyboard.py", base_path="$(BOARD_DIR)/../../apps")
module("midimon.py", base_path="$(BOARD_DIR)/../../apps")
module("gamma9001.py", base_path="$(BOARD_DIR)/../../apps")
module("gamma_sounds.py", base_path="$(BOARD_DIR)/../../build/gen")
# Voices: multitouch piano + patch browser: `import voices`
module("voices.py", base_path="$(BOARD_DIR)/../../apps")
module("voices_patches.py", base_path="$(BOARD_DIR)/../../build/gen")
# every baked font on screen, paged: `import fontshow`
module("fontshow.py", base_path="$(BOARD_DIR)/../../apps")
# The demos, converted to the app model and now OURS — surfer keeps its
# own copies for its own repl. Their assets still come from surfer.
# the sprite demo (Kenney CC0 art): `import space`
module("space.py", base_path="$(BOARD_DIR)/../../apps")
module("space_assets.py", base_path="$(BOARD_DIR)/../../surfer/bindings/surfer/examples")
# the parallax game — TULIP5's copy (plays music/sfx through AMY);
# surfer keeps a silent compositor-demo version. Assets stay in surfer.
module("parallax.py", base_path="$(BOARD_DIR)/../../apps")
module("parallax_assets.py", base_path="$(BOARD_DIR)/../../surfer/bindings/surfer/examples")
# the forest game (arrow keys / touch-drag the elf): `import forest`
module("forest.py", base_path="$(BOARD_DIR)/../../apps")
module("forest_assets.py", base_path="$(BOARD_DIR)/../../surfer/bindings/surfer/examples")
# A8 tint color cycling (hardware one-entry palette): `import pulse`
module("pulse.py", base_path="$(BOARD_DIR)/../../apps")

module("padtest.py", base_path="$(BOARD_DIR)/../../apps")
# settings: fonts, console colour, volume, wifi — and prefs, the file of
# plain Python behind them that boot reads
module("prefs.py", base_path="$(BOARD_DIR)/../../python")
module("settings.py", base_path="$(BOARD_DIR)/../../apps")
# Mille Bornes in black and white, card faces drawn at load time from
# surfer shapes — no art to freeze: `import rally`
module("rally.py", base_path="$(BOARD_DIR)/../../apps")
# Klondike, with Kenney's card deck baked into one atlas: `import solitaire`
module("solitaire.py", base_path="$(BOARD_DIR)/../../apps")
module("card_assets.py", base_path="$(BOARD_DIR)/../../build/gen")
# the TB-303: one AMY osc through a resonant lowpass, on the real panel
module("tb303.py", base_path="$(BOARD_DIR)/../../apps")
# a four-channel pattern tracker, all of it on one textgrid: `import
# tracker`. It needs voices_patches for the instrument picker's names,
# which voices.py already freezes above.
module("tracker.py", base_path="$(BOARD_DIR)/../../apps")
# 16 faders and 16 knobs sending MIDI CC out of the UART, each one
# assignable: `import midicontrol`
module("midicontrol.py", base_path="$(BOARD_DIR)/../../apps")
# the render tap made visible: scope, waveform, spectrum, spectrogram.
# All four draw procedurally into two images, which is what it is for.
module("audioview.py", base_path="$(BOARD_DIR)/../../apps")
# multitouch scribble pad, for looking at the touchscreen: `import paint`
module("paint.py", base_path="$(BOARD_DIR)/../../apps")
# every surfer widget on one screen, with live readouts: `import widgets`
module("widgets.py", base_path="$(BOARD_DIR)/../../apps")
# the canned no-vsync parallax benchmark: `import bench` (board compare)
module("bench.py", base_path="$(BOARD_DIR)/../../apps")
# AMY polyphony ramp: `import amybench` (voices vs render load vs CPU)
module("amybench.py", base_path="$(BOARD_DIR)/../../apps")
# AMY's Python package from the pinned submodule: `import amy` ->
# amy.send(...). It binds the c_amy C module (drivers/amy_p4.c).
package("amy", base_path="$(BOARD_DIR)/../../amy")
# No font modules: every face is a surfer built-in compiled into the
# firmware and reached by name (surfer.fonts() lists them). The console
# uses bigblue12; the UI uses helvR08 / helvR18.
