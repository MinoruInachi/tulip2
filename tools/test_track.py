"""Headless test of the track demo — `make test-track`.

What a screenshot cannot show, in the order it would fail: that every
track's centerline is ON the road its own mask drew (the ribbon and
the mask are the same points through two transforms, and a car placed
by arithmetic the mask disagrees with parks on the lawn and looks
plausible doing it), that the animation reaches the FRAMEBUFFER
(test-nes's trap — an app can move sprites it forgot to damage and
pass every position check), that a lap closes, that the track button
rebakes, and that quitting tears down without drawing freed memory.
"""
import sys
import time

import surfer

import ui

surfer.init(ui.W, ui.H)

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append(what)
    print("%-58s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


import track  # noqa: E402  boots the app: import runs the module
import track_models  # noqa: E402

scr = ui.current()
check("track presents", scr is not None and scr.name == "track")
app = scr.owner                 # the App behind the UIScreen

# the dressing is real glb the loader accepts — through the DEFLATE
# the generator stores it under
for name in ("treeLarge", "flagCheckers"):
    m = surfer.mesh(track._glb(name))
    check("%s loads (%d tris)" % (name, m.tris), m.tris > 0)
    m.destroy()

# every track: a closed lap, inside the lawn, and its own mask says
# the whole centerline is tarmac (the ribbon and the mask cannot
# disagree, since they are one point list — but the mask's resolution
# and the fill's edges could)
for k, (name, way) in enumerate(track.TRACKS):
    app.set_track(k)
    x0, z0, h0 = app.path(0.0)
    x1, z1, h1 = app.path(app.lap)
    closes = abs(x0 - x1) < 1e-6 and abs(z0 - z1) < 1e-6
    inside = on = True
    for i in range(240):
        x, z, _h = app.path(app.lap * i / 240.0)
        if not (0 <= x <= track.GW and 0 <= z <= track.GD):
            inside = False
        if not app.on_road(x, z):
            on = False
    check("track %s: lap closes, stays on the lawn, centerline is road"
          % name, closes and inside and on,
          "closes %s inside %s on %s" % (closes, inside, on))
app.set_track(0)

# the dressing is sprites, not bake: every tree's base is on the lawn,
# and one stands nearer the viewer than the grid, so a car at the
# line sorts BEHIND it (the order is what puts a car behind a trunk)
trees = app.props[:-1]
check("trees stand on the lawn",
      len(trees) > 3 and not any(app.on_road(t["x"], t["z"])
                                 for t in trees))

# the cars are the size the stadium build drew them
check("a car is CAR_LEN_PX long at pw 1",
      abs(app.cl * app.px_cell - track.CAR_LEN_PX) < 0.01)

# drive some frames: the AI cars move on their own, the player sits
# on the grid until told otherwise
ui.tick()
surfer.tick()
ai = [c for c in app.cars if c is not app.player]
before_s = [c["s"] for c in ai]
before_px = [(c["spr"].x_pos, c["spr"].y_pos) for c in ai]
px0 = (app.player["x"], app.player["zw"])
for _ in range(90):
    ui.tick()
    surfer.tick()
after_s = [c["s"] for c in ai]
after_px = [(c["spr"].x_pos, c["spr"].y_pos) for c in ai]
check("every AI car advances", all(a > b for a, b in
                                   zip(after_s, before_s)))
check("every AI sprite moved", all(a != b for a, b in
                                   zip(after_px, before_px)))
check("the player waits for the pad",
      app.player["vp"] == 0.0 and
      (app.player["x"], app.player["zw"]) == px0)

# ---- the pad drives the red car, through the same feed a gamepad
# writes (test_edit's set_dpad, the web vpad's set_buttons)
pad = surfer.pad(0)
pad.set_buttons(surfer.BTN_A)
for _ in range(60):
    ui.tick()
    surfer.tick()
v_gas = app.player["vp"]
check("A accelerates", v_gas > 0.05, str(v_gas))
check("...and the car moved", (app.player["x"], app.player["zw"]) != px0)
hd0 = app.player["hd"]
pad.set_dpad(surfer.DPAD_RIGHT)
for _ in range(40):
    ui.tick()
    surfer.tick()
check("steering turns the car", app.player["hd"] > hd0,
      "%.3f -> %.3f" % (hd0, app.player["hd"]))
pad.set_dpad(0)
pad.set_buttons(surfer.BTN_B)
v_before = app.player["vp"]
for _ in range(40):
    ui.tick()
    surfer.tick()
check("B slows it", app.player["vp"] < v_before,
      "%.2f -> %.2f" % (v_before, app.player["vp"]))
pad.set_buttons(0)

# the lawn is slower than the road: same throttle time from rest,
# measured on each surface. The road point is the start line; the
# lawn point is found by asking the mask, since every track keeps its
# grass somewhere different
rx, rz, rh = app.path(0.6)
gx = gz = None
for iz in range(2, 16):
    for ix in range(2, 20):
        x, z = ix * 0.5, iz * 0.5
        if not any(app.on_road(x + dx, z + dz)
                   for dx in (-0.6, 0.0, 0.6) for dz in (-0.6, 0.0, 0.6)):
            gx, gz = x, z
            break
    if gx is not None:
        break
check("the mask has lawn on it", gx is not None)


def _run(x, z, hd):
    app.player["x"], app.player["zw"] = x, z
    app.player["hd"] = hd
    app.player["vp"] = app.player["vl"] = 0.0
    pad.set_buttons(surfer.BTN_A)
    for _ in range(50):
        ui.tick()
        surfer.tick()
    pad.set_buttons(0)
    return app.player["vp"]


v_road = _run(rx, rz, rh)
v_grass = _run(gx, gz, rh)
check("the lawn is slower than the road", 0 < v_grass < v_road,
      "%.2f vs %.2f" % (v_grass, v_road))

# the cars sit on the SCREEN the projection promised: every sprite's
# center inside the app area
ok = True
for c in app.cars:
    cx = c["spr"].x_pos + track.CAR_PX * c["spr"].scale / 2
    cy = c["spr"].y_pos + track.CAR_PX * c["spr"].scale / 2
    if not (0 <= cx < ui.W and 0 <= cy < ui.APP_H):
        ok = False
check("every car is on screen", ok)

# ...and the animation reached the glass: a band across the start
# straight — where the grid start guarantees cars — is not the band it
# was 90 frames ago. Sprite positions alone cannot prove this
# (test-nes's lesson: moving a sprite you forgot to damage looks
# identical from the API)
app.set_track(0)
sx, sz, _h = app.path(app.lap - 0.5)
y = max(0, int(app.project(sx, 0.15, sz)[1]) - 10)
fb1 = surfer.fb_read(0, y, ui.W, 20)
for _ in range(30):
    ui.tick()
    surfer.tick()
fb2 = surfer.fb_read(0, y, ui.W, 20)
check("the animation reaches the framebuffer", fb1 != fb2)

# a heading change re-renders, a straightaway does not: find a
# stretch where the heading holds, park a car there and step it
c = app.cars[1]
flat = None
for i in range(0, app.n - 6):
    if abs(app.hs[i + 5] - app.hs[i]) < 0.004:
        flat = i * track.DS
        break
check("track 1 has a straight", flat is not None)
c["s"] = flat
for _ in range(3):
    ui.tick()
    surfer.tick()
yaw_a = c["yaw"]
c["s"] = flat + 0.2
ui.tick()
surfer.tick()
check("a straightaway costs no re-render", c["yaw"] == yaw_a)

# the track button: a tap on it (through surfer's own touch queue)
# rebakes the background and puts the field back on the grid
fb1 = surfer.fb_read(0, ui.APP_H // 2, ui.W, 4)
bx = ui.W - ui.px(150) - 8 + 20
by = 6 + 10
surfer._touch(bx, by, surfer.TOUCH_DOWN, 0)
surfer.tick()
surfer._touch(bx, by, surfer.TOUCH_UP, 0)
ui.tick()
surfer.tick()
check("the button steps to track 2", app.track == 1)
fb2 = surfer.fb_read(0, ui.APP_H // 2, ui.W, 4)
check("...and the road was redrawn", fb1 != fb2)
surfer._key(surfer.KEY_TEXT, "t", False, False)
ui.tick()
surfer.tick()
check("t steps to track 3", app.track == 2)

# quit: everything torn down, nothing left running
scr.quit()
ui.tick()
surfer.tick()
check("quit leaves no app", not ui.apps())

print()
if fails:
    print("test-track FAILED:", ", ".join(fails))
    sys.exit(1)
print("test-track: all good")
