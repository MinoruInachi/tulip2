"""Headless test of `pixie`'s viewer — `make test-pixie`.

What a screenshot of a picture editor cannot tell you is whether the
picture is in the RIGHT PLACE, so most of this reads the grid box's own
canvas back and asks which source pixel landed in a given cell. That is
the one thing the whole app is for, and it is wrong in a way that still
looks plausible: an off-by-one in the pan arithmetic draws a perfectly
convincing grid of the wrong pixels.

Everything here was wrong at some point while writing it:

  * the two draw paths agreeing. Under BAKE_CELL the grid is a scaled
    sprite and at or above it it is baked per pixel, and the pan/zoom
    arithmetic is written twice — once as a sprite offset and once as a
    fill position. A test that only drove one of them would pass with
    the other showing a different part of the picture.
  * exactly ONE of the two being visible. `hidden` is write-only on a
    surfer node, so nothing can read back which is up; if the switch
    ever leaves both showing, the stale one draws over the live one.
  * the zoom snapping to whole pixels and staying inside its two
    stops — a cell you cannot hit at one end and a resampled picture at
    the other.
  * a pinch keeping the pixel under the fingers still. Getting this
    wrong does not look broken, it looks *slippery*, which is much
    harder to report than a bug.
  * a contact that STARTS outside the box never panning it. The
    launcher's steal rule in another shape: a drag beginning on the task
    bar or on the native pane belongs to whatever is under it.
  * the clamp. An image smaller than the box is CENTRED, and one bigger
    cannot be dragged past its own edge — both easy to get half-right,
    and "the picture flew away" is the result.

Prints OK or FAIL and exits non-zero on failure.
"""
import os
import sys

import surfer

import ui

surfer.init(ui.W, ui.H)
ui.UIScreen("host").present()

DRAWER = "/tmp/tulip_pixie_test"


def _wipe(d):
    """A FRESH DRAWER EVERY RUN, and it was not one.

    Every fixture this file writes stayed there for the next run, so
    the Files dialog's listing depended on how many times the test had
    been run before — and the row a tap lands on with it. It survived
    only because nothing had pushed the listing past the window the
    picker draws; adding ONE more fixture did, and `ship.png` scrolled
    off the bottom. What that looks like from the outside is four
    unrelated failures in the dialog's own checks, on a change that
    never went near it.

    MicroPython has no `os.walk` and `remove` refuses a directory, so
    the failure IS the recursion.
    """
    try:
        names = os.listdir(d)
    except OSError:
        return
    for n in names:
        p = d + "/" + n
        try:
            os.remove(p)
        except OSError:
            _wipe(p)
            try:
                os.rmdir(p)
            except OSError:
                pass


try:
    os.mkdir(DRAWER)
except OSError:
    pass
_wipe(DRAWER)
# A real PNG on disk, so the Files half opens something surfer decoded
# rather than something this test built.
SRC = "assets/kenney/playerShip1_blue.png"
with open(SRC, "rb") as f:
    png = f.read()
with open(DRAWER + "/ship.png", "wb") as f:
    f.write(png)
with open(DRAWER + "/notes.txt", "w") as f:
    f.write("not a picture\n")
os.chdir(DRAWER)

import pixie                                                    # noqa: E402

app = [s for s in ui.apps() if s.name == "pixie"][0].owner
# Edit is the DEFAULT tab now, where a one-finger drag is a brush —
# everything below up to the Edit section was written against the
# Animation tab's pan-and-strip behaviour, so stand there first.
app.tabs.value = 1

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append(what)
    print("%-58s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + str(detail)))


def canvas_px(x, y):
    """What the grid box actually shows at one screen pixel."""
    mv = memoryview(app.canvas)
    o = y * app.canvas.stride + x * 2
    return mv[o] | (mv[o + 1] << 8)


def src_px(x, y):
    mv = memoryview(app.flat)
    o = y * app.flat.stride + x * 2
    return mv[o] | (mv[o + 1] << 8)


# ---------------------------------------------------------------- a known image
# Built rather than loaded, so every pixel has a colour nothing else in
# the machine has and "which pixel is this" has one answer.
IW, IH = 8, 6
known = surfer.image_new(IW, IH)
COLS = []
for y in range(IH):
    for x in range(IW):
        c = surfer.rgb(16 + x * 28, 16 + y * 36, 200 - x * 8)
        COLS.append(c)
        known.fill(c, x, y, 1, 1)
app.adopt(known, "known")

check("an 8x6 opens at the biggest cell there is",
      app.cell == pixie.MAX_CELL, app.cell)
check("...which is a cell you can hit (>= 6.9 mm on the panel)",
      pixie.MAX_CELL * 0.1503 >= 6.9, pixie.MAX_CELL)
check("a picture smaller than the box is CENTRED",
      abs(app.vx - (IW - pixie.BOX_W / app.cell) / 2.0) < 1e-6
      and abs(app.vy - (IH - pixie.BOX_H / app.cell) / 2.0) < 1e-6,
      (app.vx, app.vy))

app.render()
check("a big cell takes the BAKED path", app.mode == "bake", app.mode)


def bake_ok(tag):
    """Every source pixel, found where the pan arithmetic says it is."""
    cell = app.cell
    ox = int(-app.vx * cell)
    oy = int(-app.vy * cell)
    bad = []
    for sy in range(IH):
        for sx in range(IW):
            cx = ox + sx * cell + cell // 2
            cy = oy + sy * cell + cell // 2
            if not (0 <= cx < pixie.BOX_W and 0 <= cy < pixie.BOX_H):
                continue
            got = canvas_px(cx, cy)
            want = src_px(sx, sy)
            if got != want:
                bad.append((sx, sy, hex(got), hex(want)))
    check("%s: every visible pixel is in its own cell" % tag, not bad,
          bad[:3])


bake_ok("baked, centred")

# The grid itself: a cell is drawn a pixel short of its pitch, so the
# paper between two cells is what you see as a line.
cell = app.cell
ox, oy = int(-app.vx * cell), int(-app.vy * cell)
check("the gap between cells is the grid line",
      canvas_px(ox + cell - 1, oy + cell // 2) == pixie.C_GRID,
      hex(canvas_px(ox + cell - 1, oy + cell // 2)))
check("outside the picture is void, not paper",
      canvas_px(2, 2) == pixie.C_VOID, hex(canvas_px(2, 2)))

# ---------------------------------------------------------------- the two paths
app.zoom_to(4, pixie.BOX_X + pixie.BOX_W // 2, pixie.BOX_Y + pixie.BOX_H // 2)
app.render()
check("a small cell takes the SCALED path", app.mode == "scale", app.mode)
check("...and the sprite carries the zoom", app.zsp.scale == 4.0,
      app.zsp.scale)
# EXACTLY ONE of the two may be showing, and `hidden` is write-only —
# so the app says which it drew, the way taskbar.layout() does.
check("...and only that one is showing", app.shown == ("scale",), app.shown)

# THE TWO PATHS HAVE TO AGREE, and they are two separate pieces of
# arithmetic — a sprite offset in one and a fill position in the other.
# Read the FRAMEBUFFER, because that is the only place the scaled path
# ever puts a pixel: there is no canvas of ours to inspect.
surfer.tick()


def fb_px(x, y):
    b = surfer.fb_read(x, y, 1, 1)
    return b[0], b[1], b[2]


def as888(c):
    return (((c >> 11) & 31) << 3, ((c >> 5) & 63) << 2, (c & 31) << 3)


cell = app.cell
ox, oy = int(-app.vx * cell), int(-app.vy * cell)
bad = []
for sy in range(IH):
    for sx in range(IW):
        cx = pixie.BOX_X + ox + sx * cell + cell // 2
        cy = pixie.BOX_Y + oy + sy * cell + cell // 2
        got, want = fb_px(cx, cy), as888(src_px(sx, sy))
        if max(abs(got[i] - want[i]) for i in range(3)) > 8:
            bad.append((sx, sy, got, want))
check("scaled: the same pixels land in the same places", not bad, bad[:3])

app.zoom_to(pixie.BAKE_CELL, pixie.BOX_X, pixie.BOX_Y)
app.render()
check("crossing the threshold goes back to baking", app.mode == "bake",
      app.mode)
check("...and the scaled sprite stops showing", app.shown == ("bake",),
      app.shown)
surfer.tick()
cell = app.cell
ox, oy = int(-app.vx * cell), int(-app.vy * cell)
cx = pixie.BOX_X + ox + cell // 2
cy = pixie.BOX_Y + oy + cell // 2
if 0 <= ox < pixie.BOX_W and 0 <= oy < pixie.BOX_H:
    got, want = fb_px(cx, cy), as888(src_px(0, 0))
    check("baked: and it reaches the framebuffer too",
          max(abs(got[i] - want[i]) for i in range(3)) <= 8, (got, want))

# ---------------------------------------------------------------- the marker
# The rectangle on the native pane says what the grid is looking at, and
# the window is BIGGER than the picture whenever the picture fits — so an
# unclamped box slides off up and to the left and leaves two stray lines
# in the corner of the pane instead.
def pane_px(x, y):
    mv = memoryview(app.pane)
    o = y * app.pane.stride + x * 2
    return mv[o] | (mv[o + 1] << 8)


app.zoom_to(1, pixie.BOX_X, pixie.BOX_Y)
app.render()
px = (pixie.NAT_W - IW) // 2
py = (pixie.NAT_H - IH) // 2
check("with all of it visible the marker frames the PICTURE",
      pane_px(px, py) == pixie.C_MARK
      and pane_px(px + IW - 1, py + IH - 1) == pixie.C_MARK,
      (hex(pane_px(px, py)), hex(pane_px(px + IW - 1, py + IH - 1))))
check("...and nothing is drawn in the corner of the pane",
      pane_px(1, 1) == pixie.C_PANE, hex(pane_px(1, 1)))

# ---------------------------------------------------------------- the stops
app.zoom_to(999, pixie.BOX_X, pixie.BOX_Y)
check("zoom stops at a touchable cell", app.cell == pixie.MAX_CELL, app.cell)
app.zoom_to(-99, pixie.BOX_X, pixie.BOX_Y)
check("zoom stops at native resolution", app.cell == pixie.MIN_CELL, app.cell)
app.zoom = 3.4
app.recell()
check("a cell is a WHOLE number of pixels", app.cell == 3, app.cell)

# ---------------------------------------------------------------- a big picture
big = surfer.image_new(400, 300)
for y in range(0, 300, 4):
    big.fill(surfer.rgb(y % 256, 40, 200 - y // 2), 0, y, 400, 4)
app.adopt(big, "big")
check("a picture bigger than the box opens at native",
      app.cell == 1, app.cell)

app.zoom_to(20, pixie.BOX_X + 100, pixie.BOX_Y + 100)
app.pan(-10000, -10000)
check("it cannot be dragged past its right edge",
      abs(app.vx - (400 - pixie.BOX_W / app.cell)) < 1e-6, app.vx)
check("...or past its bottom",
      abs(app.vy - (300 - pixie.BOX_H / app.cell)) < 1e-6, app.vy)
app.pan(10000, 10000)
check("...or past its left edge", app.vx == 0.0, app.vx)
check("...or past its top", app.vy == 0.0, app.vy)

app.vx, app.vy = 40.0, 30.0
app.render()
IW, IH = 400, 300


def bake_window(tag):
    cell = app.cell
    ox, oy = int(-app.vx * cell), int(-app.vy * cell)
    bad = []
    for sy in range(int(app.vy), min(IH, int(app.vy) + 6)):
        for sx in range(int(app.vx), min(IW, int(app.vx) + 6)):
            cx, cy = ox + sx * cell + cell // 2, oy + sy * cell + cell // 2
            if not (0 <= cx < pixie.BOX_W and 0 <= cy < pixie.BOX_H):
                continue
            if canvas_px(cx, cy) != src_px(sx, sy):
                bad.append((sx, sy))
    check("%s: a panned window shows the panned pixels" % tag, not bad,
          bad[:3])


bake_window("baked, panned")

# ---------------------------------------------------------------- gestures
def touch(pts):
    app.gestures(pts)


CX = pixie.BOX_X + pixie.BOX_W // 2
CY = pixie.BOX_Y + pixie.BOX_H // 2

app.own = []
app.skip = []
app.g1 = app.g2 = None
app.zoom_to(8, CX, CY)
app.vx, app.vy = 50.0, 40.0
before = (app.vx, app.vy)
touch([(1, CX, CY)])
touch([(1, CX - 80, CY - 40)])
check("one finger pans, and the picture follows it",
      abs(app.vx - (before[0] + 80.0 / app.cell)) < 1e-6
      and abs(app.vy - (before[1] + 40.0 / app.cell)) < 1e-6,
      (app.vx, app.vy, before))
touch([])

# A contact whose FIRST sample is outside the box is not ours, however
# far it later slides in — the drag belongs to whatever it started on.
app.vx, app.vy = 50.0, 40.0
before = (app.vx, app.vy)
touch([(2, 10, 10)])
touch([(2, CX, CY)])
check("a drag that started outside the box never pans it",
      (app.vx, app.vy) == before, (app.vx, app.vy))
touch([])

# THE PINCH INVARIANT: whatever source pixel is under the middle of the
# two fingers stays under it. Getting this wrong reads as slippery
# rather than as broken.
app.zoom_to(4, CX, CY)
app.vx, app.vy = 60.0, 50.0
pinned = (app.vx + (CX - pixie.BOX_X) / app.cell,
          app.vy + (CY - pixie.BOX_Y) / app.cell)
touch([(3, CX - 50, CY), (4, CX + 50, CY)])
z0 = app.zoom
touch([(3, CX - 150, CY), (4, CX + 150, CY)])
now = (app.vx + (CX - pixie.BOX_X) / app.cell,
       app.vy + (CY - pixie.BOX_Y) / app.cell)
check("spreading two fingers zooms in", app.zoom > z0, (z0, app.zoom))
check("...by the RATIO of the spread", abs(app.zoom - z0 * 3.0) < 0.01,
      (z0, app.zoom))
# One source pixel of slack: the cell is snapped to a whole number, so
# the anchor can only be held to the nearest cell.
check("...and the pixel under the fingers stays under them",
      abs(now[0] - pinned[0]) < 1.5 and abs(now[1] - pinned[1]) < 1.5,
      (pinned, now))
touch([])
check("letting go drops both anchors", app.g1 is None and app.g2 is None)

# ------------------------------------------------------- the desktop way in
# THE ONLY WAY IN ON A LAPTOP, so it is worth a test through the real
# dispatch rather than by calling the methods. surfer feeds `touches()`
# from DIRECT touch devices only — a mac trackpad is INDIRECT_ABSOLUTE
# and is deliberately a mouse and a wheel there, nothing else — so a
# pinch cannot arrive on the desktop at all and these two are it.
app.zoom_to(6, CX, CY)
was = app.cell
_zi = app.zoom_ctl["+"]
surfer._touch(_zi[0] + _zi[2] // 2, _zi[1] + _zi[3] // 2, surfer.TOUCH_DOWN)
surfer._touch(_zi[0] + _zi[2] // 2, _zi[1] + _zi[3] // 2, surfer.TOUCH_UP)
surfer.tick()
check("the floating + zooms in", app.cell == was + 1, (was, app.cell))
_zo = app.zoom_ctl["-"]
surfer._touch(_zo[0] + _zo[2] // 2, _zo[1] + _zo[3] // 2, surfer.TOUCH_DOWN)
surfer._touch(_zo[0] + _zo[2] // 2, _zo[1] + _zo[3] // 2, surfer.TOUCH_UP)
surfer.tick()
check("...and the floating - zooms out", app.cell == was, (was, app.cell))

surfer._key(surfer.KEY_TEXT, "+", False)
app.frame()
check("the + key does too", app.cell == was + 1, app.cell)

# THE WHEEL IS THE LAPTOP'S PINCH, so it gets the same scrutiny: it has
# to zoom, to zoom the RIGHT WAY, to hold the pixel under the pointer,
# and to ignore a scroll that is not over the box.
app.zoom_to(8, CX, CY)
app.vx, app.vy = 30.0, 20.0
pinned = (app.vx + (CX - pixie.BOX_X) / app.cell,
          app.vy + (CY - pixie.BOX_Y) / app.cell)
surfer._wheel(CX, CY, 0, -40)
app.frame()
check("a wheel over the box zooms in", app.cell == 9, app.cell)
now = (app.vx + (CX - pixie.BOX_X) / app.cell,
       app.vy + (CY - pixie.BOX_Y) / app.cell)
check("...about the pointer, not the middle",
      abs(now[0] - pinned[0]) < 1.5 and abs(now[1] - pinned[1]) < 1.5,
      (pinned, now))
surfer._wheel(CX, CY, 0, 40)
app.frame()
check("...and the other way zooms out", app.cell == 8, app.cell)
was_cell = app.cell
surfer._wheel(100, 300, 0, -40)          # over the NATIVE pane
app.frame()
check("a wheel outside the box is not ours", app.cell == was_cell, app.cell)

# While the dialog is up the wheel is never the picture's, whoever ate
# it. (That a SCROLLABLE list eats it before the app sees it at all is
# surfer's half, and test_wheel_queue in tests/test_scroll.c is where it
# is checked — this folder has four files in a ten-row list and so has
# nothing to scroll, which is exactly why this check cannot prove it.)
app.ask_files()
was_cell = app.cell
_px, _py, _pw, _ph, _vx, _vy, _rh = ui.pick_layout()
surfer._wheel(_px + 100, _py + 100, 0, -40)
app.frame()
check("with Files up, a wheel never zooms the picture",
      app.cell == was_cell, app.cell)
ui.dismiss_pick()
surfer._key(surfer.KEY_TEXT, "m", False)
app.frame()
check("m is the biggest cell", app.cell == pixie.MAX_CELL, app.cell)
surfer._key(surfer.KEY_TEXT, "0", False)
app.frame()
check("0 is native resolution", app.cell == pixie.MIN_CELL, app.cell)

def tap(x, y):
    """A tap through the REAL dispatch, then the frame that acts on it —
    ui.pick's callbacks run from pick_tick(), not from the handler."""
    surfer._touch(x, y, surfer.TOUCH_DOWN)
    surfer._touch(x, y, surfer.TOUCH_UP)
    surfer.tick()
    ui.tick()
    app.frame()


def tap_cels():
    """Cels lives on the Animation page now, so its rect is reported."""
    r = app.anim_ctl["cels"]
    tap(r[0] + r[2] // 2, r[1] + r[3] // 2)


# ---------------------------------------------------------------- Files
# The dialog is ui.pick now — its mechanics are covered once, in
# make test-pick. What is pixie's is the FILTER and what OK does with
# the answer.
app.ask_files()
_names = [r[0] for r in ui.pick_rows()]
check("Files lists what is in the drawer",
      "ship.png" in _names and "notes.txt" in _names, _names)
check("...and only the picture can be chosen",
      [r[2] for r in ui.pick_rows() if r[0] == "ship.png"] == [True] and
      [r[2] for r in ui.pick_rows() if r[0] == "notes.txt"] == [False],
      _names)
check("...which is is_image's rule",
      pixie.is_image("ship.png") and not pixie.is_image("notes.txt"))

# OK ASKS; the callback runs from pick_tick a frame later, never from
# inside the touch dispatch that would be walking the tree it frees.
_i = _names.index("ship.png")
_px, _py, _pw, _ph, _vx, _vy, _rh = ui.pick_layout()
tap(_vx + 60, _vy + _i * _rh + _rh // 2)
check("a tap chooses without opening", app.name != "ship.png", app.name)
tap(_px + _pw - 84, _py + _ph - 31)
check("...and OK opens it", app.name == "ship.png", app.name)
check("a decoded PNG is 99x75 and both views have it",
      app.flat is not None and (app.flat.w, app.flat.h) == (99, 75),
      app.flat and (app.flat.w, app.flat.h))
check("what was opened is remembered for next time",
      (app.ui.load_data({}) or {}).get("file", "").endswith("ship.png"),
      app.ui.load_data({}))

# A transparent PNG reads as the checkerboard, at every zoom, because
# the picture is flattened over one at load.
corner = src_px(0, 0)
check("transparency is flattened to checks, not to black",
      corner in (pixie.C_CHK_A, pixie.C_CHK_B), hex(corner))

# ------------------------------------------------------- animated assets
# An animated asset is one PNG with the cels side by side; pixie edits
# ONE of them at a time and saves the strip back as one file.
import anim                                                    # noqa: E402

FW, FH, NF = 12, 9, 3
art = surfer.image_new(FW * NF, FH, 1)
CEL = []
for i in range(NF):
    c = surfer.rgb(30 + i * 70, 120, 210 - i * 60)
    CEL.append(c)
    art.fill(c, i * FW, 0, FW, FH)
strip_png = anim.tag(surfer.write_png(art), {"frames": NF, "fps": 8,
                                             "anchor": "bottom"})
art.destroy()
with open(DRAWER + "/walk.png", "wb") as f:
    f.write(strip_png)

app.open_file(DRAWER + "/walk.png")
check("an animated asset opens as N cels, not one wide picture",
      app.frames == NF and app.fw == FW and app.fh == FH,
      (app.frames, app.fw, app.fh))
check("...and it keeps the file's own numbers",
      app.meta.get("fps") == 8 and app.meta.get("anchor") == "bottom",
      app.meta)
check("...starting on the first", app.cel == 0)
check("the strip shows its two-cel window",
      len(app.strip_shown) == 2, app.strip_shown)

# THE GRID SHOWS ONE CEL, and which one is the whole point.
app.zoom_to(pixie.MAX_CELL, pixie.BOX_X, pixie.BOX_Y)
bad = []
for i in range(NF):
    app.goto(i)
    app.render()
    cell = app.cell
    ox, oy = int(-app.vx * cell), int(-app.vy * cell)
    cx, cy = ox + cell // 2, oy + cell // 2
    if 0 <= cx < pixie.BOX_W and 0 <= cy < pixie.BOX_H:
        if canvas_px(cx, cy) != CEL[i]:
            bad.append((i, hex(canvas_px(cx, cy)), hex(CEL[i])))
check("stepping a cel shows THAT cel in the grid", not bad, bad)

# ...and you cannot pan out of it into its neighbour. At this zoom the
# cel FITS the (wider) box, so the clamp's promise is the centred one;
# the dragged-past-the-edge half lives in the big-picture section.
app.goto(0)
app.pan(-100000, 0)
check("a cel that fits stays CENTRED however hard you drag",
      abs(app.vx - (app.fw - pixie.BOX_W / app.cell) / 2.0) < 1e-6,
      app.vx)

# A NEW CEL IS A COPY, and it lands NEXT to the one it came from —
# and EVERY OTHER CEL KEEPS ITS OWN PICTURE, which is the check the
# first version of this test did not make: _copy_cel blitted the whole
# strip at an offset and blit COMPOSITES, so duplicating a cel shifted
# its neighbours and layered each frame's ink over the next — reported
# as "copy the 10th frame and every frame wears it".


def cels_now():
    """The colour at the centre of every cel, straight off the flat."""
    return [src_px(k * app.fw + app.fw // 2, app.fh // 2)
            for k in range(app.frames)]


app.goto(1)
app.dup_frame()
check("dup adds a cel", app.frames == NF + 1, app.frames)
check("...and lands you on the copy, next to its original", app.cel == 2)
check("...which is marked unsaved", app.dirty_doc)
check("...and the WHOLE strip is right, not just the copy",
      cels_now() == [CEL[0], CEL[1], CEL[1], CEL[2]],
      [hex(c) for c in cels_now()])

# Douglas's case: copy the LAST cel. The old arithmetic shifted every
# frame and this is where it showed first.
app.goto(app.frames - 1)
app.dup_frame()
check("copying the LAST cel appends one copy, disturbing nothing",
      cels_now() == [CEL[0], CEL[1], CEL[1], CEL[2], CEL[2]],
      [hex(c) for c in cels_now()])
app.del_frame()
check("...and deleting it puts the strip back",
      cels_now() == [CEL[0], CEL[1], CEL[1], CEL[2]],
      [hex(c) for c in cels_now()])

# SAVE writes ONE file, tagged, with the ART and not the checkerboard.
app.save()
check("save clears the unsaved mark", not app.dirty_doc)
with open(DRAWER + "/walk.png", "rb") as f:
    saved = f.read()
si = anim.info(saved)
check("what was written is still one animated PNG", si is not None)
check("...with the new frame count", si and si["frames"] == NF + 1,
      si and si["frames"])
check("...and the cel size unchanged",
      si and si["fw"] == FW and si["fh"] == FH, si and (si["fw"], si["fh"]))
check("...keeping the fps it was opened with", si and si["fps"] == 8,
      si and si["fps"])
# The saved art must be the ARGB document, never the flattened view --
# saving the view would bake the transparency checkerboard into the file.
chk = surfer.image(saved)
check("...and it is the art, not the checkerboard",
      chk.w == FW * (NF + 1) and chk.format == 1, (chk.w, chk.format))
chk.destroy()

app.open_file(DRAWER + "/walk.png")
check("re-opening it round-trips", app.frames == NF + 1 and app.fw == FW,
      (app.frames, app.fw))

# delete — and the survivors keep their own pictures (del shared
# _copy_cel and the same compositing disease: the kept cels used to
# arrive wearing each other's ink).
app.goto(1)
n0 = app.frames
app.del_frame()
check("delete drops a cel", app.frames == n0 - 1, app.frames)
check("...and the survivors keep their own pictures",
      cels_now() == [CEL[0], CEL[1], CEL[2]],
      [hex(c) for c in cels_now()])
while app.frames > 1:
    app.del_frame()
app.del_frame()
check("...but never the last one", app.frames == 1, app.frames)

# a still is saved as an ORDINARY png, with nothing to explain
app.path = DRAWER + "/still.png"
app.save()
with open(DRAWER + "/still.png", "rb") as f:
    st = f.read()
check("a one-cel document saves as a plain PNG", anim.info(st) is None)
check("...that still decodes", surfer.image(st).w == FW)

# playing
app.open_file(DRAWER + "/walk.png")
check("play is off to begin with", not app.playing)
app.toggle_play()
check("...and Play starts it", app.playing and app.play.fps > 0, app.play.fps)
# WAITED OUT ON THE WALL CLOCK, not counted in ticks: a cel lasts
# 1/fps of a SECOND and a headless tick takes about a tenth of a
# millisecond, so eighty of them span 8 ms against a 125 ms cel and the
# animation correctly does nothing.
import time                                                    # noqa: E402
seen = set()
t0 = time.ticks_ms()
# Until it moves or 2 s, not a fixed 500 ms: a loaded build box can
# starve the ticks long enough that a hard window reads a working
# filmstrip as a stuck one — measured, it flaked exactly once.
while (len(seen) < 2
       and time.ticks_diff(time.ticks_ms(), t0) < 2000):
    surfer.tick()
    seen.add(app.play.frame)
check("...and it really advances", len(seen) > 1, sorted(seen))
app.toggle_play()
check("...and stops", not app.playing and app.play.fps == 0)

# ------------------------------------------- the pane shows the WHOLE cel
# A cel wider than the native pane used to be blitted 1:1 and clipped —
# and the bird sheet's crop landed exactly on cell boundaries, so ten
# frames read as eight with nothing visibly cut off to say otherwise.
# The pane scales to fit now, and the proof is BOTH ENDS of the picture
# landing in it: a left band, a right band, and the middle, each found
# where the scale says they are.
WIDE = 4 * pixie.NAT_W                    # exactly quarter-scale — and
BAND_A = surfer.rgb(224, 32, 32)          # wider than the GRID BOX too,
BAND_B = surfer.rgb(32, 64, 224)          # so the marker is a window
BAND_C = surfer.rgb(32, 192, 96)
wide_img = surfer.image_new(WIDE, 40)
wide_img.fill(BAND_C)
wide_img.fill(BAND_A, 0, 0, 16, 40)
wide_img.fill(BAND_B, WIDE - 16, 0, 16, 40)
app.adopt(wide_img, "wide")
check("a cel wider than the pane gets a fitted copy",
      app.nat is not None and app.nat_s == 0.25, (app.nat, app.nat_s))
app.render()
_py = (pixie.NAT_H - 10) // 2
check("...and the LEFT edge of the picture is in the pane",
      pane_px(1, _py + 5) == BAND_A, hex(pane_px(1, _py + 5)))
check("...and the RIGHT edge too — the part that used to be clipped",
      pane_px(pixie.NAT_W - 2, _py + 5) == BAND_B,
      hex(pane_px(pixie.NAT_W - 2, _py + 5)))
check("...with the middle where the scale says",
      pane_px(pixie.NAT_W // 2, _py + 5) == BAND_C,
      hex(pane_px(pixie.NAT_W // 2, _py + 5)))
# The grid shows a window of the source, and the marker says so IN THE
# PANE'S SCALE: a quarter of the source is a quarter of the drawn width.
_mx0 = int(app.vx * app.nat_s)
_mw = int((app.vx + pixie.BOX_W / app.cell) * app.nat_s + 0.999) - _mx0
check("...and the marker frames the grid's window, scaled",
      pane_px(_mx0, _py) == pixie.C_MARK
      and pane_px(_mx0 + _mw - 1, _py + 9) == pixie.C_MARK,
      (hex(pane_px(_mx0, _py)), _mx0, _mw))
check("the Play preview wears the same fit, in the same place",
      app.play.scale == 0.25
      and app.play.x_pos == 0
      and app.play.y_pos == _py, (app.play.scale, app.play.y_pos))

# ...and a picture that fits keeps the 1:1 pane it always had.
small_img = surfer.image_new(20, 12)
small_img.fill(BAND_A)
app.adopt(small_img, "small")
check("a picture that fits needs no fitted copy",
      app.nat is None and app.nat_s == 1.0, (app.nat, app.nat_s))
check("...and Play sits where the pane draws it, centred",
      app.play.x_pos == (pixie.NAT_W - 20) // 2
      and app.play.y_pos == (pixie.NAT_H - 12) // 2,
      (app.play.x_pos, app.play.y_pos))

# ------------------------------------------------- slicing a foreign sheet
# What Piskel and its relatives export: the frames side by side in one
# PNG with NO metadata anywhere (verified against a real export — IHDR,
# IDAT, IEND and nothing else). The Cels sheet is how a person tells
# pixie the one fact the file cannot: the count. Driven through the
# REAL dispatch, because a button whose handler acted where it stood
# would destroy the very group being walked and a screenshot of either
# looks fine.
SW2, SH2, SN = 8, 8, 5                    # 40x8, five 8x8 cels
sheet_img = surfer.image_new(SW2 * SN, SH2, 1)
SCOL = []
for i in range(SN):
    c = surfer.rgb(40 + i * 40, 200 - i * 35, 60 + i * 35)
    SCOL.append(c)
    sheet_img.fill(c, i * SW2, 0, SW2, SH2)
bare = surfer.write_png(sheet_img)
sheet_img.destroy()
with open(DRAWER + "/sheet.png", "wb") as f:
    f.write(bare)
check("the sheet really carries no animation tag", anim.info(bare) is None)

app.open_file(DRAWER + "/sheet.png")
check("a bare sheet opens as ONE picture — pixie never guesses",
      app.frames == 1 and app.fw == SW2 * SN, (app.frames, app.fw))
check("...but the width being N squares earns the hint",
      "Cels" in app.note_text, app.note_text)

tap_cels()
check("Cels opens the sheet", bool(app.sheet) and bool(app.sheet_rows),
      len(app.sheet_rows))
counts = [r[0] for r in app.sheet_rows]
check("...offering exactly the counts that cut the width evenly",
      counts == [n for n in range(1, pixie.MAX_FRAMES + 1)
                 if (SW2 * SN) % n == 0], counts)

# The scrim owns the glass: a wheel must not zoom the picture behind
# the sheet, and a tap outside the panel closes it.
was_cell = app.cell
surfer._wheel(CX, CY, 0, -40)
app.frame()
check("with the sheet up, a wheel never zooms the picture",
      app.cell == was_cell, app.cell)
tap(30, pixie.H - 20)                     # well outside the panel
check("a tap anywhere else closes it", not app.sheet)

# Tap a count through the dispatch: the slice, and everything downstream.
tap_cels()
_r = [r for r in app.sheet_rows if r[0] == SN][0]
tap(_r[1] + _r[3] // 2, _r[2] + _r[4] // 2)
check("tapping a count slices the picture",
      app.frames == SN and app.fw == SW2 and app.fh == SH2,
      (app.frames, app.fw, app.fh))
check("...closes the sheet", not app.sheet)
check("...marks it unsaved", app.dirty_doc)
check("...and the strip window follows",
      len(app.strip_shown) == 2, app.strip_shown)
app.zoom_to(pixie.MAX_CELL, pixie.BOX_X, pixie.BOX_Y)
app.goto(2)
app.render()
cell = app.cell
ox, oy = int(-app.vx * cell), int(-app.vy * cell)
check("...and the grid shows the cel the slice made",
      canvas_px(ox + cell // 2, oy + cell // 2) == SCOL[2],
      hex(canvas_px(ox + cell // 2, oy + cell // 2)))

# fps lives on the same sheet, nudged rather than typed.
tap_cels()
_fx = app.sheet_ctl["fps+"]
tap(_fx[0] + _fx[2] // 2, _fx[1] + _fx[3] // 2)
tap(_fx[0] + _fx[2] // 2, _fx[1] + _fx[3] // 2)
check("the + button raises the fps", app.meta.get("fps") == 12, app.meta)
_dn = app.sheet_ctl["done"]
tap(_dn[0] + _dn[2] // 2, _dn[1] + _dn[3] // 2)
check("done closes the sheet", not app.sheet)

# SAVE writes the belief into the file — the whole point of the slice.
app.save()
with open(DRAWER + "/sheet.png", "rb") as f:
    tagged = f.read()
ti = anim.info(tagged)
check("save writes the animation tag into the file",
      ti is not None and ti["frames"] == SN and ti["fps"] == 12,
      ti and (ti["frames"], ti["fps"]))
check("...with the cel size the sheet promised",
      ti and ti["fw"] == SW2 and ti["fh"] == SH2,
      ti and (ti["fw"], ti["fh"]))

# ...and slicing back to 1 un-tags it: a plain PNG again.
tap_cels()
_r = [r for r in app.sheet_rows if r[0] == 1][0]
tap(_r[1] + _r[3] // 2, _r[2] + _r[4] // 2)
check("slicing back to 1 makes it one picture again", app.frames == 1,
      app.frames)
app.save()
with open(DRAWER + "/sheet.png", "rb") as f:
    untagged = f.read()
check("...and save writes a plain PNG, tag gone",
      anim.info(untagged) is None)

# ------------------------------------------------- Save As
# A name typed through the REAL key path (frame() feeds the textinput —
# a field a test assigns to is a field that passes on a broken
# keyboard), a folder through ui.pick, and the overwrite ARM: exists
# says so and stays put, the second save replaces.


# The drawer OUTLIVES a run, so anything this section will create has
# to be gone first — a leftover copy2.png from a broken run makes the
# save ARM on it and every check downstream reads as a regression.
for _p in ("copy2.png", "sub/deep.png"):
    try:
        os.remove(DRAWER + "/" + _p)
    except OSError:
        pass
try:
    os.rmdir(DRAWER + "/sub")
except OSError:
    pass


def feed(kind, text=""):
    surfer._key(kind, text, False)


def type_name(s):
    for _ in range(24):
        feed(surfer.KEY_BACKSPACE)
    for ch in s:
        feed(surfer.KEY_TEXT, ch)
    app.frame()


tap(368, 22)                              # the Save as button (x 320..416)
check("Save as opens with the current name filled in",
      app.sas_name is not None and app.sas_name.text == "sheet.png",
      app.sas_name and app.sas_name.text)
check("...and the file's own folder as the destination",
      app.sas_dir == DRAWER, app.sas_dir)
type_name("copy2")
feed(surfer.KEY_ENTER)
app.frame()
app.frame()
check("Enter saves under the typed name, .png supplied",
      app.path == DRAWER + "/copy2.png" and app.name == "copy2.png",
      app.path)
check("...the file is really there and still plain",
      os.stat(DRAWER + "/copy2.png")[6] > 0)
check("...the panel closed and the document is clean",
      not app.sheet and not app.dirty_doc)

# The overwrite arm. ship.png exists and is somebody else's picture.
_ship0 = os.stat(DRAWER + "/ship.png")[6]
tap(368, 22)
type_name("ship")
_sv = app.sheet_ctl["save"]
tap(_sv[0] + _sv[2] // 2, _sv[1] + _sv[3] // 2)
check("a name that exists ARMS instead of replacing",
      bool(app.sheet) and "exists" in app.sas_note_text
      and os.stat(DRAWER + "/ship.png")[6] == _ship0,
      app.sas_note_text)
tap(_sv[0] + _sv[2] // 2, _sv[1] + _sv[3] // 2)
check("...and the second save replaces it",
      not app.sheet and os.stat(DRAWER + "/ship.png")[6] != _ship0
      and app.path == DRAWER + "/ship.png", app.path)

# The folder goes through ui.pick — atlas's Save dialog, dirs only.
try:
    os.mkdir(DRAWER + "/sub")
except OSError:
    pass
tap(368, 22)
_fd = app.sheet_ctl["folder"]
tap(_fd[0] + _fd[2] // 2, _fd[1] + _fd[3] // 2)
_rows = [r[0] for r in ui.pick_rows()]
check("folder... opens the one picker, folders only",
      ui.pick_open() and "sub" in _rows and "ship.png" not in _rows,
      _rows)
_px, _py, _pw, _ph, _vx, _vy, _rh = ui.pick_layout()
_i = _rows.index("sub")
tap(_vx + 60, _vy + _i * _rh + _rh // 2)  # the `sub` row descends
tap(_px + _pw - 84, _py + _ph - 31)       # Save here
check("...and Save here lands on the folder you are standing in",
      app.sas_dir.endswith("/sub"), app.sas_dir)
type_name("deep")
feed(surfer.KEY_ENTER)
app.frame()
app.frame()
check("...and the save goes there",
      app.path.endswith("/sub/deep.png")
      and os.stat(DRAWER + "/sub/deep.png")[6] > 0, app.path)

# What a name may not be.
tap(368, 22)
type_name("")
feed(surfer.KEY_ENTER)
app.frame()
app.frame()
check("an empty name is refused, panel still up",
      bool(app.sheet) and "name" in app.sas_note_text, app.sas_note_text)
type_name("a/b")
feed(surfer.KEY_ENTER)
app.frame()
app.frame()
check("...and so is a name with a path in it",
      bool(app.sheet) and "folder" in app.sas_note_text, app.sas_note_text)
feed(surfer.KEY_ESC)
app.frame()
app.frame()
check("Esc closes it", not app.sheet)

# ------------------------------------------------- the strip's steppers
# Ten cels in a window that holds four: the window has always FOLLOWED
# the selection — which served the keyboard's [ and ] and nobody else,
# because a tap only reaches the buttons drawn, so on the glass the
# cels past the window could not be gotten to at all. The steppers are
# that door, and they are driven here by TAPS for exactly that reason.
ten = surfer.image_new(8 * 10, 8, 1)
TCOL = []
for i in range(10):
    c = surfer.rgb(20 + i * 22, 60 + i * 18, 240 - i * 20)
    TCOL.append(c)
    ten.fill(c, i * 8, 0, 8, 8)
app.adopt(ten, "ten", {"frames": 10, "fps": 8})
check("more cels than fit grows the two steppers",
      "<" in app.strip_ctl and ">" in app.strip_ctl
      and len(app.strip_shown) < 10,
      (app.strip_shown, list(app.strip_ctl)))


def tap_ctl(name):
    r = app.strip_ctl[name]
    tap(r[0] + r[2] // 2, r[1] + r[3] // 2)


for _ in range(12):                       # more taps than cels: the clamp
    tap_ctl(">")
check("> walks the selection to the LAST cel, window following",
      app.cel == 9 and app.strip_shown[-1] == 9,
      (app.cel, app.strip_shown))
tap_ctl("<")
check("...and < walks it back", app.cel == 8, app.cel)

# The two words act on the cel you are standing on.
tap_ctl("copy")
check("copy duplicates the current cel", app.frames == 11, app.frames)
tap_ctl("delete")
check("...and delete drops it again", app.frames == 10, app.frames)

few = surfer.image_new(8 * 3, 8, 1)
few.fill(TCOL[0])
app.adopt(few, "few", {"frames": 3})
check("the strip row is FIXED — steppers stay whatever the count",
      "<" in app.strip_ctl and ">" in app.strip_ctl,
      list(app.strip_ctl))

# ------------------------------------------------- the Edit tab draws
# Real pixels through the real routes: tools tapped through the
# DISPATCH (a handler on the wrong node looks identical in a
# screenshot), strokes through gestures() — drawing is POLLED, the
# pinch's rule, so a test hands it the contact list — and the proof
# read back out of the ART's bytes and the FLAT both.
ART3 = surfer.image_new(8 * 3, 8, 1)
for i in range(3):
    ART3.fill(SCOL[i], i * 8, 0, 8, 8)
app.adopt(ART3, "paint", {"frames": 3, "fps": 8})
app.tabs.value = 0
app.frame()
check("the Edit tab starts on the pen, size 1",
      app.tool == "pen" and app.pen == 1, (app.tool, app.pen))
check("the palette wears piskel's icons, one sprite per tool",
      app.icon_img is not None and len(app.icon_sprites) == 12,
      (app.icon_img, len(app.icon_sprites)))


def exp565(c):
    """A 565 colour as the ARGB bytes fill() expanded it to."""
    return (((c >> 11) & 31) << 3, ((c >> 5) & 63) << 2,
            (c & 31) << 3, 255)


def scr(sx, sy):
    """The screen point over cel pixel (sx, sy)."""
    return (pixie.BOX_X + int((sx - app.vx) * app.cell) + app.cell // 2,
            pixie.BOX_Y + int((sy - app.vy) * app.cell) + app.cell // 2)


_tid = [50]


def stroke(*pts):
    _tid[0] += 1
    for p in pts:
        app.gestures([(_tid[0],) + scr(*p)])
    app.gestures([])
    app.frame()


app.zoom_to(pixie.MAX_CELL, pixie.BOX_X, pixie.BOX_Y)
app.render()
BLACK = (0, 0, 0, 255)
stroke((2, 3))
check("a pen touch paints the pixel under it",
      app._read_px(2, 3) == BLACK, app._read_px(2, 3))
check("...and the FLAT followed", src_px(2, 3) == surfer.rgb(0, 0, 0),
      hex(src_px(2, 3)))
check("...and the document is unsaved", app.dirty_doc)

_r = app.tool_ctl["mirror"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("tapping a tool through the dispatch selects it",
      app.tool == "mirror", app.tool)
stroke((1, 5))
check("the mirror pen paints the reflection too",
      app._read_px(1, 5) == BLACK and app._read_px(6, 5) == BLACK,
      (app._read_px(1, 5), app._read_px(6, 5)))

_r = app.tool_ctl["erase"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
stroke((2, 3))
check("the eraser writes TRANSPARENT, which no fill or blit can",
      app._read_px(2, 3)[3] == 0, app._read_px(2, 3))
check("...and the flat shows the checker there",
      src_px(2, 3) in (pixie.C_CHK_A, pixie.C_CHK_B), hex(src_px(2, 3)))

_r = app.tool_ctl["line"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
stroke((0, 0), (4, 0))
check("a line commits on release, every pixel of it",
      all(app._read_px(k, 0) == BLACK for k in range(5)),
      [app._read_px(k, 0) for k in range(5)])

# THE RUBBER BAND: the shape follows the finger while it is still
# down, drawn in FLAT (both zoom paths read it) and never in the art —
# and moving the finger takes the old band away.
app.goto(2)
app.render()
# No app.frame() while the synthetic finger is down: the frame's own
# poll reads the hal's EMPTY contact list and would end the stroke.
# The preview writes flat synchronously, so there is nothing to wait
# for.
_tid[0] += 1
_b = _tid[0]
app.gestures([(_b,) + scr(0, 3)])
app.gestures([(_b,) + scr(4, 3)])
check("the band is visible mid-drag",
      src_px(2 * 8 + 2, 3) == surfer.rgb(0, 0, 0),
      hex(src_px(2 * 8 + 2, 3)))
check("...and the ART is untouched under it",
      app._read_px(2, 3) == exp565(SCOL[2]), app._read_px(2, 3))
app.gestures([(_b,) + scr(4, 1)])
check("moving the finger takes the old band away",
      src_px(2 * 8 + 2, 3) == SCOL[2], hex(src_px(2 * 8 + 2, 3)))
app.gestures([])
app.frame()
check("...and release commits where the finger ended",
      app._read_px(4, 1) == BLACK, app._read_px(4, 1))
app.undo()
app.goto(0)

_r = app.tool_ctl["rect"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
stroke((1, 2), (5, 6))
check("a rectangle is an OUTLINE",
      app._read_px(1, 2) == BLACK and app._read_px(5, 6) == BLACK
      and app._read_px(3, 4) != BLACK,
      (app._read_px(1, 2), app._read_px(3, 4)))

app.goto(1)
app.render()
_r = app.tool_ctl["fill"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
stroke((4, 4))
check("the bucket floods the cel it was tapped in",
      app._read_px(0, 0) == BLACK and app._read_px(7, 7) == BLACK,
      (app._read_px(0, 0), app._read_px(7, 7)))
app.goto(2)
check("...and never its neighbour",
      app._read_px(4, 4) == exp565(SCOL[2]), app._read_px(4, 4))

_r = app.tool_ctl["pick"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
stroke((4, 4))
check("the dropper picks the colour under it",
      app.ink == exp565(SCOL[2]), app.ink)

_r = app.tool_ctl["hand"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("the hand gives the finger back to panning", not app.editing())

_r = app.tool_ctl[2]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("a pen size is a tap away", app.pen == 2, app.pen)
check("...and the size squares wear the ink", len(app.size_dots) == 4,
      len(app.size_dots))
app.pen = 1

# ------------------------------- select, and the clipboard
# A selection is a marching-ants band (alternating black and white, so
# it reads on any art), cut and paste are undo steps like any stroke,
# and a paste is AIMED by selecting its destination first.
SELD = surfer.image_new(8, 8, 1)
SELD.fill(SCOL[0])
app.adopt(SELD, "seld")
app._put_px(2, 2, (0, 0, 0, 255))
app._edited()
app.zoom_to(pixie.MAX_CELL, pixie.BOX_X, pixie.BOX_Y)
app.render()
_r = app.tool_ctl["select"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("select is a tool like any other", app.tool == "select", app.tool)
_tid[0] += 1
_b = _tid[0]
app.gestures([(_b,) + scr(1, 1)])
app.gestures([(_b,) + scr(3, 3)])


def ov_alpha(x, y):
    """The band overlay's alpha at one SCREEN pixel of the box."""
    if app.ov is None:
        return 0
    mv = memoryview(app.ov)
    return mv[y * app.ov.stride + x * 4 + 3]


_bx = int((1 - app.vx) * app.cell) + 4    # on the band's top edge
_by = int((1 - app.vy) * app.cell)
check("the band marches mid-drag, on the OVERLAY",
      ov_alpha(_bx, _by) == 255, ov_alpha(_bx, _by))
check("...never in flat", src_px(1, 1) == SCOL[0], hex(src_px(1, 1)))
app.gestures([])
app.frame()
check("release keeps the selection", app.sel == (1, 1, 3, 3), app.sel)
check("...and the band standing", ov_alpha(_bx, _by) == 255,
      ov_alpha(_bx, _by))
_a0 = app.ants
_dt = ui._frame_dt
ui._frame_dt = lambda: 200
for _ in range(3):
    ui.tick()
ui._frame_dt = _dt
check("...with the ants actually marching", app.ants > _a0,
      (app.ants, _a0))
check("...with the art untouched under it",
      app._read_px(1, 1) == exp565(SCOL[0]), app._read_px(1, 1))
_r = app.tool_ctl["copy"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("copy takes the rect", app.clip is not None
      and app.clip[:2] == (3, 3), app.clip and app.clip[:2])
_tid[0] += 1
_b = _tid[0]
app.gestures([(_b,) + scr(5, 5)])
app.gestures([(_b,) + scr(7, 7)])
app.gestures([])
app.frame()
_r = app.tool_ctl["paste"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("paste lands at the selection's corner — the marker rides along",
      app._read_px(6, 6) == BLACK, app._read_px(6, 6))
app.undo()
check("...and is ONE undo step",
      app._read_px(6, 6) == exp565(SCOL[0]), app._read_px(6, 6))
_tid[0] += 1
_b = _tid[0]
app.gestures([(_b,) + scr(2, 2)])
app.gestures([])
app.frame()
_r = app.tool_ctl["cut"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("cut lifts the pixels into the clipboard",
      app._read_px(2, 2)[3] == 0 and app.clip[:2] == (1, 1),
      (app._read_px(2, 2), app.clip and app.clip[:2]))
app.undo()
check("...and undo puts them back", app._read_px(2, 2) == BLACK,
      app._read_px(2, 2))
_r = app.tool_ctl["pen"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("changing tool retires the selection", app.sel is None, app.sel)
check("...and the band's pixels go OUT — the reported bug",
      ov_alpha(_bx, _by) == 0, ov_alpha(_bx, _by))

# THE LASSO: a diamond traced around the centre. The mask is the loop's
# inside PLUS the drawn path, cut lifts only that shape, and the
# corners of the bounding box stay untouched — the whole difference
# between a lasso and a rectangle.
_r = app.tool_ctl["lasso"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("the lasso is a tool like any other", app.tool == "lasso", app.tool)
_tid[0] += 1
_b = _tid[0]
app.gestures([(_b,) + scr(3, 1)])
app.gestures([(_b,) + scr(5, 3)])
app.gestures([(_b,) + scr(3, 5)])
app.gestures([(_b,) + scr(1, 3)])
app.gestures([])
app.frame()
check("the loop closes into a masked selection",
      app.sel == (1, 1, 5, 5) and app.sel_mask is not None, app.sel)
check("...that holds the inside and not the corner",
      app.sel_mask[2 * 5 + 2] == 1 and app.sel_mask[0] == 0,
      (app.sel_mask[12], app.sel_mask[0]))
_r = app.tool_ctl["cut"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("cut lifts the SHAPE, not the box",
      app._read_px(3, 3)[3] == 0 and app._read_px(2, 2)[3] == 0
      and app._read_px(1, 1) == exp565(SCOL[0]),
      (app._read_px(3, 3), app._read_px(1, 1)))
app.undo()
check("...and undo puts the shape back",
      app._read_px(2, 2) == BLACK
      and app._read_px(3, 3) == exp565(SCOL[0]), app._read_px(2, 2))

# ------------------------------------------------- undo
# A step is a STROKE, banked on release and only when it changed a
# pixel; restoring walks the same reflatten path dup uses, so the
# grid, the pane and the thumbs all agree afterwards.
app.tabs.value = 0
app.frame()
_r = app.tool_ctl["pen"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
app.ink = (0, 0, 0, 255)      # the dropper test left its pick behind
UD = surfer.image_new(8, 8, 1)
UD.fill(SCOL[3])
app.adopt(UD, "ud")
check("opening a document clears the undo stack", not app.undo_stack)
app.zoom_to(pixie.MAX_CELL, pixie.BOX_X, pixie.BOX_Y)
app.render()
stroke((2, 2))
check("a stroke banks one undo step", len(app.undo_stack) == 1,
      len(app.undo_stack))
stroke((5, 5))
check("...one per stroke", len(app.undo_stack) == 2,
      len(app.undo_stack))
_r = app.tool_ctl["undo"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("undo takes back the LAST stroke and only it",
      app._read_px(5, 5) == exp565(SCOL[3])
      and app._read_px(2, 2) == BLACK,
      (app._read_px(5, 5), app._read_px(2, 2)))
check("...and the flat followed", src_px(5, 5) == SCOL[3],
      hex(src_px(5, 5)))
surfer._key(surfer.KEY_TEXT, "z", False)
app.frame()
check("z undoes the stroke before it too",
      app._read_px(2, 2) == exp565(SCOL[3]), app._read_px(2, 2))
check("...and the stack is spent", not app.undo_stack)
surfer._key(surfer.KEY_TEXT, "z", False)
app.frame()
check("an empty stack says so instead of crashing",
      "nothing" in app.note_text, app.note_text)
# The dropper edits nothing, so it banks nothing.
_r = app.tool_ctl["pick"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
stroke((1, 1))
check("a pick banks no step", not app.undo_stack, len(app.undo_stack))
# The bucket banks like anything else.
_r = app.tool_ctl["fill"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
app.ink = (0, 0, 0, 255)
stroke((3, 3))
check("a flood is one step", len(app.undo_stack) == 1
      and app._read_px(0, 0) == BLACK, len(app.undo_stack))
surfer._key(surfer.KEY_TEXT, "z", False)
app.frame()
check("...and one undo drains it whole",
      app._read_px(0, 0) == exp565(SCOL[3]), app._read_px(0, 0))
# A shape change clears the stack: a snapshot of cel 3 means nothing
# after the cels renumber.
stroke((4, 4))
app.dup_frame()
check("dup clears the undo stack", not app.undo_stack,
      len(app.undo_stack))
app.del_frame()

# ------------------------------------------------- the Canvas tab
# Resize, quarter turns and mirrors, EVERY frame at once — verified by
# a marker pixel whose journey through the operations is arithmetic.
CV2 = surfer.image_new(4 * 2, 6, 1)       # two cels of 4x6
CV2.fill(SCOL[0], 0, 0, 4, 6)
CV2.fill(SCOL[1], 4, 0, 4, 6)
app.adopt(CV2, "cv", {"frames": 2, "fps": 5})
app._put_px(1, 2, (0, 0, 0, 255))         # the marker, cel 0 at (1,2)
app.goto(1)
app._put_px(1, 2, (0, 0, 0, 255))         # ...and a twin in cel 1
app.goto(0)
app._edited()
app.tabs.value = 2
app.frame()
check("the Canvas fields tell the document's truth",
      app.cv_w.text == "4" and app.cv_h.text == "6",
      (app.cv_w.text, app.cv_h.text))

# A box round the marker, to be carried by everything below: a hitbox
# is in cel coordinates, so an op that moves or stretches the picture
# and leaves the box standing is a box that names nothing.
app.hbs = [[1, 2, 2, 2]]
app.hb_sel = 0

# Resize by TYPING — the field is fed through the real key path, and
# Enter commits.
_f = app.cv_ctl["width"]
tap(_f[0] + _f[2] // 2, _f[1] + _f[3] // 2)
check("tapping a field focuses it", app.cv_focus is app.cv_w)
for _ in range(6):
    feed(surfer.KEY_BACKSPACE)
feed(surfer.KEY_TEXT, "6")
feed(surfer.KEY_ENTER)
app.frame()
app.frame()
check("Enter resizes EVERY frame", app.fw == 6 and app.fh == 6
      and app.frames == 2, (app.fw, app.fh, app.frames))
# Centred: 4->6 wide puts one new column each side, so the marker
# (1,2) rides to (2,2) and column 0 is virgin ground.
check("...keeping the picture CENTRED",
      app._read_px(2, 2) == BLACK
      and app._read_px(1, 0) == exp565(SCOL[0]), app._read_px(2, 2))
check("...with new transparent ground both sides",
      app._read_px(0, 0)[3] == 0 and app._read_px(5, 0)[3] == 0,
      (app._read_px(0, 0), app._read_px(5, 0)))
# 4->6 wide added one column each side, so the box rides one right —
# the same one pixel the marker moved. Height did not change.
check("...and the hitboxes ride the centring",
      app.hbs == [[2, 2, 2, 2]], str(app.hbs))
app.goto(1)
check("...in the second frame too",
      app._read_px(1, 0) == exp565(SCOL[1]) and app._read_px(5, 0)[3] == 0,
      app._read_px(1, 0))
app.goto(0)

# Rotate 90 — THIS frame only. On a square cel the in-place quarter
# turn is the exact map (sx, sy) -> (fh-1-sy, sx): marker (2,2) lands
# at (3,2).
_r = app.cv_ctl["90"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("rotate moves the marker where the arithmetic says",
      app._read_px(3, 2) == BLACK, app._read_px(3, 2))
app.goto(1)
check("...and the frame you were NOT on is untouched",
      app._read_px(2, 2) == BLACK and app._read_px(3, 2) != BLACK,
      (app._read_px(2, 2), app._read_px(3, 2)))
app.goto(0)
# Mirror horizontally, this frame: (3,2) -> (2,2).
_r = app.cv_ctl["flip h"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("flip h reflects it", app._read_px(2, 2) == BLACK,
      app._read_px(2, 2))
app.goto(1)
check("...leaving its neighbour alone",
      app._read_px(2, 2) == BLACK, app._read_px(2, 2))
app.goto(0)
check("...and everything is marked unsaved", app.dirty_doc)

# SCALE + RESIZE stretches the pixels, nearest-neighbour, every frame:
# 6x6 halved to 3x3 puts the cel-0 marker (2,2) at (1,1).
for _lbl, _digit in (("width", "3"), ("height", "3")):
    _f = app.cv_ctl[_lbl]
    tap(_f[0] + _f[2] // 2, _f[1] + _f[3] // 2)
    for _ in range(6):
        feed(surfer.KEY_BACKSPACE)
    feed(surfer.KEY_TEXT, _digit)
    app.frame()
_r = app.cv_ctl["scale"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("scale + resize stretches every frame",
      (app.fw, app.fh) == (3, 3) and app.frames == 2,
      (app.fw, app.fh))
check("...and the marker scales with it",
      app._read_px(1, 1) == BLACK, app._read_px(1, 1))
# ...and so does the box: 6x6 halved puts (2,2,2,2) at (1,1,1,1).
check("...and the hitboxes stretch by the same factor",
      app.hbs == [[1, 1, 1, 1]], str(app.hbs))

# TRIM TO INK — the crop the asset service used to do on the way here,
# made a button. The box is the UNION over every cel, because a strip's
# cels must agree about their size: trimming each to its own ink is
# exactly the registration loss the whole feature exists to avoid.
#
# Two cels of 8x8 with ink in DIFFERENT places, so the union is a real
# union rather than one cel's box: cel 0 holds x2..5 y1..4, cel 1 holds
# x5..6 y5..6, so the answer is x2..6 by y1..6 — 5x6, origin (2, 1).
CVT = surfer.image_new(8 * 2, 8, 1)
CVT.fill(SCOL[0], 2, 1, 4, 4)             # cel 0, inset
CVT.fill(SCOL[1], 8 + 5, 5, 2, 2)         # cel 1, somewhere else entirely
app.adopt(CVT, "cvt", {"frames": 2, "fps": 5})
app.hbs = [[2, 1, 4, 4]]                  # a box drawn round cel 0's ink
app.hb_sel = 0
app.tabs.value = 2
app.frame()
_r = app.cv_ctl["trim"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("trim crops every cel to the UNION box",
      (app.fw, app.fh, app.frames) == (5, 6, 2),
      (app.fw, app.fh, app.frames))
check("...and the fields say the new shape",
      (app.cv_w.text, app.cv_h.text) == ("5", "6"),
      (app.cv_w.text, app.cv_h.text))
# cel 0's ink started at (2,1) and the origin moved there, so it is at
# (0,0) now — and (4,0), which was the padding at x6, is empty ground.
check("...with the ink moved to the new origin",
      app._read_px(0, 0) == exp565(SCOL[0]), app._read_px(0, 0))
check("...and the cropped edge really is transparent",
      app._read_px(4, 0)[3] == 0, app._read_px(4, 0))
app.goto(1)
check("...the OTHER cel keeping its own place in the box",
      app._read_px(3, 4) == exp565(SCOL[1])
      and app._read_px(0, 0)[3] == 0, app._read_px(3, 4))
app.goto(0)
# The boxes are in cel coordinates, so an origin that moves without
# them puts every one out by exactly the padding that was removed.
check("...and the hitboxes ride the crop", app.hbs == [[0, 0, 4, 4]],
      str(app.hbs))
check("...everything marked unsaved, undo dropped", app.dirty_doc
      and not app.undo_stack, len(app.undo_stack))
# Trimming what has no padding must say so rather than quietly
# rebuilding the document — a no-op that clears the undo stack is worse
# than no button at all.
app._put_px(0, 0, (0, 0, 0, 255))
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("a second trim finds nothing and says so",
      (app.fw, app.fh) == (5, 6) and "nothing to trim" in app.note_text,
      "%s %r" % ((app.fw, app.fh), app.note_text))

# The DESTRUCTIVE rotate: 45 by nearest-neighbour, in place. A 9x9
# with the centre marked and one arm three up: the centre survives any
# rotation about it, the arm leaves where it was, and (6,2) is the one
# destination whose inverse-map lands exactly on the arm — worked by
# hand, not copied from the implementation.
CV3 = surfer.image_new(9, 9, 1)
CV3.fill(SCOL[2])
app.adopt(CV3, "cv3")
app._put_px(4, 4, (0, 0, 0, 255))
app._put_px(4, 1, (0, 0, 0, 255))
app._edited()
_r = app.cv_ctl["45"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("destructive 45 keeps the centre and the cel's size",
      app._read_px(4, 4) == BLACK and (app.fw, app.fh) == (9, 9),
      (app._read_px(4, 4), app.fw, app.fh))
check("...moves the arm off its old spot",
      app._read_px(4, 1) != BLACK, app._read_px(4, 1))
check("...to the diagonal, where 45 degrees puts it",
      app._read_px(6, 2) == BLACK, app._read_px(6, 2))


# ...AND ANY ANGLE, TYPED. The field must reach the SAME code as the
# button, so the check is that a fresh 9x9 typed `45` lands the arm on
# the same (6,2) the button just did — a second implementation would
# have to be wrong in exactly the same way to pass this.
def type_angle(s):
    _f = app.cv_ctl["angle"]
    tap(_f[0] + _f[2] // 2, _f[1] + _f[3] // 2)
    for _ in range(10):
        feed(surfer.KEY_BACKSPACE)
    for _ch in s:
        feed(surfer.KEY_TEXT, _ch)
    app.frame()


def turn():
    _r = app.cv_ctl["turn"]
    tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)


def fresh9():
    _i = surfer.image_new(9, 9, 1)
    _i.fill(SCOL[2])
    app.adopt(_i, "cvf")
    app._put_px(4, 4, (0, 0, 0, 255))
    app._put_px(4, 1, (0, 0, 0, 255))
    app._edited()


# A REFUSAL MUST NOT TOUCH THE ART. Both of them run before anything
# valid does, so a silent turn would show up as a marker off its spot.
fresh9()
type_angle("abc")
turn()
check("a typed angle that is not a number is refused",
      app._read_px(4, 1) == BLACK and "not an angle" in app.note_text,
      app.note_text)
type_angle("200")
turn()
check("...and one past 180 says the range rather than wrapping",
      app._read_px(4, 1) == BLACK and "-180 to 180" in app.note_text,
      app.note_text)
type_angle("0")
turn()
check("...and 0 is no turn at all", app._read_px(4, 1) == BLACK
      and "no turn" in app.note_text, app.note_text)
type_angle("45")
turn()
check("a typed 45 lands where the 45 BUTTON landed",
      app._read_px(6, 2) == BLACK and app._read_px(4, 4) == BLACK,
      app._read_px(6, 2))
# A FLOAT IS THE POINT OF THE FIELD — and the message must not print it
# as an int, or 22.5 and 22 read identically after the fact.
fresh9()
type_angle("22.5")
turn()
check("a fractional angle turns, and says the fraction",
      "22.5 degrees" in app.note_text and (app.fw, app.fh) == (9, 9),
      app.note_text)
# A RIGHT ANGLE TYPED IS THE EXACT PATH, not a nearest-neighbour
# version of it: cv_rot normalises first, so the field cannot offer a
# worse 90 than the button next to it. The exact path is the one that
# reports the new canvas size.
fresh9()
type_angle("-90")
turn()
check("a typed right angle takes the LOSSLESS path",
      "now 9x9" in app.note_text, app.note_text)
check("...and -90 is the 270 turn, put where the transpose says",
      app._read_px(1, 4) == BLACK, app._read_px(1, 4))
# ENTER COMMITS THE FIELD YOU ARE IN. In the angle box that is a turn;
# an Enter that always resized would reshape the document from the
# rotate row.
fresh9()
type_angle("180")
feed(surfer.KEY_ENTER)
app.frame()
app.frame()
check("Enter in the angle box turns instead of resizing",
      (app.fw, app.fh) == (9, 9) and "rotated" in app.note_text,
      "%s %r" % ((app.fw, app.fh), app.note_text))
check("...180 putting the arm opposite the centre",
      app._read_px(4, 7) == BLACK, app._read_px(4, 7))
# ...and the SIZE fields still resize, which is the half a focus bug
# would break silently.
_f = app.cv_ctl["width"]
tap(_f[0] + _f[2] // 2, _f[1] + _f[3] // 2)
for _ in range(6):
    feed(surfer.KEY_BACKSPACE)
feed(surfer.KEY_TEXT, "7")
feed(surfer.KEY_ENTER)
app.frame()
app.frame()
check("...while Enter in the width box still resizes", app.fw == 7,
      (app.fw, app.fh))

# A SINGLE frame has no strip to agree with, so a quarter turn is the
# exact transpose: a 4x6 becomes a 6x4 with every pixel kept — the
# marker (1,2) lands at (fh-1-2, 1) = (3,1).
CV4 = surfer.image_new(4, 6, 1)
CV4.fill(SCOL[4])
app.adopt(CV4, "cv4")
app._put_px(1, 2, (0, 0, 0, 255))
app._edited()
_r = app.cv_ctl["90"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("one frame's quarter turn swaps the canvas, losslessly",
      (app.fw, app.fh) == (6, 4) and app._read_px(3, 1) == BLACK
      and app.cv_w.text == "6",
      (app.fw, app.fh, app._read_px(3, 1)))
app.tabs.value = 1
app.frame()

# ------------------------------------------------- the status plate
# The note used to be dim grey drawn straight over the grid — invisible
# the moment the art behind it was dark, and "saved" you cannot read is
# "saved" that did not happen. It sits on a plate now and takes itself
# down: driven through the real ui.tick with the clock seam stubbed,
# test-timer's idiom, because the taking-down is a screen timer and a
# headless run never waits 3.5 seconds.
app.say("a timed message")
check("say() puts the sentence up", app.note_text == "a timed message",
      app.note_text)
_dt = ui._frame_dt
ui._frame_dt = lambda: 400
for _ in range(12):                       # 4.8 s of app time
    ui.tick()
ui._frame_dt = _dt
check("...and it takes itself down after NOTE_MS", app.note_text == "",
      app.note_text)
app.say("held guidance", hold=True)
ui._frame_dt = lambda: 400
for _ in range(12):
    ui.tick()
ui._frame_dt = _dt
check("a held message stays up", app.note_text == "held guidance",
      app.note_text)
app.unsay()

# ---- ...and a DESTRUCTIVE op offers its own way back ----------------
# The stroke undo stack cannot serve here: _cel_map rebuilds the strip
# and _replace_art clears the stack, so by the time the message is on
# screen there is nothing in it to pop. The plate carries the op's own
# snapshot, and it must not time out — an offer that expires while you
# are looking at what it did is not an offer.
fresh9()
app.tabs.value = 2
app.frame()
_r = app.cv_ctl["45"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("a destructive rotate offers Revert", app.note_undo is not None
      and app.note_acts,
      app.note_text)
check("...and the undo stack really is empty, so this is the only way",
      not app.undo_stack, len(app.undo_stack))
ui._frame_dt = lambda: 400
for _ in range(12):                       # 4.8 s of app time
    ui.tick()
ui._frame_dt = _dt
check("...and the offer does NOT time out", app.note_undo is not None
      and app.note_text != "", app.note_text)
check("...the turn having happened", app._read_px(6, 2) == BLACK
      and app._read_px(4, 1) != BLACK, app._read_px(6, 2))
# THROUGH THE REAL TOUCH QUEUE: a handler on the plate's rect instead
# of the group leaves the word dead and looks identical in a picture.
_b = app.note_ctl["Undo Rotate"]
tap(_b[0] + _b[2] // 2, _b[1] + _b[3] // 2)
check("Undo Rotate puts the pixels back where they were",
      app._read_px(4, 1) == BLACK and app._read_px(6, 2) != BLACK,
      app._read_px(4, 1))
check("...and says so, with the offer spent", "reverted" in app.note_text
      and app.note_undo is None and not app.note_acts, app.note_text)

# X DISMISSES WITHOUT REVERTING — the two buttons are not two spellings
# of the same thing, which is the failure a screenshot cannot show.
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
_b = app.note_ctl["x"]
tap(_b[0] + _b[2] // 2, _b[1] + _b[3] // 2)
check("X takes the plate down and KEEPS the turn",
      app.note_text == "" and app.note_undo is None
      and app._read_px(6, 2) == BLACK, app._read_px(6, 2))

# An ordinary message wears neither button.
app.say("just a sentence")
check("a plain message offers nothing to press", app.note_undo is None
      and not app.note_acts, app.note_text)

# ...AND A REVERT BELONGS TO ITS DOCUMENT. Opening another picture of
# the SAME shape and then pressing Revert would paste the old drawing
# into the new one, and the cel-size check cannot see it — 9x9 is 9x9.
# So the offer is WITHDRAWN when a picture is adopted.
fresh9()
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("...offered on the first picture", app.note_undo is not None)
fresh9()                                  # a second 9x9, same dimensions
check("opening another picture withdraws the offer",
      app.note_undo is None and not app.note_acts, app.note_text)
# ...and the stamp behind it, which is the guard for a path nobody has
# thought of: a stale offer restored by hand is refused rather than
# pasting one picture into another.
app.note_undo = (app.doc_gen - 1, lambda: True)
app.note_revert()
check("...and a stale one is refused even if it is pressed",
      "different picture" in app.note_text, app.note_text)
app.unsay()
app.tabs.value = 1
app.frame()

# ------------------------------------------------- art.image_anim
# The same job from CODE: a bare sheet the CALLER slices, for an app
# that ships one rather than a person looking at one. A filmstrip walks
# a grid row-major in surfer, so this covers Piskel's columns x rows
# export too — which the Animation chunk cannot even say.
import art                                                     # noqa: E402

with open(DRAWER + "/sheet.png", "wb") as f:
    f.write(bare)                          # the untagged original again
art.forget()
# art.node on BOTH kinds — the one call every generated app uses, and
# the one call no test drove: the cache rework changed _decoded's
# shape and node() kept unpacking the old one, which took plop_splat
# down with "too many values to unpack" while image() and frames()
# (they index) sailed on.
_still = art.node("sheet.png", 5, 7)
check("art.node returns a sprite for a bare sheet",
      _still is not None and _still.w == SW2 * SN and _still.x_pos == 5,
      _still and (_still.w, _still.x_pos))
_still.destroy()
with open(DRAWER + "/tagged.png", "wb") as f:
    f.write(anim.tag(bare, {"frames": SN, "fps": 9}))
_anim = art.node("tagged.png", 0, 0)
check("...and a playing filmstrip for a tagged one",
      _anim is not None and _anim.w == SW2 and abs(_anim.fps - 9) < 0.01,
      _anim and (_anim.w, _anim.fps))
_anim.destroy()
art.forget()
fsp = art.image_anim("sheet.png", SW2, SH2, fps=12)
check("art.image_anim slices a bare sheet from code",
      fsp is not None and fsp.w == SW2 and fsp.h == SH2,
      fsp and (fsp.w, fsp.h))
check("...playing at the caller's fps", fsp.fps == 12.0, fsp.fps)
fsp.frame = SN - 1
check("...with every frame reachable", fsp.frame == SN - 1, fsp.frame)
fsp.destroy()
art.forget()

# ------------------------------------------- the cache believes the disk
# Save over a PNG from a mac editor, restart the app, and art used to
# draw the OLD picture until the whole machine rebooted: the cache
# outlives every app by design and never asked the disk again. Each
# entry carries the file's (size, mtime) now — and the superseded image
# is deliberately NOT destroyed, because a node in some still-running
# app may be drawing it.
img_a = surfer.image_new(4, 4, 1)
img_a.fill(BAND_A)
with open(DRAWER + "/fresh.png", "wb") as f:
    f.write(surfer.write_png(img_a))
img_a.destroy()
i1 = art.image("fresh.png")
check("first read decodes the file", i1.w == 4, i1.w)
check("an unchanged file is a cache hit", art.image("fresh.png") is i1)
img_b = surfer.image_new(6, 6, 1)
img_b.fill(BAND_B)
with open(DRAWER + "/fresh.png", "wb") as f:
    f.write(surfer.write_png(img_b))
img_b.destroy()
i2 = art.image("fresh.png")
check("a file edited on disk is decoded FRESH",
      i2 is not i1 and i2.w == 6, (i2 is i1, i2.w))
check("...and the stale image stays alive for whoever draws it",
      i1.w == 4, i1.w)
art.forget("fresh.png")
check("forget takes the bare name, path-keyed cache or not",
      art.image("fresh.png") is not i2)
art.forget()

# ------------------------------------------------- New
# A blank 32x32 behind a confirmation when there is work to lose —
# and no dialog at all when there is not.
app.open_file(DRAWER + "/sheet.png")
app._put_px(0, 0, (0, 0, 0, 255))
app._edited()
tap(45, 22)                               # the New button (x 10..80)
check("New with unsaved work asks first",
      bool(app.sheet) and "discard" in app.sheet_ctl,
      list(app.sheet_ctl))
_r = app.sheet_ctl["cancel"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("cancel keeps the document", not app.sheet and app.fw == 40,
      (bool(app.sheet), app.fw))
tap(45, 22)
_r = app.sheet_ctl["save + new"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("save + new saves and opens the blank",
      not app.sheet and (app.fw, app.fh) == (32, 32) and app.path == ""
      and not app.dirty_doc, (app.fw, app.fh, app.path))
check("...and the edit really reached the file",
      anim.info(open(DRAWER + "/sheet.png", "rb").read()) is None
      and os.stat(DRAWER + "/sheet.png")[6] > 0)
tap(45, 22)                               # a clean blank: no dialog
check("New over a clean document goes straight through",
      not app.sheet and (app.fw, app.fh) == (32, 32),
      (bool(app.sheet), app.fw))
app._put_px(1, 1, (0, 0, 0, 255))
app._edited()
tap(45, 22)
_r = app.sheet_ctl["discard"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("discard throws the edits away and opens the blank",
      not app.sheet and app._read_px(1, 1)[3] == 0,
      app._read_px(1, 1))

# ------------------------------------------------- Revert
# The top bar's red one: everything since the last save, gone. It is
# the only control in that bar that can only LOSE work, so the whole
# feature is the question in front of it — and the question has to be
# answerable by a finger, which means the buttons are tapped through
# the real queue rather than called.
REV = DRAWER + "/revert.png"
_ri = surfer.image_new(6, 6, 1)
_ri.fill(SCOL[3])
with open(REV, "wb") as f:
    f.write(surfer.write_png(_ri))
_ri.destroy()
app.open_file(REV)
_saved = app._read_px(2, 2)
app._put_px(2, 2, (0, 0, 0, 255))         # an edit worth losing
app._edited()
_b = app.bar_ctl["Revert"]
tap(_b[0] + _b[2] // 2, _b[1] + _b[3] // 2)
check("Revert asks before it acts", bool(app.sheet)
      and "revert" in app.sheet_ctl, list(app.sheet_ctl))
_r = app.sheet_ctl["cancel"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("...and cancel keeps every edit",
      not app.sheet and app._read_px(2, 2) == BLACK, app._read_px(2, 2))
# ...THROUGH THE REAL DISPATCH, because the yes button is DRAWN — a
# handler on its rect rather than its group leaves the word dead and
# looks identical in a picture.
tap(_b[0] + _b[2] // 2, _b[1] + _b[3] // 2)
_r = app.sheet_ctl["revert"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("...and revert puts the FILE back",
      not app.sheet and app._read_px(2, 2) == _saved,
      (app._read_px(2, 2), _saved))
check("...leaving nothing unsaved and nothing to undo",
      not app.dirty_doc and not app.undo_stack,
      (app.dirty_doc, len(app.undo_stack)))
# A PICTURE WITH NO FILE IS TOLD, not asked: a dialog whose yes can do
# nothing is worse than the sentence saying why.
app.new_doc()
tap(_b[0] + _b[2] // 2, _b[1] + _b[3] // 2)
check("Revert on an unsaved picture says so instead of asking",
      not app.sheet and "nothing saved yet" in app.note_text,
      app.note_text)

# ------------------------------------------------- the Hitboxes tab
# The file's collision boxes: dragged out on the grid through
# gestures() (drawing is POLLED — the pinch's rule, so the test hands
# it the contact list), listed, nudged and deleted through the REAL
# dispatch, and saved as the Hitboxes tEXt chunk anim.hitboxes reads
# back. What a screenshot cannot show: the outlines live on the
# overlay in SCREEN space — a box may hang past the frame, where flat
# has no pixels to draw it in — and an empty list REMOVES the chunk,
# so a picture with no boxes reads like one that never had any.
HBIMG = surfer.image_new(8, 8, 1)
HBIMG.fill(SCOL[1])
app.adopt(HBIMG, "hb")
app.path = DRAWER + "/hb.png"
app.tabs.value = 3
app.frame()                               # the tab change lands
check("the Hitboxes tab starts empty",
      app.hbs == [] and app.hb_sel is None, (app.hbs, app.hb_sel))
app.zoom_to(pixie.MAX_CELL, pixie.BOX_X, pixie.BOX_Y)
app.render()

# A drag on the grid rubber-bands a box: (1,1) to (4,3) is 4x3 at 1,1.
_tid[0] += 1
_b = _tid[0]
app.gestures([(_b,) + scr(1, 1)])
app.gestures([(_b,) + scr(4, 3)])
_hx = int((1 - app.vx) * app.cell) + 4    # on the box's top edge
_hy = int((1 - app.vy) * app.cell)
check("the rubber band shows mid-drag, on the overlay",
      ov_alpha(_hx, _hy) == 255, ov_alpha(_hx, _hy))
check("...and the ART is untouched under it",
      app._read_px(1, 1) == exp565(SCOL[1]), app._read_px(1, 1))
app.gestures([])
app.frame()
check("release banks the box, selected",
      app.hbs == [[1, 1, 4, 3]] and app.hb_sel == 0, app.hbs)
check("...listed", app.hb_shown == [0] and len(app.hb_row_ctl) == 1,
      app.hb_shown)
check("...and marked unsaved", app.dirty_doc)

# Offsets are the UNROTATED frame's and may be NEGATIVE — a reach that
# sticks out of the picture — so a drag past the frame's corner is a
# legal box, not a clamped one.
_tid[0] += 1
_b = _tid[0]
app.gestures([(_b,) + scr(-2, -1)])
app.gestures([(_b,) + scr(0, 0)])
app.gestures([])
app.frame()
check("a box may hang past the frame — negative offsets kept",
      app.hbs[1] == [-2, -1, 3, 2] and app.hb_sel == 1, app.hbs)

# A TAP on the grid selects the box under the finger.
_tid[0] += 1
_b = _tid[0]
app.gestures([(_b,) + scr(2, 2)])
app.gestures([])
app.frame()
check("a tap on the grid selects the box under it", app.hb_sel == 0,
      app.hb_sel)

# ...and a tap on a LIST row, through the real dispatch — a handler on
# the row's background rect would look identical in a screenshot and
# be dead under a finger.
_r = [r for r in app.hb_row_ctl if r[0] == 1][0]
tap(_r[1] + _r[3] // 2, _r[2] + _r[4] // 2)
check("tapping a row selects that box", app.hb_sel == 1, app.hb_sel)

# Nudge and resize, a pixel a tap, on the selected box.
for _n in ("x+", "w+", "h-"):
    _r = app.hb_ctl[_n]
    tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("the buttons nudge and resize the selected box",
      app.hbs[1] == [-1, -1, 4, 1], app.hbs[1])

# SAVE writes the chunk — the whole point — and anim reads it back.
app.save()
with open(DRAWER + "/hb.png", "rb") as f:
    hb_png = f.read()
check("save writes the Hitboxes chunk anim reads back",
      anim.hitboxes(hb_png) == [(1, 1, 4, 3), (-1, -1, 4, 1)],
      anim.hitboxes(hb_png))
check("...on a picture that is still an ordinary still",
      anim.info(hb_png) is None)

app.open_file(DRAWER + "/hb.png")
check("re-opening the file loads them back",
      app.hbs == [[1, 1, 4, 3], [-1, -1, 4, 1]] and app.hb_sel == 0,
      app.hbs)
app.render()
_hx = int((1 - app.vx) * app.cell) + 4
_hy = int((1 - app.vy) * app.cell)
check("the outlines stand on the overlay at this zoom",
      ov_alpha(_hx, _hy) == 255, ov_alpha(_hx, _hy))
app.tabs.value = 1
app.frame()
check("leaving the tab takes them down", ov_alpha(_hx, _hy) == 0,
      ov_alpha(_hx, _hy))
app.tabs.value = 3
app.frame()
check("...and coming back puts them up", ov_alpha(_hx, _hy) == 255,
      ov_alpha(_hx, _hy))

# Delete both; an empty list REMOVES the chunk on the next save.
_r = app.hb_ctl["delete"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("delete empties the list", app.hbs == [] and app.hb_sel is None,
      app.hbs)
app.save()
with open(DRAWER + "/hb.png", "rb") as f:
    hb_png = f.read()
check("an empty list removes the chunk outright",
      anim.hitboxes(hb_png) == [] and b"Hitboxes" not in hb_png)

# The ceiling is surfer's own 32 — the 33rd is refused with a sentence,
# not silently dropped.
app.hbs = [[0, 0, 1, 1] for _ in range(pixie.MAX_HB)]
app.hb_sel = 0
app.hb_first = 0
app.build_hb_rows()
_tid[0] += 1
_b = _tid[0]
app.gestures([(_b,) + scr(5, 5)])
app.gestures([(_b,) + scr(6, 6)])
app.gestures([])
app.frame()
check("32 boxes is the ceiling — the 33rd is refused",
      len(app.hbs) == pixie.MAX_HB and "ceiling" in app.note_text,
      (len(app.hbs), app.note_text))

# ---------------------------------------------------------------- teardown
# The failure this guards against has NO traceback: a sprite outliving
# its image draws from freed memory and MicroPython exits with status 0.
for _ in range(3):
    surfer.tick()
app.ui.quit()
for _ in range(3):
    surfer.tick()
check("quitting frees the pictures and the machine lives", True)

print()
if fails:
    print("FAIL: %d — %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("OK → pixie shows the right pixels in the right cells")
