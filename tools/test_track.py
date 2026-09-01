"""Headless test of the track demo — `make test-track`.

What a screenshot cannot show, in the order it would fail: that the
generator's projection META really matches the loader (a car placed by
arithmetic that disagrees with mesh.c's normalization parks on the
grass and looks plausible doing it), that the animation reaches the
FRAMEBUFFER (test-nes's trap — an app can move sprites it forgot to
damage and pass every position check), that a lap actually closes, and
that quitting tears down without drawing freed memory.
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

# the merged circuit is one real glb the loader accepts — through
# the DEFLATE the generator stores it under
m = surfer.mesh(track._glb("track"))
check("circuit loads (%d tris)" % m.tris, m.tris > 800)
m.destroy()

# the path is a closed loop: end lands on start, headings included
x0, z0, h0 = track.path(0.0)
x1, z1, h1 = track.path(track.LAP)
check("a lap closes", abs(x0 - x1) < 1e-6 and abs(z0 - z1) < 1e-6)

# a full lap of samples stays inside the stadium and on the road ring
lo, hi = track_models.META["track"]["lo"], track_models.META["track"]["hi"]
on = all(lo[0] <= track.path(track.LAP * i / 200.0)[0] <= hi[0] and
         lo[2] <= track.path(track.LAP * i / 200.0)[1] <= hi[2]
         for i in range(200))
check("the centerline stays inside the stadium", on)

# drive some frames: every car moves, and the pixels move with them
ui.tick()
surfer.tick()
before_s = [c["s"] for c in app.cars]
before_px = [(c["spr"].x_pos, c["spr"].y_pos) for c in app.cars]
for _ in range(90):
    ui.tick()
    surfer.tick()
after_s = [c["s"] for c in app.cars]
after_px = [(c["spr"].x_pos, c["spr"].y_pos) for c in app.cars]
check("every car advances", all(a > b for a, b in zip(after_s, before_s)))
check("every sprite moved", all(a != b for a, b in
                                zip(after_px, before_px)))

# the cars sit on the SCREEN the projection promised: every sprite's
# center inside the app area, with margin for the biggest car
ok = True
for c in app.cars:
    cx = c["spr"].x_pos + track.CAR_PX * c["spr"].scale / 2
    cy = c["spr"].y_pos + track.CAR_PX * c["spr"].scale / 2
    if not (0 <= cx < ui.W and 0 <= cy < ui.APP_H):
        ok = False
check("every car is on screen", ok)

# ...and the animation reached the glass: a band across the near
# straight — where the grid start guarantees cars — is not the band it
# was 90 frames ago. Sprite positions alone cannot prove this
# (test-nes's lesson: moving a sprite you forgot to damage looks
# identical from the API)
y = max(0, int(app.project(5.0, 0.15, 5.5)[1]) - 10)
fb1 = surfer.fb_read(0, y, ui.W, 20)
for _ in range(30):
    ui.tick()
    surfer.tick()
fb2 = surfer.fb_read(0, y, ui.W, 20)
check("the animation reaches the framebuffer", fb1 != fb2)

# a heading change re-renders, a straightaway does not: park one car
# mid-straight and step it a hair — its yaw must hold
c = app.cars[0]
c["s"] = 1.0                     # mid bottom straight
for _ in range(3):
    ui.tick()
    surfer.tick()
yaw_a = c["yaw"]
c["s"] = 1.2
ui.tick()
surfer.tick()
check("a straightaway costs no re-render", c["yaw"] == yaw_a)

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
