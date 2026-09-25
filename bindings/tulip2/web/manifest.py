# What the web build freezes. The Tulip payload — the environment, every
# app, the baked art — is in ONE shared file that the device build
# includes too (bindings/tulip_manifest.py); nothing about the app list
# is decided here any more.
#
# It used to say "Mirrors boards/TULIP_P4/manifest.py" and be a
# hand-kept copy, and the two drifted: atlas and pixie ended up in
# neither, which the desktop cannot detect — `make mac` freezes nothing,
# apps/ is a real directory on sys.path — so they worked on a laptop and
# were simply absent here.
include("$(PORT_DIR)/variants/manifest.py")
include("../../tulip_manifest.py")

# Nothing web-only. The three things the device freezes and this does not
# are main.py (the host page boots tulip here instead) and the two
# benchmarks, which measure a board.
#
# The music apps DO ship, and that old "no c_amy for web" caveat is
# gone: there is one now (drivers/amy_web.c, miniaudio on Web Audio), so
# they run with the same synth.py allocations and the same synth numbers
# as the P4X — which is most of the point of sharing the list.
#
# NOT the Gamma 9001 drum BANKS, though. amy/build/drums_bin.c is 17 MB
# of C (3.7 MB of samples) that the device mmaps from a flash partition
# and the desktop links in; here it would land in the wasm every visitor
# downloads, against a 4.5 MB baseline. Without it gamma9001 runs and its
# baked TR-808 kit sounds; only the gamma-bank presets (256+) are silent.
# That is a C-side link decision rather than a manifest one — worth
# revisiting as a fetched-on-demand blob, which is what net.py is for.
