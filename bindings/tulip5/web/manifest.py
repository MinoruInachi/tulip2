# What tulip5 freezes into the web build. Mirrors boards/TULIP_P4/
# manifest.py — same environment, same apps — minus what the browser has
# no hardware for: no c_amy module is built for web, so the amy package
# would import but never sound.
include("$(PORT_DIR)/variants/manifest.py")

# the Tulip 5 environment itself: `import tulip` boots it, the host page
# then drives tulip.frame() per animation frame
module("tulip.py", base_path="../../../python")
# the user filesystem (IDBFS here) and the shell that browses it
module("ui.py", base_path="../../../python")
module("taskbar.py", base_path="../../../python")
# an app's picture, in the bar and the launcher. appicon.py is the
# lookup (a user PNG first, then the baked atlas); app_icons.py is
# the atlas, baked by tools/gen_app_icons.py.
module("appicon.py", base_path="../../../python")
module("taskbar_assets.py", base_path="../../../build/gen")
module("app_icons.py", base_path="../../../build/gen")
# the AMY resource allocator. It comes along even with no c_amy here: it
# allocates and drops every send, which is what lets an app that makes a
# noise on device be the same file on web.
module("synth.py", base_path="../../../python")
# AMY's own Python package, so synth.py's `import amy` finds the real
# thing rather than its no-AMY stand-in. There IS a c_amy here now
# (drivers/amy_web.c, on miniaudio's Web Audio backend).
package("amy", base_path="../../../amy")
module("fs.py", base_path="../../../python")
# wifi: no radio in a browser, so supported() is False and every call
# is a no-op -- but tulip.py imports it unconditionally, so it ships.
# midi: no controller in a browser (no c_amy here, so nothing ever
# arrives) — but tulip.py imports it at module scope, so WITHOUT THIS
# the whole web build dies at boot with "no module named 'midi'". It
# did, for several commits, because nothing tests the web build.
module("midi.py", base_path="../../../python")
module("wifi.py", base_path="../../../python")
# ...and the scheduler, which is MOST useful here: generators suspend
# by returning, so this is the one async shape a browser can run.
module("task.py", base_path="../../../python")
# net ships here too so `import net` works, but a browser has no
# sockets: this body is the DEVICE one, and the web build wants a
# js.fetch().then() version behind the same get()/done()/value() API.
module("net.py", base_path="../../../python")
# the clock. A browser owns its own zone, so this is a pass-through
# here — but tulip.py polls it on the tick, and an import it cannot
# resolve is a boot that dies before the canvas draws anything.
module("clock.py", base_path="../../../python")
# an app's own saved settings. The store here is IndexedDB, and appdata
# syncs on every write, so a saved panel survives the tab being closed.
module("appdata.py", base_path="../../../python")
module("pysh.py", base_path="../../../python")
# the editor. NOTE it blocks in its own key loop, which on web means the
# tab stops painting — usable only once that loop is driven by frames.
module("vt.py", base_path="../../../python")
module("edit.py", base_path="../../../python")
module("tulip_pye.py", base_path="../../../python")
module("editor_assets.py", base_path="../../../build/gen")
# ...and the launcher entry point for it: `editor` in the Apps list
module("editor.py", base_path="../../../apps")
# `friend` at the prompt: the code-writing helper, all textgrid
module("friend.py", base_path="../../../apps")

# apps. gamma9001/voices need AMY, which the web build has no driver for;
# fontshow and the surfer demos are all silent, so those come along.
module("fontshow.py", base_path="../../../apps")
# parallax ships here now. It was left out because it carried a stale
# `import repl` branch from surfer's own web arrangement and could not
# import at all in a browser; that went when the web smoke test found
# it. Size was never the reason — the game is 34 KB and its baked
# scenery 87.
module("parallax.py", base_path="../../../apps")
module("parallax_assets.py",
       base_path="../../../surfer/bindings/surfer/examples")
module("space.py", base_path="../../../apps")
module("space_assets.py", base_path="../../../surfer/bindings/surfer/examples")
module("forest.py", base_path="../../../apps")
module("forest_assets.py", base_path="../../../surfer/bindings/surfer/examples")
module("pulse.py", base_path="../../../apps")
module("padtest.py", base_path="../../../apps")
# rally draws its own card faces, so there is no asset module to ship
module("rally.py", base_path="../../../apps")
# solitaire is silent apart from a click, and synth drops that with no AMY
module("prefs.py", base_path="../../../python")
module("settings.py", base_path="../../../apps")
module("solitaire.py", base_path="../../../apps")
module("card_assets.py", base_path="../../../build/gen")
# midicontrol is NOT here: no c_amy is built for the browser, so both of
# its exits (the wire and the echo into midi in) are no-ops and the panel
# would move without ever sending anything. Same call as gamma9001's.
# paint needs no sound, so it ships here too — one contact from the mouse
module("paint.py", base_path="../../../apps")
module("widgets.py", base_path="../../../apps")

# ---- the music apps -------------------------------------------------
#
# These were left out while the web build had no AMY. It has one now
# (drivers/amy_web.c, miniaudio on Web Audio), so they ship: same files,
# same synth.py allocations, same synth numbers as the P4X.
module("gamma9001.py", base_path="../../../apps")
module("gamma_sounds.py", base_path="../../../build/gen")
module("tb303.py", base_path="../../../apps")
module("voices.py", base_path="../../../apps")
module("voices_patches.py", base_path="../../../build/gen")
module("tracker.py", base_path="../../../apps")
module("amyboard.py", base_path="../../../apps")
module("midimon.py", base_path="../../../apps")
module("midicontrol.py", base_path="../../../apps")
# the render tap made visible: scope, waveform, spectrum, spectrogram.
# All four draw procedurally into two images, which is what it is for.
module("audioview.py", base_path="../../../apps")

# NOT the Gamma 9001 drum BANKS. amy/build/drums_bin.c is 17 MB of C
# (3.7 MB of samples) that the device mmaps from a flash partition and
# the desktop links in; here it would land in the wasm every visitor
# downloads, against a 4.5 MB baseline. Without it gamma9001 runs and its
# baked TR-808 kit sounds; only the gamma-bank presets (256+) are silent.
# Worth revisiting as a fetched-on-demand blob, which is what net.py is
# now for.
