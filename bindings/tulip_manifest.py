# THE TULIP PAYLOAD, ONCE. What the device build and the web build both
# freeze: the environment, every app, and the art the apps import.
#
# It is one file because the two lists diverged, silently, and the
# desktop is structurally unable to notice. `make mac` freezes NOTHING —
# apps/ is a real directory on sys.path — so an app can be written,
# tested and shipped while being in neither manifest, work perfectly on
# a laptop, and simply not exist in the browser and on the board. That
# is exactly what happened to atlas and pixie. `tools/check_manifests.py`
# is the other half of the answer (it runs in `make lint`); this file is
# the half that means there is nothing to keep in step.
#
# PATHS ARE RELATIVE TO THIS FILE, and that is what makes one list serve
# two callers with different roots. MicroPython's manifest reader chdirs
# into the directory of each manifest it includes
# (tools/manifestfile.py: `os.chdir(os.path.dirname(manifest_path))`),
# so `../apps` here means tulip5/apps whether the including manifest
# lives in boards/TULIP_P4/ or in bindings/tulip5/web/ — no $(BOARD_DIR),
# no options, nothing for a third target to get wrong.
#
# WHAT IS *NOT* HERE is what genuinely differs, and it is only three
# things, all on the device: `main.py` (the frozen boot entry — web is
# booted by its host page instead) and the two benchmarks, which measure
# a board. Anything else belongs in this file.
#
# Adding an app here also means adding it to `ui.FROZEN_APPS`: a frozen
# module has no source, so `is_app()` cannot read it for the `(ui.App)`
# marker and the launcher will not list it. check_manifests.py fails the
# build if you forget.

PY = "../python"
APPS = "../apps"
GEN = "../build/gen"
# The demos were converted to the app model and are OURS now — surfer
# keeps its own copies for its own repl — but their baked art still
# lives in surfer's examples dir.
EX = "../surfer/bindings/surfer/examples"

# ---------------------------------------------------------------- the environment
# WHICH BUILD THIS IS -- one banner line, generated fresh every build
# (tools/gen_build_info.py). Frozen rather than left to the desktop's
# sys.path because the targets that most need it are the two that freeze:
# a flashed board and a deployed page both look identical to their
# predecessors otherwise.
module("build_info.py", base_path=GEN)
# Tulip 2 itself: `import tulip` boots it. On device that is main.py's
# job; on web the host page drives tulip.frame() per animation frame.
module("tulip.py", base_path=PY)
# the app model: UIScreen, the task bar and the app launcher
module("ui.py", base_path=PY)
module("fs.py", base_path=PY)
module("pysh.py", base_path=PY)
# the strip along the bottom: Apps, REPL, a slot per running app, clock
module("taskbar.py", base_path=PY)
# the on-glass gamepad, toggled from the bar where the input IS the
# glass (iOS); inert elsewhere, so it freezes everywhere
module("vpad.py", base_path=PY)
# an app's picture, in the bar and the launcher. appicon.py is the
# lookup (a user PNG first, then the baked atlas); app_icons.py is the
# atlas, baked by tools/gen_app_icons.py.
module("appicon.py", base_path=PY)
# ...and the app's OWN pictures: the PNGs beside its main.py, animated
# or not, which is what Tulip Friend writes instead of an assets.py.
# It imports anim.py, frozen below.
module("art.py", base_path=PY)
# ...and what an app LOOKS LIKE running: is this folder an app, and a
# PNG of it after a few frames. World uses it on the way out, so it is
# in python/ rather than apps/ for worldnet's reason — the prompt's
# `world.upload` reaches it too.
module("appshot.py", base_path=PY)
module("taskbar_assets.py", base_path=GEN)
module("app_icons.py", base_path=GEN)
module("pixie_icons.py", base_path=GEN)
# THESE FIVE MUST BE FROZEN OR THE BOOT DIES ON THE IMPORT: tulip.py
# imports each at module scope and polls them on the tick. midi.py was
# missing from web for several commits and took the whole build down at
# boot with "no module named 'midi'", which nothing tested.
module("midi.py", base_path=PY)
module("wifi.py", base_path=PY)
# ...and the Bluetooth keyboard, polled the same way. Imports
# `bluetooth` inside a try, so it freezes everywhere and says
# supported() False where there is no BLE host (desktop, web).
module("bt.py", base_path=PY)
module("task.py", base_path=PY)
module("net.py", base_path=PY)
module("clock.py", base_path=PY)
# the card slot: mounted at /sd by fs.setup when a card answers, and
# /sd rides the END of sys.path -- see sd.py for the whole stance
module("gate.py", base_path=PY)
module("sd.py", base_path=PY)
# ...and the card, or the flash, handed to a COMPUTER over the USB
# gadget's MSC class: share/unshare/convert. Device-only in effect (it
# imports c_usb), frozen everywhere so the manifest stays one list.
module("usbdisk.py", base_path=PY)
# card speed, prints rather than presenting -- not a launcher app
module("sdbench.py", base_path=APPS)
# the polyphony ramp under a moving sprite: an APP (it presents), so
# it is in FROZEN_APPS and the launcher's Dev folder, unlike the two
# device-only benches that print
module("amyload.py", base_path=APPS)
# what is running and who has the CPU: the apps, the FreeRTOS tasks, a graph
module("tasks.py", base_path=APPS)
# the audio input through amy's effects, with a dry/wet blend
module("pedals.py", base_path=APPS)
# a light on every beat of the audio input, and a kick with it (the tracker is C)
module("cvgate.py", base_path=APPS)
module("cvscope.py", base_path=APPS)
module("cvnote.py", base_path=APPS)
# a synth played from gate in + CV in 1, timed against the same key as USB MIDI
module("cvbench.py", base_path=APPS)
module("tempo.py", base_path=APPS)
# an app's own saved settings, one file per app under data/
module("anim.py", base_path=PY)
module("appdata.py", base_path=PY)
# who owns which AMY synth/osc/sequencer slot, so two apps can make a
# noise at once without landing on the same numbers
module("synth.py", base_path=PY)
# the shared runtime of an EXPORTED beat — gamma9001's and pattern's
# export buttons splice its template text into the module they write
module("beatexport.py", base_path=PY)
# AMY's own Python package from the pinned submodule, so synth.py's
# `import amy` finds the real thing rather than its no-AMY stand-in.
# It binds the c_amy C module — drivers/amy_p4.c and drivers/amy_web.c.
package("amy", base_path="../amy")
# the editor: edit("file.py") — pye on a VT terminal (vt.py) on the glass
module("vt.py", base_path=PY)
module("edit.py", base_path=PY)
module("tulip_pye.py", base_path=PY)
module("editor_assets.py", base_path=GEN)
# settings, and prefs — the file of plain Python behind them that boot
# reads before there is a console to complain to
module("prefs.py", base_path=PY)
# the screen's own knobs (brightness). Device-only in effect, but frozen
# everywhere: tulip.py imports it at boot and an import it cannot
# resolve is a dead boot — the same reason wifi.py ships to the browser.
module("panel.py", base_path=PY)
# which audio device and which MIDI port — the mac Devices menu's other
# half. Frozen everywhere for panel.py's reason: tulip.py imports it at
# boot, and it is written to ask whether the binding is there rather than
# to branch on a platform name, so on a board or in a browser it is a
# poll that does nothing.
module("audiodev.py", base_path=PY)

# ------------------------------------------------------------------------ the apps
# the launcher entry point for the editor: `editor` in the Apps list.
# It exists because ui.start() runs an app by IMPORTING it, and edit.py
# cannot build a screen at import time.
module("editor.py", base_path=APPS)
# `friend` at the prompt: the code-writing helper, all textgrid
module("friend.py", base_path=APPS)
# `atlas`: 39,713 pieces of Kenney art, searched over the network. It
# needs `net`, which both of these targets have — a browser's `fetch`
# and the board's sockets are the same API behind it. pixie is its Edit
# target (a "coming soon" screen today) and ships WITH it, because a
# button that goes nowhere is worse than a screen that says so.
module("atlas.py", base_path=APPS)
module("pixie.py", base_path=APPS)
# the Gamma 9001 drum machine — Tulip 2's real one (AMY sequencer +
# gamma drum banks); surfer keeps the silent UI demo.
module("gamma9001.py", base_path=APPS)
module("gamma_sounds.py", base_path=GEN)
module("amyboard.py", base_path=APPS)
# ...and its World page: the AMYboard's 128x128 OLED emulated on a
# surfer image, and the AMYboard World browser that downloads a sketch
# and runs its loop() off AMY's sequencer tick. Library modules, so they
# live in python/ and are not in FROZEN_MODULES — nobody types them.
module("amyoled.py", base_path=PY)
module("amyworld.py", base_path=PY)
# The two tulipcc libraries World sketches actually import, under
# tulipcc's names. `patches` names a patch or a drum and is a VIEW over
# voices_patches rather than a second copy of the same 257 strings;
# `music` is chords and scales and is a straight copy, since it is pure
# Python with nothing here for it to drift against.
module("patches.py", base_path=PY)
module("music.py", base_path=PY)
module("midimon.py", base_path=APPS)
# nodes: the touch node editor -- generators on a pannable canvas,
# patch cords between them, an inspector of knobs per node
module("nodes.py", base_path=APPS)
# Voices: multitouch piano + patch browser. tracker needs
# voices_patches too, for its instrument picker's names.
module("voices.py", base_path=APPS)
module("voices_patches.py", base_path=GEN)
# a four-channel pattern tracker, all of it on one textgrid
module("tracker.py", base_path=APPS)
# recycle: the 90s breakbeat slicer — waveform, auto-sliced hits, tap
# to play each one out of AMY's memory PCM. Breaks come from the user
# directory (breaks/*.wav), never frozen: they are somebody's records.
module("recycle.py", base_path=APPS)
# a four-voice piano-roll pattern sequencer: draw notes with a finger,
# 32 8th-note steps in AMY's C sequencer, one slot per step
module("pattern.py", base_path=APPS)
# the TB-303: one AMY osc through a resonant lowpass, on the real panel
module("tb303.py", base_path=APPS)
# ten faders and ten knobs sending MIDI CC, each one assignable
module("midicontrol.py", base_path=APPS)
# the render tap made visible: scope, waveform, spectrum, spectrogram
module("audioview.py", base_path=APPS)
# Midnight Commander: two panels of files, an emoji per kind, and the
# operations on the word row. All textgrid, so there is no art to freeze
module("files.py", base_path=APPS)
# ssh, and the client library behind it. `sshclient` is in python/ rather
# than apps/ for worldnet's reason: the FILES app uses it too, and the
# prompt can. `sshcrypt` is the four primitives MicroPython does not
# expose (X25519, AES-CTR over ECB, HMAC, ed25519/RSA verify) and
# `servers` is the profile list both apps read, which is why it is its
# own appdata drawer and not either app's.
module("ssh.py", base_path=APPS)
module("sshclient.py", base_path=PY)
module("sshcrypt.py", base_path=PY)
module("servers.py", base_path=PY)
# every baked font on screen, paged — and on its third tab the EMOJI
# set, searchable, which was its own app until it turned out to be the
# same question: which pictures this machine can draw, and which faces.
# No art to freeze either way; the emoji atlas is a surfer built-in face
# like any other.
module("fontshow.py", base_path=APPS)
# fonts, console colour, volume, wifi, the clock
module("settings.py", base_path=APPS)
# Mille Bornes, card faces drawn at load time from surfer shapes — no
# art to freeze
module("rally.py", base_path=APPS)
# a NES in a window. The emulator itself is C (drivers/nofrendo behind
# `c_nes`), so this is the whole Python side and there is no art: the
# picture is 57k pixels the emulator writes into one surfer Image every
# frame. A COMMERCIAL cart is never frozen and never will be — a ROM is
# the user's file, read from the user directory at run time. The one
# exception is deliberate and licensed for it: nes_fallback bakes Chase
# (Shiru's public-domain homebrew, assets/chase/README.md), so a machine
# with no .nes of its own still boots something on every target.
module("nes.py", base_path=APPS)
module("nes_fallback.py", base_path=GEN)
# spinning low-poly glTF models through surfer.mesh — the models are
# REAL .glb bytes (Kenney starter-kit art, MIT, assets/lowpoly),
# repacked by tools/gen_lowpoly.py to only what the loader reads
module("lowpoly.py", base_path=APPS)
module("lowpoly_models.py", base_path=GEN)
# the isometric platformer diorama: twelve Platformer Kit models
# (CC0, assets/isostage — the asset service's own stripped bytes),
# baked by tools/gen_isostage.py
module("isostage.py", base_path=APPS)
module("isostage_models.py", base_path=GEN)
# ...and the track demo's stadium: the Racing Kit circuit merged to one
# .glb plus the four Car Kit vehicles (CC0, assets/track), baked by
# tools/gen_track.py
module("track.py", base_path=APPS)
module("track_models.py", base_path=GEN)
# the procedural drawing demos, in one window: generators (noise,
# perlin, plasma, gradients, SDFs, the fire) and filters (blur,
# bloom, crt, grade, sobel, feedback). C is drivers/shade.c and
# drivers/fire.c; this is the whole Python side and there is no art
module("shaders.py", base_path=APPS)
module("lifetv.py", base_path=APPS)
# Klondike and Golf, with Kenney's deck baked into one atlas
module("solitaire.py", base_path=APPS)
module("card_assets.py", base_path=GEN)
# Pipe Dream, with Kenney's Puzzle Pack 2 pipes baked into one atlas
# (tools/gen_pipes.py: empty/filled shapes, start stubs, water head)
module("pipes.py", base_path=APPS)
module("pipes_assets.py", base_path=GEN)
# the sprite demo (Kenney CC0 art)
module("space.py", base_path=APPS)
module("space_assets.py", base_path=EX)
# node.tween() demonstrated: four eases racing, drift+fade on one node,
# a pulsing scale, and ui.tween for a value no node carries. The four
# animals (Kenney CC0, assets/tweens) are baked by
# tools/gen_tweens_assets.py
module("tweens.py", base_path=APPS)
module("tweens_assets.py", base_path=GEN)
# the parallax game — Tulip 2's copy, which plays music and sfx through
# AMY; surfer keeps a silent compositor-demo version
module("parallax.py", base_path=APPS)
module("parallax_assets.py", base_path=EX)
# the forest game (arrow keys / touch-drag the elf)
module("forest.py", base_path=APPS)
module("forest_assets.py", base_path=EX)
# A8 tint colour cycling, on the hardware's one-entry palette
module("pulse.py", base_path=APPS)
module("padtest.py", base_path=APPS)
# surfer.text_image watched working: three bakes, scales breathing
module("textscale.py", base_path=APPS)
# multitouch scribble pad, for looking at the touchscreen
module("paint.py", base_path=APPS)
# every surfer widget on one screen, with live readouts
module("widgets.py", base_path=APPS)

# TULIP WORLD: the app, and the client library it is a drawing of.
# worldnet is in python/ rather than apps/ because the PROMPT uses
# it too -- tulip.py binds `world` the way it binds `friend`.
module("world.py", base_path=APPS)
module("worldnet.py", base_path=PY)

# ...and whether a newer Tulip exists: settings' Update tab reads the
# firmware mirror through this.
module("update.py", base_path=PY)

# No font modules anywhere: every face is a surfer built-in compiled
# into the binary and reached by name (surfer.fonts() lists them).
