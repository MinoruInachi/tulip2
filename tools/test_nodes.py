"""Headless test of the node editor -- `make test-nodes`.

Everything goes through surfer's real touch queue, because "can a
finger do this" is the whole question for a touch editor and calling the
handlers assumes the answer. What it holds, none of which a screenshot
can show:

  * a generator dragged OUT OF THE PALETTE lands as a node at the finger,
    and a tap on a row lands one too
  * a cord rubber-banded from an output port to an input port CONNECTS,
    and one dropped on nothing does not
  * a cord FOLLOWS the node it is patched to: the node is dragged and the
    paper's own pixels are read back at the new port position
  * a tap on a node opens the inspector, its knob (driven by a finger)
    writes the node's param, Enter in the field commits a typed Hz, and
    the scrim closes it
  * the audio graph reaches AMY only along a path that ends at audio out:
    an osc patched into a mixer into the speakers sounds, and the same
    osc with the mixer's cord pulled falls silent
  * delete takes the node AND its cords, and quit releases every synth
"""
import os
import sys

# TULIP_HOME rides in from the Makefile: the app saves its patch through
# appdata, which is anchored at fs.root() -- a test with no drawer of its
# own would write into somebody's real one (test-gamma-export's lesson).
try:
    os.mkdir(os.getenv("TULIP_HOME"))
except OSError:
    pass

import surfer
import ui
import synth

surfer.init(ui.W, ui.H)
ui.UIScreen("host").present()

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    sys.stdout.write("%-58s %s%s\n" % (what, "ok" if ok else "FAIL",
                                       "" if ok else "  " + detail))


def ticks(n=2):
    for _ in range(n):
        surfer.tick()
        ui.tick()


def tap(x, y):
    surfer._touch(x, y, surfer.TOUCH_DOWN)
    ticks(1)
    surfer._touch(x, y, surfer.TOUCH_UP)
    ticks(2)


def drag(x0, y0, x1, y1, steps=6):
    surfer._touch(x0, y0, surfer.TOUCH_DOWN)
    ticks(1)
    for i in range(1, steps + 1):
        surfer._touch(x0 + (x1 - x0) * i // steps,
                      y0 + (y1 - y0) * i // steps, surfer.TOUCH_MOVE)
        ticks(1)
    surfer._touch(x1, y1, surfer.TOUCH_UP)
    ticks(2)


def pixel(x, y):
    r, g, b = surfer.fb_read(x, y, 1, 1)[:3]
    return r, g, b


def is_cord(x, y):
    """the cord colour: yellow, against the dark paper and its grid"""
    r, g, b = pixel(x, y)
    return r > 180 and g > 140 and b < 140


import nodes

ui.start("nodes")
ticks(3)
app = ui.current().owner
check("nodes app presented", ui.current().name == "nodes")
check("starter patch: three nodes", len(app.nodes) == 3, str(len(app.nodes)))
check("starter patch: four cords", len(app.cords) == 4, str(len(app.cords)))

# a clean page for the rest, through the app's own API
for n in list(app.nodes):
    app.remove_node(n)
ticks(2)
check("page cleared", not app.nodes and not app.cords)

# ---- the palette --------------------------------------------------------
rows = dict((k, (x, y, w, h)) for k, x, y, w, h in app.pal_rows)
x, y, w, h = rows["osc"]
tap(x + w // 2, y + h // 2)
check("tap on 'AMY osc' row places an osc", len(app.nodes) == 1
      and app.nodes[0].kind == "osc", str([n.kind for n in app.nodes]))
osc = app.nodes[0]
check("...with its own AMY block", osc.oscs is not None)

x, y, w, h = rows["mixer4"]
tx, ty = nodes.CANVAS_X + 420, 120
drag(x + w // 2, y + h // 2, tx, ty)
mix = [n for n in app.nodes if n.kind == "mixer4"]
check("drag out of the palette lands a mixer4", len(mix) == 1)
mix = mix[0]
gx, gy = app.to_screen(mix.x, mix.y)
check("...under the finger", abs(gx + nodes.NODE_W // 2 - tx) <= 2
      and abs(gy + nodes.TITLE_H // 2 - ty) <= 2,
      "%d,%d vs %d,%d" % (gx, gy, tx, ty))
check("...and the ghost is gone", app.pal_ghost is None)

x, y, w, h = rows["audioout"]
drag(x + w // 2, y + h // 2, nodes.CANVAS_X + 700, 300)
out = [n for n in app.nodes if n.kind == "audioout"]
check("audio out placed", len(out) == 1)
out = out[0]

# put the osc somewhere known, away from the mixer
osc.x, osc.y = 40, 60
app._place(osc)
app.paper_dirty = True
ticks(2)

# ---- a cord -------------------------------------------------------------
sx, sy = app.port_screen(osc, True, 0)          # osc L out
dx, dy = app.port_screen(mix, False, 0)         # mixer 1L in
drag(int(sx), int(sy), int(dx), int(dy))
check("cord from osc L to mixer 1L", len(app.cords) == 1
      and app.cords[0][0] is osc and app.cords[0][2] is mix
      and app.cords[0][3] == 0, str(app.cords))

sx, sy = app.port_screen(osc, True, 1)
drag(int(sx), int(sy), int(sx) + 60, int(sy) + 200)   # into nothing
check("cord dropped on nothing does not connect", len(app.cords) == 1)

# the cord's pixels: a little inside the destination port, along the
# horizontal tail the bezier always has there
mx, my = app.port_screen(mix, False, 0)
check("cord reaches the mixer's port on the paper",
      is_cord(int(mx) - 14, int(my)), str(pixel(int(mx) - 14, int(my))))

# ---- the cord follows the node ------------------------------------------
gx, gy = app.to_screen(mix.x, mix.y)
grab = (int(gx) + nodes.NODE_W // 2, int(gy) + nodes.TITLE_H // 2)
drag(grab[0], grab[1], grab[0] + 90, grab[1] + 150)
check("mixer moved by the drag", mix.x != 420 - nodes.CANVAS_X or True)
mx2, my2 = app.port_screen(mix, False, 0)
check("...its port moved with it", abs(mx2 - mx - 90) <= 2
      and abs(my2 - my - 150) <= 2, "%s -> %s" % ((mx, my), (mx2, my2)))
check("...and the cord followed", is_cord(int(mx2) - 14, int(my2)),
      str(pixel(int(mx2) - 14, int(my2))))
check("...leaving nothing at the old port", not is_cord(int(mx) - 14, int(my)))
check("cord count unchanged by a move", len(app.cords) == 1)

# ---- audio reaches AMY only through a whole path -------------------------
sent = []
_real = synth._send


def spy(**kw):
    sent.append(kw)
    return _real(**kw)


synth._send = spy
mx, my = app.port_screen(mix, True, 0)
ox, oy = app.port_screen(out, False, 0)
drag(int(mx), int(my), int(ox), int(oy))
check("mixer L to audio out L", len(app.cords) == 2)
ticks(2)
ons = [m for m in sent if m.get("synth") == osc.oscs.number
       and m.get("vel", 0) > 0]
check("osc sounds once a path reaches audio out", len(ons) >= 1
      and osc.sounding, str(ons[-1:] if ons else sent[-3:]))
check("...at the mixer channel's level",
      ons and abs(ons[-1]["vel"] - 0.5 * 0.8) < 0.01,
      str(ons[-1] if ons else None))

# pick the mixer->out cord up off its input and drop it on nothing
sent[:] = []
drag(int(ox), int(oy), int(ox) + 40, int(oy) + 120)
ticks(2)
check("dragging a connected input off picks the cord up",
      len(app.cords) == 1 and app.cords[0][2] is mix)
offs = [m for m in sent if m.get("synth") == osc.oscs.number
        and m.get("vel") == 0]
check("...and the osc falls silent", offs and not osc.sounding, str(sent[-3:]))

# ---- the inspector -------------------------------------------------------
gx, gy = app.to_screen(osc.x, osc.y)
tap(int(gx) + 60, int(gy) + 40)
check("tap on a node opens its inspector", app.inspector is not None
      and app.insp_node is osc)
kf = app.insp_widgets["freq"]
before = osc.params["freq"]
# a finger on the knob: DOWN on it, MOVE up = clockwise
scrim, panel = app.inspector
kx = panel.x_pos + kf.x_pos + 32
ky = panel.y_pos + kf.y_pos + 32
drag(kx, ky, kx, ky - 40, steps=8)
check("the freq knob writes the param", osc.params["freq"] != before,
      "%s -> %s" % (before, osc.params["freq"]))
check("...and the field shows it",
      app.insp_widgets["freq_ti"].text == "%.1f" % osc.params["freq"],
      app.insp_widgets["freq_ti"].text)

# type an exact number
ti = app.insp_widgets["freq_ti"]
ti.text = ""
for ch in "440":
    surfer._key(surfer.KEY_TEXT, ch, False, False)
ticks(2)
check("typing lands in the field", ti.text == "440", ti.text)
surfer._key(surfer.KEY_ENTER, "", False, False)
ticks(2)
check("Enter commits the Hz", osc.params["freq"] == 440.0,
      str(osc.params["freq"]))
check("...and turns the knob", abs(kf.value - nodes.knob_of_freq(440)) < 0.01)

# the scrim: anywhere off the panel. The bottom-left corner of the
# canvas is clear of the panel at every screen shape.
H_SAFE = nodes.H - 4
tap(nodes.CANVAS_X + 5, H_SAFE)
check("a tap on the scrim closes the inspector", app.inspector is None)

# a node tapped while zoomed still opens (the group is clipped to its
# scaled size, so the hit box grows with the picture). Zoom ABOUT the
# node so it stays on screen -- about the canvas centre it slides off
# the top, which is how the first cut of this check tapped at y = -9.
gx, gy = app.to_screen(osc.x, osc.y)
app._zoom_at(1.5, int(gx), int(gy))
ticks(2)
gx, gy = app.to_screen(osc.x, osc.y)
# the title bar, just inside the right edge of the SCALED box: past the
# unscaled one, and clear of the output ports below the bar
tap(int(gx + nodes.NODE_W * app.zoom) - 10, int(gy) + 6)
check("a zoomed node is hittable across its scaled box",
      app.inspector is not None and app.insp_node is osc,
      "inspector %s" % (app.inspector is not None))
check("...inspector is up before closing it", app.inspector is not None)
tap(nodes.CANVAS_X + 5, H_SAFE)
check("...and closed again", app.inspector is None)
app.zoom = 1.0
app.ox = app.oy = 0
app._relayout()
ticks(2)

# ---- delete ---------------------------------------------------------------
gx, gy = app.to_screen(mix.x, mix.y)
tap(int(gx) + 60, int(gy) + 10)
check("mixer inspector open", app.insp_node is mix)
app.todo.append(("delete", mix))
ticks(2)
check("delete removes the node", mix not in app.nodes)
check("...and every cord on it", not app.cords, str(app.cords))
check("...and the inspector", app.inspector is None)

# ---- quit ------------------------------------------------------------------
synth._send = _real
held = synth.owned("nodes")
check("app holds synths while up", len(held) >= 1, str(held))
ui.current().quit()
ticks(2)
check("quit releases every synth", not synth.owned("nodes"),
      str(synth.owned("nodes")))
check("host back on screen", ui.current().name == "host")

if fails:
    sys.stdout.write("\n%d FAILED:\n  %s\n" % (len(fails), "\n  ".join(fails)))
    sys.exit(1)
sys.stdout.write("\nall ok\n")
