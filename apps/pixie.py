"""pixie — a pixel image editor.

    import pixie                     # or Files ..., or atlas's Edit button

Two views of one image, side by side, which is the arrangement every
pixel editor has settled on: the WHOLE picture on the LEFT, so you can
see what you are making — at 1:1 where it fits and scaled DOWN to fit
where it does not, because a pane that clips lies about how much
picture there is (the bird sheet's crop landed exactly on cell
boundaries, and ten frames read as eight with nothing visibly cut off
to say otherwise) — and a zoomed GRID on the right, most of the
screen, where a pixel is big enough to put a finger on. Two fingers
pinch the grid, one finger pans it.

The left column is TABS — **Edit** first and DEFAULT, because pixie
is an editor and the tab you land on should hold the tools; then
**Animation**, the reference view with the Play and Cels buttons and
the cel strip; then **Canvas**; then **Hitboxes**, the file's
collision boxes (its own section below). **Edit** is the tool palette
— piskel's shape (pen, mirror pen, bucket, eraser, line, rectangle,
ellipse, hand, dropper, lighten; pen sizes 1..4 drawn as squares of
the selected ink; a colour picker and an ink pair with swap);
**Canvas** is the document's shape — width and height apply to EVERY
frame (a strip whose cels disagree about their size is not a strip),
and so does `trim to ink`, which crops the transparent edges away by
the UNION box over every cel, while rotate and mirror act on the
frame you are ON, in place, which is what an animation wants; the
destructive group (45, -45) is nearest-neighbour and says so in its
name.
On the Edit tab a one-finger drag IS the tool — `hand` gives it back
to panning, and the two-finger pinch still zooms either way. Drawing
is per-pixel
through the art's BUFFER, and that is forced rather than chosen: blit
composites (it cannot write "transparent here") and fill carries no
alpha, so bytes are the only honest way to put one pixel down or take
one away. Every write lands in `flat` in the same breath, so the grid,
the pane and the strip's thumbnails all follow a stroke live. Shapes
RUBBER-BAND — the preview draws in flat, which both zoom paths read,
following the finger and restoring what it covered — and commit on
release; the zoom floats on the grid's bottom-right corner. SELECT is
a marching-ants rectangle — two SCREEN pixels thick at any zoom, on
its own overlay, snapped to source-pixel bounds, animated — with
cut/copy/paste (a paste is aimed by selecting its destination; the
clipboard survives cel and document changes, which is how art moves
between frames); piskel's lasso, shape-select, dither and colour-swap
bucket are not here yet.

**THE HANDOVER FROM atlas IS THROUGH `appdata`**, not through an import:
the two are separate screens with separate lifetimes, and a module-level
handshake would tie pixie's startup to atlas still being alive. atlas
writes the path, name and the service to fetch it from; pixie comes up
the same whether atlas is still running, has quit, or was never open.

## Why there are two ways to draw the grid

The zoom runs from a cell of 1 px — the image at native resolution,
which is the floor the spec asks for — to `MAX_CELL`, a cell you can put
a finger on. That is a range of ~50x, and no single primitive covers it
well:

- **Under `BAKE_CELL` the grid is ONE SCALED SPRITE** of the image, with
  `set_src` picking the visible window and `scale` doing the enlarging.
  It costs the app nothing per frame — the compositor's own transform
  path, the PPA's SRM block on the device — which is what makes a pinch
  at low zoom real-time however big the image is. There are no grid
  LINES down there and there is no room for any: a 1 px rule inside a
  4 px cell is a quarter of the cell.
- **At or above it the grid is BAKED, one `img.fill()` per pixel**, into
  a viewport-sized image, each cell a pixel short of its pitch so the
  background shows through as the grid. That gives exact rectangles —
  not whatever the hal's scaler does with a fractional factor — the
  lines for free, and it is the shape editing wants: setting one pixel
  is one `fill` into the same canvas.

The reason the split works is that **the work is inversely proportional
to the square of the cell**: the baked path only runs where there are
few cells to bake. Measured on the desktop, a 512x502 grid box:

| cell | cells baked | bake |
|---|---|---|
| 1 | 257,024 | 24 ms |
| 10 | 2,550 | 0.25 ms |
| 24 | 441 | 0.05 ms |
| 48 | 121 | 0.02 ms |

The device is some tens of times slower than that, which is what puts
the threshold at 10 rather than at 4: ~2,500 fills is a bake it can
afford on the frame a finger moves, and 17,000 (cell 4) is not.

**And the obvious speed-up for the bake is SLOWER.** An Image supports
the buffer protocol, so the tempting trick is to build one zoomed row as
bytes and slice-assign it into `cell` destination rows — many fewer
Python operations. Measured over the same picture it took **2.43 ms
against 0.70**: `img.fill()` is one C call that already knows how to
write a rectangle, and building the row in Python costs more than the
call it saves. Left here because it is a trap worth only falling into
once.

## Two more things that are not obvious

**The image is FLATTENED once, at load.** A PNG with alpha decodes to
ARGB8888, and both views want transparency to read as the usual
checkerboard — so `flatten()` bakes checks and composites the picture
over them into an opaque RGB565 image, and everything downstream reads
2-byte pixels with no blending anywhere. The original is kept beside it
because the true alpha is what an EDITOR will need.

## An animation is N cels of one strip, and the strip IS the file

A picture pixie opens may be an ANIMATED ASSET — see python/anim.py for
the format, which is one PNG with the frames side by side and the counts
in a tEXt chunk. Two things follow for the editor:

- **`self.art` is the truth and `self.flat` is the view.** The art is
  ARGB8888, holds the real alpha, and is what `save()` encodes; the flat
  copy is that composited over a checkerboard in RGB565, which is what
  both panes read so transparency looks the same at every zoom and the
  bake can take a pixel as two bytes with no blending in Python.
- **Everything downstream works in FRAME coordinates.** The grid pans
  and clamps inside one cel, and only the read reaches into the strip,
  at `frame * fw`. A viewer that let you pan off the end of a cel into
  its neighbour would be showing you two drawings at once.

A NEW FRAME IS A COPY of the one you are on, because that is how cel
animation is actually drawn — you keep what is the same and change what
moves. It is also the only way to make an animation here at all until
there is a brush: duplicate, then edit.

## A foreign sheet becomes an animation by SAYING SO

Piskel and its relatives export an animation as frames side by side in
one PNG with no metadata anywhere — which is anim.py's layout exactly,
minus the one fact that cannot be recovered from the pixels: the count.
`Cels` opens a sheet offering the counts that cut the width EVENLY
(anim.py derives the frame width from the count, so an uneven cut would
leave a sliver of pixels no cel owns), plus the fps; pick one and Save
writes the Animation chunk, and the file plays in `art.node()`
everywhere. pixie never slices on its own: a 4:1 landscape drawing and
a four-frame walk cycle are the same pixels, and only a person knows
which — the most it does is a one-line hint when the width is an exact
multiple of the height, which is a suggestion and not a behaviour.

**The panes are IMAGES, not nodes.** The native view has a rectangle on
it showing what the grid is looking at, and a rect cannot be resized
(`n.w` is read-only — rally's note), so an outline made of nodes would
have to be destroyed and rebuilt on every frame of a drag. It is four
`fill`s into the pane's own canvas instead, over one `blit` of the
picture, and the node count does not move.

## Hitboxes are the file's, drawn here

The fourth tab edits the OTHER thing a picture can carry: its collision
boxes, the `Hitboxes` tEXt chunk beside the `Animation` one (anim.py's
format, applied by `art.node()` at runtime). They are per FILE — every
cel shares them, sprite.hitboxes' own contract — and their offsets live
in the unrotated frame, where negative and past-the-edge are LEGAL: a
reach that sticks out of the picture. That legality is why the outlines
ride the selection band's screen-space overlay rather than `flat`: flat
only covers the frame's own pixels, and a box hanging past the edge
would simply not draw in it. A drag on the grid rubber-bands a new box,
a tap on the grid or on the list selects one, the tab's buttons nudge
and resize it a pixel a tap, and Save writes the chunk — an empty list
REMOVES it, so a picture with no boxes reads like one that never had
any.
"""
import binascii
import json
import math
import os

import surfer

import anim
import fs
import net
import ui

try:
    import pixie_icons           # piskel's tool art, baked by the
except ImportError:              # generator — text labels without it,
    pixie_icons = None           # the taskbar's fallback rule

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen

BAR_H = F(44)

# THE LEFT COLUMN SITS UNDER TABS — Frame (the whole-cel view and the
# strip) and Edit (the tool palette) — and the STRIP ROW SIZED IT:
# `< [cel][cel] > [new copy][delete]` with no whitespace to spare is
# 332 px, and the grid got back everything the column gave up. The
# picture being edited is worth more room than the reference view.
TAB_X, TAB_Y = F(8), BAR_H + F(4)
TAB_H = F(32)
PG = F(44)                 # a strip stepper: 6.6 mm on the panel
CELW = F(56)               # a cel button, and the two word buttons
GAP = F(4)
NAT_W = 2 * PG + 4 * CELW + 5 * GAP     # 332 — the strip row IS the width
LEFT_W = NAT_W + F(4)
PAGE_H = H - TAB_Y - TAB_H - F(4)
# A tabs page is a group at (TAB_X, TAB_Y + TAB_H); everything inside
# is PAGE-RELATIVE, and this pair is how a recorded control rect gets
# back to screen coordinates for a test's finger.
PAGE_OX, PAGE_OY = TAB_X, TAB_Y + TAB_H

BOX_X, BOX_Y = TAB_X + LEFT_W + F(8), BAR_H
BOX_W, BOX_H = W - BOX_X, H - BAR_H

# The Animation page: the native pane, a Play/Cels row, the strip,
# then two caption lines. The strip is 60 px because a thumbnail you
# pick a cel with is a button: 9.0 mm on the 169 dpi panel, past
# Google's floor.
STRIP_H = F(60)
CAP_H = F(42)
ROW_H = F(40)              # the Play / Cels row between pane and strip
NAT_X, NAT_Y = F(2), F(4)
NAT_H = PAGE_H - NAT_Y - ROW_H - F(4) - STRIP_H - CAP_H - F(12)
ROW_Y = NAT_Y + NAT_H + F(4)
STRIP_Y = ROW_Y + ROW_H + F(4)
CAP_Y = STRIP_Y + STRIP_H + F(2)  # the caption sits UNDER the strip
THUMB = F(44)              # the picture inside a strip button

# The Canvas page: a document is resized, rotated and mirrored as a
# WHOLE — every cel of it — so the controls live on their own tab
# rather than pretending to be per-frame.
CV_MAX = 512             # a side, in pixels; frames multiply the width

# Undo keeps whole-CEL snapshots — every Edit tool acts inside one cel,
# the bucket included, so a cel is the natural unit and the restore is
# one memcpy-shaped loop. Twelve deep: a 64x64 cel is 16 KB a step, and
# even the CV_MAX worst case stays inside what the machine can carry
# for a button that saves a drawing.
UNDO_MAX = 12

# The status plate over the grid box. 48 rather than 34 because it can
# now carry BUTTONS — a destructive op offers Revert there — and nothing
# in this machine puts a control under 40 px on purpose: 42 is 6.3 mm on
# the 169 dpi panel, the editor dialog's row and rally's badge. A plate
# that changed height with its contents would mean two of them, since a
# rect cannot be resized.
NOTE_H = F(48)
NOTE_BTN = F(42)           # the X and the Revert, inside it
NOTE_REV_W = F(104)
NOTE_MS = 3500           # ...and how long a timed message stays up

# A cell you can hit. The panel is 1024x600 over 7 inches — 169 dpi, so a
# pixel is 0.15 mm — and 48 px is 7.2 mm, past Apple's 6.9 mm floor and
# most of Google's 9. The desktop window is always coarser than the glass,
# so a mouse is no evidence either way; the task bar's note has the whole
# argument. The floor is 1: the image at its own resolution, in the box.
MIN_CELL, MAX_CELL = 1, 48
BAKE_CELL = 10                    # at or above this the grid is baked

# The most cels one asset may hold. It is the same number the Kenney
# baker refuses past, and for the same reason: an animation longer than
# this is a sprite SHEET somebody has mislabelled, and a strip of 200
# frames is an image no panel wants to hold.
MAX_FRAMES = 24

# The Hitboxes tab. HB_TAB is the strip index; MAX_HB is surfer's own
# per-node ceiling (sprite.hitboxes holds at most 32), so a file this
# writes never carries more than art.node() can apply.
HB_TAB = 3
MAX_HB = 32
HB_ROW_H = F(34)           # a list row — full column width, so the touch
HB_SHOW = 6              # target is the 328 px of the row, not its height
HB_ROWS_Y = F(46)

C_BG = surfer.rgb(18, 22, 30)
C_TOP = surfer.rgb(38, 48, 66)
C_VOID = surfer.rgb(12, 14, 20)   # the box, where the image is not
# WHAT SHOWS BETWEEN BAKED CELLS, and it has to be MID. It was a dark
# slate, which reads perfectly against Kenney's cyan and disappears
# completely inside the ship's navy cockpit — a solid dark block with no
# grid in it at all, on the very art the grid is there to separate. No
# single colour contrasts with everything, but a middling one is the
# only kind that contrasts with BOTH ends, so the line is legible over
# dark pixels and light ones and merely quiet over grey.
C_GRID = surfer.rgb(128, 132, 146)
C_PANE = surfer.rgb(26, 30, 40)
C_TEXT = surfer.rgb(226, 232, 240)
C_DIM = surfer.rgb(148, 163, 184)
C_ACC = surfer.rgb(252, 211, 77)
C_MARK = surfer.rgb(252, 211, 77)  # the viewport outline on the native pane
C_CHK_A = surfer.rgb(150, 150, 158)
C_CHK_B = surfer.rgb(108, 108, 118)
C_SEL = surfer.rgb(64, 92, 148)   # the selected tool's plate
C_WARN = surfer.rgb(198, 64, 64)  # Revert: the one button that undoes
# The hitbox outlines, as the overlay's ARGB bytes (little-endian BGRA).
# Green for a box and the accent for the one the controls act on —
# SOLID rather than marching, because the ants mean "about to act on
# these pixels" and a hitbox is a fact about the file.
HB_BOXB = b"\x40\xe0\x40\xff"
HB_SELB = b"\x4d\xd3\xfc\xff"     # C_ACC's 252,211,77

# THE SAME SERVICE ATLAS USES, and it has to be spelled the same: this
# is only the FALLBACK — a handover carries `server` — but the URL it
# held answered 404 `Application not found`, so the fallback was a dead
# address nobody could have noticed, since every real handover overrode
# it. atlas.SERVER is not imported because importing atlas presents it.
SERVER = "https://asset-search-production-a7df.up.railway.app"

# What surfer.image() can decode. Everything else is listed in the dialog
# — you should be able to see the file is there — and is inert, the
# editor's Files rule.
IMG_EXT = (".png",)


def is_image(name):
    dot = name.rfind(".")
    if dot < 0:
        return False
    ext = name[dot:].lower()
    for e in IMG_EXT:            # MicroPython's endswith takes no tuple
        if ext == e:
            return True
    return False


def _deg(d):
    """An angle for a status line. `%g` because the free-rotate field
    takes floats and the three buttons do not: 315 stays 315 rather
    than becoming 315.0, and 22.5 keeps the half nobody typed by
    accident."""
    return "%g" % d


def check_size(img):
    """How big a transparency check is, IN SOURCE PIXELS.

    The checks are baked into the picture rather than laid under it on
    the screen, so they ZOOM WITH IT — and the usual 8 px check is then
    384 px across at the biggest cell, which is wider than half the box.
    A whole screenful lands inside ONE check, transparency stops reading
    as transparency and looks like a grey area somebody painted.

    Two source pixels is the size that still reads as a checkerboard
    right up at the top of the zoom, and 2 px checks cost `w*h/4` fills
    at load — 30k for a 400x300, which is milliseconds here and a tenth
    of a second on the board. So a big picture takes the coarse check
    instead: it is one you look at zoomed OUT, where a fine check is a
    dither anyway."""
    return 2 if img.w * img.h <= 65536 else 8


def flatten(img):
    """The picture over a transparency checkerboard, opaque RGB565.

    Both views read this rather than the decoded PNG, so alpha reads the
    same at every zoom and the bake below can take a pixel as two bytes
    with no blending in Python. `blit` alpha-composites, so the checks
    only have to be laid down first."""
    out = surfer.image_new(img.w, img.h)
    k = check_size(img)
    for y in range(0, img.h, k):
        row = (y // k) & 1
        for x in range(0, img.w, k):
            out.fill(C_CHK_B if ((x // k) & 1) ^ row else C_CHK_A, x, y, k, k)
    out.blit(img, 0, 0)
    return out


# ---------------------------------------------------------------- Files

# The dialog is `ui.pick` now. Its geometry, rows, icons, scrim and the
# whole tap-then-OK dance were a copy of edit.py's down to the comment
# wording — and atlas and world had two more copies again. What is left
# here is the one thing that is pixie's: which files it can open.


class Pixie(ui.App):
    def __init__(self):
        # Several pictures open at once, one pixie each — multi, with
        # the file's name on the bar's second line (set in adopt(), the
        # one door every document comes through).
        super().__init__(multi=True)

    def build(self):
        self.art = None           # the DOCUMENT: ARGB, real alpha, saved
        self.flat = None          # ...over a checkerboard, opaque RGB565
        self.nat = None           # ...downscaled so a cel FITS the native
        self.nat_s = 1.0          # pane, None while flat already does
        self.frames = 1           # cels in the strip
        self.fw = self.fh = 0     # one cel
        self.cel = 0              # the cel being edited. NOT `frame`:
        # that is one of ui.App's six reserved names (the hook this
        # app's own frame() is), and shadowing it makes the host call
        # an integer once a frame. Caught by the test suite doing
        # exactly that — `TypeError: 'int' object isn't callable`.
        self.meta = {}            # fps / loop / anchor, straight from the file
        self.path = ""            # where save() writes
        self.dirty_doc = False    # edited since the last save
        self.thumbs = []          # the frame strip's nodes
        self.thumb_sprites = []   # ...the sprites among them, to damage
        self.strip_first = 0      # first cel the strip is showing
        self.strip_shown = []     # ...and which, for a test to read back
        self.strip_ctl = {}       # "<" ">" "copy" "delete" -> (x,y,w,h)
        # The Edit tab: piskel's shape, tulip's parts. `amv` is a
        # writable view of the ART (drawing is per-pixel through the
        # buffer protocol — blit composites and fill has no alpha, so
        # neither can write "transparent here"), and every edit updates
        # `flat` in the same breath so both panes and the thumbs follow.
        self.tool = "pen"
        self.pen = 1              # brush size, 1..4 px
        self.ink = (0, 0, 0, 255)         # primary, RGBA
        self.ink2 = (0, 0, 0, 0)          # secondary — transparent
        self.stroke = None        # {"a": (sx, sy), "b": (sx, sy)}
        self.px_dirty = False     # pixels changed this frame
        self.undo_stack = []      # (cel, (fw, fh), bytes) — see UNDO_MAX
        self.snap = None          # the cel as it was when a stroke began
        self.touched = False      # ...and whether the stroke changed it
        self.pvu = []             # flat bytes a shape PREVIEW covered
        self.sel = None           # (x0, y0, x1, y1), cel coords
        self.sel_mask = None      # lasso: bytes, 1 = inside, rect-sized
        self.sel_path = None      # ...and the drawn loop, for the band
        self.clip = None          # (w, h, ARGB bytes) — survives docs
        self.ov = None            # the band's screen-space overlay
        self.ovsp = None
        self.ov_spans = []        # what the last band draw wrote
        self.ov_zero = bytes(4 * BOX_W)       # one overlay row of clear
        self.ants = 0             # the march's phase
        self.amv = None           # memoryview of art
        self.chk = 2              # the checker pitch flat was baked with
        self.tool_ctl = {}        # palette rects, for a test's finger
        self.tool_rects = {}      # tool -> plate rect (recoloured)
        self.size_rects = {}      # size -> plate rect
        self.sw_a = self.sw_b = None      # the two colour swatches
        self.size_dots = {}       # size -> the ink square on its button
        self.icon_img = None      # piskel's tool atlas, decoded once
        self.icon_sprites = []    # ...and who is drawing from it
        self.anim_ctl = {}        # Play/Cels rects, for a test's finger
        self.cv_w = self.cv_h = None      # the Canvas tab's two fields
        self.cv_ang = None                # ...and the free-rotate angle
        self.note_undo = None      # (doc_gen, fn) while Revert is offered
        self.note_ctl = {}         # the plate's buttons, for a test's finger
        self.bar_ctl = {}          # ...and the top bar's drawn one
        self.note_x = self.note_rev = None
        # WHETHER THE TWO BUTTONS ARE UP. `hidden` is write-only on a
        # node, so what was drawn is remembered rather than read back —
        # taskbar.layout()'s answer to the same problem.
        self.note_acts = False
        # WHICH PICTURE IS OPEN, as a number. A pending Revert holds
        # pixels belonging to ONE document, and the shape check alone
        # cannot tell a 64x64 from another 64x64.
        self.doc_gen = 0
        self.cv_focus = None      # ...and which one the keys feed
        self.cv_ctl = {}          # Canvas controls, for a test's finger
        # The Hitboxes tab: the file's collision boxes, [x, y, w, h]
        # each — LISTS, because the buttons nudge them in place.
        self.hbs = []
        self.hb_sel = None        # which one the controls act on
        self.hb_drag = None       # a box being dragged out on the grid
        self.hb_first = 0         # first row the list window shows
        self.hb_rows = []         # the list's nodes, torn down per build
        self.hb_shown = []        # ...and which boxes, for a test
        self.hb_row_ctl = []      # (i, x, y, w, h) per row, screen coords
        self.hb_ctl = {}          # the tab's buttons, for a test's finger
        self.hb_count = None      # the count line — a label is write-only
        self._last_tab = 0        # the outlines follow the tab, and
        # nothing else notices a tab change: frame() watches this
        self.play = None          # the filmstrip that previews it
        self.playing = False
        self.pending = None       # what a strip button asked for
        self.pmv = None           # a memoryview of flat, for the bake
        self.pstride = 0
        self.zsp = None           # the scaled-sprite grid (low zoom)
        self.name = ""
        self.zoom = 1.0           # continuous, so a pinch feels smooth
        self.cell = 1             # ...snapped, so a pixel is a rectangle
        self.vx = 0.0             # source coords at the box's top-left
        self.vy = 0.0
        self.mode = None          # "scale" | "bake"
        # What the box last DREW. `hidden` is write-only on a surfer node
        # and nodes cannot be walked from Python, so a switch that left
        # both sprites showing would be invisible to any test — the same
        # problem `taskbar.layout()` exists to answer.
        self.shown = ()
        self.dirty = True
        self.busy = None          # an in-flight net.Request
        self.own = []             # contacts that started inside the box
        self.skip = []            # ...and contacts that did not
        self.g1 = None            # one-finger anchor
        self.g2 = None            # two-finger anchor
        # The Cels sheet — the modal that slices a foreign sprite sheet.
        # The app says what it drew (`sheet_rows`, `sheet_ctl`), because
        # surfer nodes cannot be walked from Python and a test that
        # recomputed the layout would only ever agree with itself.
        self.sheet = []           # [scrim, panel] while it is up
        self.sheet_rows = []      # (count, x, y, w, h) per count button
        self.sheet_ctl = {}       # "fps-"/"fps+"/"done" -> (x, y, w, h)
        self.sheet_fps = None     # the live fps readout label
        self.sheet_fps_cx = 0     # ...and where its centre belongs
        # Save As — the other tenant of the same modal slot. One panel
        # at a time, so `sheet` and its gating serve both.
        self.sas_name = None      # the name textinput while it is up
        self.sas_where = None     # the label naming the destination
        self.sas_note = None      # the panel's own status line
        self.sas_note_text = ""   # ...readable, a label is write-only
        self.sas_dir = ""         # where save will write
        self.sas_armed = False    # "exists - save again to replace"
        self.note_text = ""       # what say() last said — a label is
        # write-only, so the sentence somebody reads is kept beside it
        self.note_t = None        # the timer that takes it down again

        root = self.ui
        root.add(surfer.rect(0, 0, W, H, C_BG))
        root.add(surfer.rect(0, 0, W, BAR_H, C_TOP))

        nw = surfer.button(F(10), F(6), F(70), F(32), "New")
        nw.callback = lambda _v: self.ask("new")
        root.add(nw)
        files = surfer.button(F(88), F(6), F(110), F(32), "Files")
        files.callback = lambda _v: self.ask_files()
        root.add(files)
        sv = surfer.button(F(206), F(6), F(80), F(32), "Save")
        sv.callback = lambda _v: self.ask("save")
        root.add(sv)
        sa = surfer.button(F(294), F(6), F(96), F(32), "Save as")
        sa.callback = lambda _v: self.ask("saveas")
        root.add(sa)
        # REVERT IS RED AND IT IS LAST, after the three that WRITE. It
        # throws away everything since the last save, so it is drawn
        # rather than a surfer button (whose style is baked art and has
        # no colour) and it asks before it acts — the only control in
        # this bar that can lose work rather than keep it.
        self._flat_btn(root, F(398), F(6), F(96), F(32), "Revert", C_WARN,
                       "revert", ctl=self.bar_ctl)

        self.head = surfer.label("pixie", F(506), F(12), C_TEXT, ui.FONT_MID)
        root.add(self.head)

        # THE LEFT COLUMN IS TABS — Animation, Edit, Canvas. The widget
        # owns the showing and hiding (settings' rule: `hidden` is
        # write-only, so a hand-rolled page switch keeps a shadow and
        # gets it wrong).
        # EDIT FIRST AND DEFAULT: pixie is an editor, and the tab you
        # land on should hold the tools.
        self.tabs = surfer.tabs(TAB_X, TAB_Y, LEFT_W, TAB_H + PAGE_H,
                                ("Edit", "Animation", "Canvas", "Hitboxes"),
                                TAB_H, C_TOP, C_BG)
        root.add(self.tabs)
        ep = self.epage = self.tabs.page(0)
        fp = self.fpage = self.tabs.page(1)
        cp_ = self.cpage = self.tabs.page(2)
        hp = self.hpage = self.tabs.page(HB_TAB)
        fp.add(surfer.rect(0, 0, LEFT_W, PAGE_H, C_BG))
        ep.add(surfer.rect(0, 0, LEFT_W, PAGE_H, C_BG))
        cp_.add(surfer.rect(0, 0, LEFT_W, PAGE_H, C_BG))
        hp.add(surfer.rect(0, 0, LEFT_W, PAGE_H, C_BG))

        # The native pane is one IMAGE — the picture and the rectangle
        # showing where the grid is looking, both baked into it, because
        # a rect node cannot be resized and an outline of nodes would be
        # rebuilt on every frame of a drag. Page-relative, like the
        # whole Frame page.
        fp.add(surfer.rect(NAT_X - 2, NAT_Y - 2, NAT_W + 4, NAT_H + 4,
                           C_GRID))
        self.pane = surfer.image_new(NAT_W, NAT_H)
        self.pane.fill(C_PANE)
        self.psp = surfer.sprite(self.pane, NAT_X, NAT_Y)
        fp.add(self.psp)
        # The preview sits OVER the native pane and is hidden until you
        # press Play: the same picture, the same place, one of the two
        # showing. A clipped group, so a big cel cannot spill.
        self.preview = surfer.group(NAT_X, NAT_Y)
        self.preview.set_clip(NAT_W, NAT_H)
        fp.add(self.preview)

        # Play and Cels belong to the ANIMATION, so they live on its
        # page — between the pane they act on and the strip they serve —
        # rather than in the top bar among the file operations.
        self.anim_ctl = {}
        pl = surfer.button(NAT_X, ROW_Y, F(120), ROW_H, "Play")
        pl.callback = lambda _v: self.ask("play")
        fp.add(pl)
        self.anim_ctl["play"] = (PAGE_OX + NAT_X, PAGE_OY + ROW_Y,
                                 F(120), ROW_H)
        cl = surfer.button(NAT_X + F(128), ROW_Y, F(120), ROW_H, "Cels")
        cl.callback = lambda _v: self.ask("cels")
        fp.add(cl)
        self.anim_ctl["cels"] = (PAGE_OX + NAT_X + F(128), PAGE_OY + ROW_Y,
                                 F(120), ROW_H)

        self.cap = surfer.label("nothing open", NAT_X, CAP_Y,
                                C_DIM, ui.FONT_SMALL)
        fp.add(self.cap)
        # WHAT MOVES IT, said out loud, and it earned its place the hard
        # way: the first thing anyone does is drag, the picture opens
        # FITTING the box, and a picture that fits has nowhere to pan —
        # so the first gesture correctly does nothing and reads exactly
        # like an app that is broken. The line says which of the two
        # states you are in, and it names the keys, which is the whole
        # answer on a laptop: surfer feeds `touches()` from DIRECT touch
        # devices only, so a mac trackpad is a mouse and a wheel and a
        # pinch there can never arrive. Its own line, under the caption
        # — the column is too narrow to share one.
        self.hint = surfer.label("", NAT_X, CAP_Y + F(20), C_DIM,
                                 ui.FONT_SMALL)
        fp.add(self.hint)

        self.build_tools()
        self.build_canvas()
        self.build_hitboxes()
        # THE ANTS MARCH on an app timer: suspended backgrounded, dead
        # on quit, and only doing work while a selection is up.
        self.ui.every(120, self._ants_tick)

        # The grid box. A CLIPPED GROUP, so the scaled sprite can hang off
        # both edges by a sub-cell offset and still be drawn only inside
        # the box — that offset is what makes panning smooth rather than
        # stepping a whole source pixel at a time.
        self.box = surfer.group(BOX_X, BOX_Y)
        self.box.set_clip(BOX_W, BOX_H)
        root.add(self.box)
        self.canvas = surfer.image_new(BOX_W, BOX_H)
        self.canvas.fill(C_VOID)
        self.bsp = surfer.sprite(self.canvas, 0, 0)
        self.box.add(self.bsp)

        # THE ZOOM FLOATS on the picture it zooms, bottom right — where
        # a thumb already is, and where +/- reads as "of this". Added
        # AFTER the box so they draw over it; the repaint they cost the
        # box is two small rects, not the bar's every-frame tax.
        self.zoom_ctl = {}
        zw, zh = F(46), F(40)
        zx, zy = W - F(108), H - F(48)
        zo = surfer.button(zx, zy, zw, zh, "-")
        zo.callback = lambda _v: self.nudge(-1)
        root.add(zo)
        self.zoom_ctl["-"] = (zx, zy, zw, zh)
        zx = W - F(56)
        zi = surfer.button(zx, zy, zw, zh, "+")
        zi.callback = lambda _v: self.nudge(1)
        root.add(zi)
        self.zoom_ctl["+"] = (zx, zy, zw, zh)

        # THE STATUS LINE SITS ON A PLATE, because it sits OVER THE
        # PICTURE: dim grey straight onto the grid disappears the moment
        # the art behind it is dark, and "saved" you cannot read is
        # "saved" that did not happen. Known bg, bright ink, clipped so
        # a long sentence is cut at the plate instead of spilling past
        # it — and it hides ITSELF a few seconds later (`ui.after`, so
        # it freezes backgrounded like everything else). `hold=True`
        # keeps the ones that are the screen's only guidance.
        self.note_g = surfer.group(BOX_X + F(12), BOX_Y + F(12))
        self.note_g.set_clip(BOX_W - F(24), NOTE_H)
        self.note_g.add(surfer.rect(0, 0, BOX_W - F(24), NOTE_H, C_GRID))
        self.note_g.add(surfer.rect(1, 1, BOX_W - F(24) - 2, NOTE_H - 2,
                                    C_TOP))
        self.note = surfer.label("", F(10), (NOTE_H - F(22)) // 2, C_TEXT,
                                 ui.FONT_MID)
        self.note_g.add(self.note)
        # ...AND A DESTRUCTIVE OP GETS TWO BUTTONS ON IT. They are built
        # once and hidden (midicontrol's rule — `hidden` is write-only,
        # so what is up is remembered rather than read back), because a
        # plate rebuilt per message is node churn on something that
        # appears on every save.
        pw = BOX_W - F(24)
        self.note_x = self._note_btn(pw - NOTE_BTN - F(3), "x", NOTE_BTN,
                                     C_PANE, "note_dismiss")
        # "Undo Rotate" rather than "Revert", because the top bar has a
        # Revert and it means something much bigger — the whole file,
        # back to its last save. Two red buttons on one screen must not
        # both be called the same thing.
        self.note_rev = self._note_btn(pw - NOTE_BTN - F(7) - NOTE_REV_W,
                                       "Undo Rotate", NOTE_REV_W, C_WARN,
                                       "note_revert")
        self.note_g.hidden = True
        root.add(self.note_g)

        self.start()

    # ---- getting an image in
    def start(self):
        """What atlas handed over, or what we were looking at last time.

        ONE file holds both, because they are the same question asked
        twice: `path` is a sprite at a service (what atlas writes) and
        `file` is one on this machine (what the Files dialog writes), and
        whichever was written last is what you were last looking at."""
        hand = self.ui.load_data({}) or {}
        if hand.get("file") and self.open_file(hand["file"]):
            return
        if hand.get("path"):
            self.fetch(hand)
            return
        self.say("Files... to open a picture, or pick one in atlas",
                 hold=True)

    def _flat_btn(self, host, x, y, w, h, lbl, col, ask,
                  ctl=None, ox=0, oy=0):
        """A DRAWN button: a GROUP with the handler on the group, never
        a rect with a label stacked over it — a hit walks UP, so the
        letters would be dead and it looks identical in a screenshot.

        surfer's own button bakes its style, so anything that has to be
        a particular COLOUR has to be drawn; both of this app's red ones
        are. `ox`/`oy` are the host's screen origin, because a control
        rect is reported for a test's finger and a group's coordinates
        are its parent's."""
        g = surfer.group(x, y)
        g.set_clip(w, h)
        g.add(surfer.rect(0, 0, w, h, col))
        t = surfer.label(lbl, 0, (h - F(17)) // 2, C_TEXT, ui.FONT_SMALL)
        t.x_pos = (w - t.w) // 2
        g.add(t)

        def touch(phase, _tx, _ty):
            if phase == surfer.TOUCH_UP:
                self.ask(ask)
        g.on_touch = touch
        host.add(g)
        if ctl is not None:
            ctl[lbl] = (ox + x, oy + y, w, h)
        return g

    def _note_btn(self, x, lbl, w, col, ask):
        """One of the status plate's two, hidden until an op offers it."""
        g = self._flat_btn(self.note_g, x, (NOTE_H - NOTE_BTN) // 2,
                           w, NOTE_BTN, lbl, col, ask,
                           ctl=self.note_ctl, ox=BOX_X + F(12),
                           oy=BOX_Y + F(12))
        g.hidden = True
        return g

    def say(self, s, hold=False, revert=None):
        """A sentence on the plate. Timed by default; `hold=True` for a
        message that IS the screen's guidance (an empty pixie's "Files...
        to open", a fetch in flight) and goes away only when something
        replaces it.

        **`revert` IS AN OFFER, AND AN OFFER MAY NOT TIME OUT.** Pass a
        callable and the plate holds until it is answered, wearing an X
        and a red Revert. That is what a DESTRUCTIVE op needs and the
        four-second timer cannot give: a 45-degree turn drops and
        doubles pixels, `_replace_art` clears the undo stack under it,
        and by the time you have looked at the result the sentence
        telling you what happened has gone.

        It is stamped with the DOCUMENT it belongs to, because the
        pixels it would put back are this picture's: opening another
        one of the same shape and then tapping Revert would otherwise
        paste the old drawing into the new."""
        self.note_text = s
        self.note.set_text(s)
        self.note_g.hidden = False
        self.note_undo = (self.doc_gen, revert) if revert else None
        self.note_acts = revert is not None
        self.note_x.hidden = self.note_rev.hidden = revert is None
        if self.note_t is not None:
            self.note_t.cancel()
            self.note_t = None
        if not hold and revert is None:
            self.note_t = self.ui.after(NOTE_MS, self.unsay)

    def unsay(self):
        if self.note_t is not None:
            self.note_t.cancel()
            self.note_t = None
        self.note_g.hidden = True
        self.note_x.hidden = self.note_rev.hidden = True
        self.note_acts = False
        self.note_undo = None
        self.note_text = ""

    def note_revert(self):
        """The plate's red button. It is the OP's own undo, not the
        stroke stack's — a whole-document rebuild clears that stack, so
        by the time this is offered there is nothing in it to pop."""
        u = self.note_undo
        if u is None:
            return
        gen, fn = u
        self.note_undo = None
        if gen != self.doc_gen or not fn():
            self.say("that was a different picture - nothing reverted")
            return
        self.say("reverted")

    def fetch(self, hand):
        """Pull the sprite atlas handed us out of the asset service.

        Later than the call, like everything on net.py: send, say so, let
        the callback land it. `size` is a CEILING on that service, so
        asking for the sprite's own size is asking for it untouched.

        **`anim` is what makes an animation arrive as an animation.** The
        service serves a group as one filmstrip only when asked, because
        friend baking art into a generated app wants a sprite from the
        same path — and without it here, tapping Edit on a walk cycle in
        atlas opened the editor on frame one and nothing else, which is
        exactly how it was reported.

        **`trim` IS OFF, and an editor is the one caller it was never
        for.** The service trims transparent padding by default so a
        grid of sheet art reads evenly — atlas's inspector says
        `(trimmed of transparent padding)` when it did — and that is a
        decision about a picture on a screen. Here it decided the shape
        of somebody's DOCUMENT: Edit on a 128x128 sprite opened an
        84x100 canvas, with no margin to paint into, and Save then
        wrote a different-shaped file from the one atlas had shown. The
        padding is often information rather than waste — it is what
        holds a set of tiles or four rotations of a prop in register,
        and nothing anywhere else records that offset. The `trim to
        ink` button on the Canvas tab is the same crop made HERE, where
        it is a thing you chose to do and can see."""
        server = hand.get("server") or SERVER
        want = max(int(hand.get("w") or 0), int(hand.get("h") or 0)) or 64
        self.name = hand.get("name") or hand.get("path")
        self.say("fetching %s..." % self.name, hold=True)
        try:
            self.busy = net.post(
                server + "/api/assets/pngs",
                body=json.dumps({"paths": [hand["path"]], "size": want,
                                 "anim": True, "trim": False}),
                headers={"Content-Type": "application/json"},
                done=lambda r: self.landed(r, hand["path"]),
                timeout_ms=25000)
        except Exception as e:                            # noqa: BLE001
            self.say("could not ask for it: %s" % e)

    def landed(self, r, path):
        self.busy = None
        if not r.ok:
            self.say("could not fetch it: %s"
                     % (r.error or "status %s" % r.status))
            return
        try:
            b64 = ((r.json() or {}).get("pngs") or {}).get(path)
        except Exception:                                 # noqa: BLE001
            b64 = None
        if not b64:
            self.say("that one did not come back")
            return
        try:
            data = binascii.a2b_base64(b64)
            # READ THE FILE, do not take the caller's word: the frame
            # count is in the bytes and nothing else can supply it. A
            # 240x36 picture is five 48x36 cels or one wide drawing, and
            # only the tEXt chunk says which — so this is the same line
            # open_file uses, and leaving it out was the whole bug.
            info = anim.info(data)
            # ...and give it somewhere to be SAVED. It arrived over a
            # socket, so there is no file behind it; without a path Save
            # can only refuse, and an asset you can edit and not keep is
            # not much of a handover. The name loses the frame number
            # when it is an animation, because the strip is the whole
            # cycle and `walk1` would be a lie about what is in it.
            base = path.rsplit("/", 1)[-1]
            if info:
                stem = base[:-4] if base.endswith(".png") else base
                while stem and stem[-1].isdigit():
                    stem = stem[:-1]
                base = (stem.rstrip("_-") or "anim") + ".png"
            self.path = base
            self.adopt(surfer.image(data), base, info,
                       boxes=anim.hitboxes(data))
            self.say("%s — Save writes it to %s" % (self.name, base))
        except Exception as e:                            # noqa: BLE001
            self.say("could not decode it: %s" % e)

    def open_file(self, path):
        try:
            with open(path, "rb") as f:
                data = f.read()
            img = surfer.image(data)
        except Exception as e:                            # noqa: BLE001
            self.say("could not open %s: %s" % (path, e))
            return False
        self.path = path
        self.adopt(img, path.rsplit("/", 1)[-1], anim.info(data),
                   boxes=anim.hitboxes(data))
        # Remembered, so quitting and coming back opens what you were
        # looking at — and REPLACING what atlas may have left there,
        # because the last thing opened is the answer to "what am I
        # editing".
        self.ui.save_data({"file": path})
        return True

    def adopt(self, img, name, info=None, boxes=None):
        """Take a decoded picture and point everything at it.

        `info` is anim.info() of the bytes it came from — None for an
        ordinary sprite, and the frame count for an animated asset, which
        is the ONE thing that cannot be recovered from the pixels: a
        240x36 image is five 48x36 cels or one wide drawing, and only the
        file says which. `boxes` is anim.hitboxes() of the same bytes,
        the file's other per-picture fact — read by whoever held the
        bytes, because a decoded Image cannot answer for its chunks.

        SPRITES FIRST, THEN IMAGES. A sprite is an image plus a
        rectangle, so one left in the tree after its image is destroyed
        draws from freed memory — and MicroPython exits with status 0 and
        no traceback anywhere."""
        self.drop_art()
        # A NEW PICTURE, so an offer on the plate is about a document
        # that is no longer open: it is WITHDRAWN here rather than left
        # to the stamp check in note_revert, which stays as the guard
        # for a path nobody has thought of. Leaving it up would offer to
        # put one picture's pixels into another of the same shape.
        self.doc_gen += 1
        if self.note_undo is not None:
            self.unsay()
        # THE DOCUMENT IS ALWAYS ARGB, converted at the door: the Edit
        # tab writes pixels with alpha, and one uniform format beats a
        # format test in every drawing call. blit converts (probed).
        if img.format != 1:
            conv = surfer.image_new(img.w, img.h, 1)
            conv.blit(img, 0, 0)
            img.destroy()
            img = conv
        self.art = img
        self.stroke = None
        self._undo_clear()
        self.frames = int((info or {}).get("frames") or 1)
        if self.frames < 1 or img.w // self.frames < 1:
            self.frames = 1
        self.fw = img.w // self.frames
        self.fh = img.h
        self.cel = 0
        self.meta = {"fps": (info or {}).get("fps", 10),
                     "loop": (info or {}).get("loop", 1),
                     "anchor": (info or {}).get("anchor", "bottom")}
        if info and info.get("action"):
            self.meta["action"] = info["action"]
        self.reflatten()
        self.name = name
        self.mode = None
        self.unsay()
        self.dirty_doc = False
        self.head.set_text("pixie — %s" % name)
        # The bar's second line is how two pixies are told apart.
        self.ui.retitle(name)

        self.refit()
        self.build_strip()
        self.dirty = True
        self._cv_fields()
        # The HITBOXES are per FILE — every cel shares them — and lists,
        # because the tab's buttons nudge them in place.
        self.hbs = [list(b) for b in (boxes or [])][:MAX_HB]
        self.hb_sel = 0 if self.hbs else None
        self.hb_drag = None
        self.hb_first = 0
        self.build_hb_rows()
        # A HINT, never a behaviour: a wide picture whose width is an
        # exact multiple of its height is what a sprite sheet usually
        # looks like — Piskel exports one with no metadata anywhere —
        # but it is also what a 4:1 landscape drawing looks like, and
        # only a person knows which. So pixie says the word and slices
        # nothing on its own.
        if (info is None and self.fh
                and self.fw % self.fh == 0
                and 2 <= self.fw // self.fh <= MAX_FRAMES):
            self.say("%d square cells wide - Cels slices it into "
                     "an animation" % (self.fw // self.fh))

    def refit(self):
        """Open showing the WHOLE CEL where it fits, which is what you
        want to see first; a 4000 px sprite starts at native and you
        pinch in. Never past the touch ceiling."""
        fit = min(BOX_W // max(self.fw, 1), BOX_H // max(self.fh, 1))
        self.zoom = float(max(MIN_CELL, min(MAX_CELL, fit)))
        self.recell()
        self.vx = (self.fw - BOX_W / self.cell) / 2.0
        self.vy = (self.fh - BOX_H / self.cell) / 2.0
        self.clamp()

    def drop_art(self):
        """Let go of every picture and everything pointing at one.

        SPRITES FIRST, THEN IMAGES, everywhere — including the strip's
        thumbnails, which are sprites of `flat` and would draw from freed
        memory the moment it went."""
        if self.zsp is not None:
            self.zsp.destroy()
            self.zsp = None
        self.drop_thumbs()
        if self.play is not None:
            self.play.destroy()
            self.play = None
        self.pmv = None
        self.amv = None
        for old in (self.nat, self.flat, self.art):
            if old is not None:
                old.destroy()
        self.nat = self.flat = self.art = None
        self.nat_s = 1.0
        self.stroke = None

    def reflatten(self):
        """Rebuild the view copy from the art, and re-point everything.

        Called whenever the ART changes shape or content — a new frame, a
        load — because `flat` is a derived thing and nothing may be left
        pointing at the old one."""
        if self.zsp is not None:
            self.zsp.destroy()
            self.zsp = None
        if self.play is not None:
            self.play.destroy()
            self.play = None
        self.pmv = None
        if self.nat is not None:
            self.nat.destroy()
            self.nat = None
        if self.flat is not None:
            self.flat.destroy()
        self.flat = flatten(self.art)
        self.pmv = memoryview(self.flat)
        self.pstride = self.flat.stride
        self.amv = memoryview(self.art)
        self.chk = check_size(self.art)
        self.stroke = None
        del self.pvu[:]           # flat is fresh from art: no preview
        # in it, and the saved bytes point into the one just destroyed
        self._drop_sel()
        # THE NATIVE PANE ALWAYS SHOWS THE WHOLE CEL. A cel bigger than
        # the pane used to be blitted 1:1 and clipped — and the bird
        # sheet's crop landed exactly on cell boundaries, so ten frames
        # read as eight with nothing visibly cut off to say otherwise.
        # `nat` is the strip downscaled until one cel fits, made ONCE
        # here (image_scale is the compositor's own transform — the
        # PPA's SRM block on the device) rather than per redraw.
        self.nat_s = 1.0
        if self.fw > NAT_W or self.fh > NAT_H:
            s = min(NAT_W / self.fw, NAT_H / self.fh)
            self.nat = surfer.image_new(max(1, int(self.flat.w * s)),
                                        max(1, int(self.flat.h * s)))
            surfer.image_scale(self.nat, self.flat)
            self.nat_s = self.nat.w / self.flat.w
        self.zsp = surfer.sprite(self.flat, 0, 0)
        self.zsp.hidden = True
        self.box.add(self.zsp)
        if self.ovsp is not None:
            # last added draws last: the band stays above both paths
            self.ovsp.detach()
            self.box.add(self.ovsp)
        # The preview WEARS THE SAME FIT and sits WHERE THE PANE DRAWS,
        # so pressing Play swaps pictures without the picture jumping —
        # it used to sit at the group's corner while the pane centred.
        self.play = surfer.filmstrip(self.flat, self.fw, self.fh, 0, 0)
        self.play.hidden = True
        if self.nat_s < 1.0:
            self.play.scale = self.nat_s
        cw = int(self.fw * self.nat_s)
        ch = int(self.fh * self.nat_s)
        self.play.x_pos = (NAT_W - cw) // 2
        self.play.y_pos = (NAT_H - ch) // 2
        self.preview.add(self.play)
        self.mode = None

    # ---- the frame strip
    def drop_thumbs(self):
        # A WIDGET IS NOT A NODE and has no destroy() of its own — the
        # node it hangs off does, and `.node` is how you reach it. The
        # strip mixes both (cel buttons are groups, the steppers are
        # widgets), so this has to ask.
        for n in self.thumbs:
            (n.node if hasattr(n, "node") else n).destroy()
        del self.thumbs[:]
        del self.thumb_sprites[:]

    def build_strip(self):
        """`< [cel][cel] > [new copy][delete]`, one fixed row — the row
        that SIZED the left column. Two cels show; the steppers walk
        the selection the way [ ] do and the window follows, clamped at
        the ends like a scrollbar at its stop. Every control keeps its
        place whatever the count, so nothing moves under a finger.
        Rebuilt whole rather than patched: it changes only when the
        DOCUMENT changes, which is a keystroke and not a frame."""
        self.drop_thumbs()
        n = self.frames
        show = min(n, 2)
        self.strip_first = min(self.strip_first, max(0, n - show))
        if self.cel < self.strip_first:
            self.strip_first = self.cel
        elif self.cel >= self.strip_first + show:
            self.strip_first = self.cel - show + 1
        self.strip_shown = []
        self.strip_ctl = {}
        host = self.fpage
        bh = STRIP_H - F(4)

        def ctl(name, x, w):
            # SCREEN coordinates: the page is a group at (PAGE_OX,
            # PAGE_OY), and a test's finger works in screen space.
            self.strip_ctl[name] = (PAGE_OX + x, PAGE_OY + STRIP_Y, w, bh)

        x = NAT_X
        for lbl, d in (("<", -1),):
            b = surfer.button(x, STRIP_Y, PG, bh, lbl)
            b.callback = lambda _v, d=d: self.ask("pick", self.cel + d)
            host.add(b)
            self.thumbs.append(b)
            ctl(lbl, x, PG)
        x += PG + GAP
        for k in range(2):
            i = self.strip_first + k
            if i < n:
                g = surfer.group(x, STRIP_Y)
                g.set_clip(CELW, bh)
                host.add(g)
                self.thumbs.append(g)
                g.add(surfer.rect(0, 0, CELW, bh,
                                  C_ACC if i == self.cel else C_PANE))
                sc = min(1.0, float(THUMB) / max(self.fw, self.fh, 1))
                if sc < 1.0 / 16:
                    sc = 1.0 / 16
                sp = surfer.sprite(self.flat, 0, 0)
                sp.set_src(i * self.fw, 0, self.fw, self.fh)
                if sc != 1.0:
                    sp.scale = sc
                sp.x_pos = (CELW - int(self.fw * sc)) // 2
                sp.y_pos = (bh - int(self.fh * sc)) // 2
                g.add(sp)
                self.thumb_sprites.append(sp)
                self.strip_shown.append(i)
                self._pick(g, i)
            x += CELW + GAP
        b = surfer.button(x, STRIP_Y, PG, bh, ">")
        b.callback = lambda _v: self.ask("pick", self.cel + 1)
        host.add(b)
        self.thumbs.append(b)
        ctl(">", x, PG)
        x += PG + GAP
        # ASK, never act: these run inside surfer's touch dispatch and
        # what they do rebuilds the very group being walked. "new copy"
        # is two lines, which surfer's button cannot draw (a legend is
        # one line), so it is a DRAWN button — a group with the handler
        # on the group, the tappable-row rule.
        g = surfer.group(x, STRIP_Y)
        g.set_clip(CELW, bh)
        g.add(surfer.rect(0, 0, CELW, bh, C_PANE))
        for k, word in enumerate(("new", "copy")):
            lb = surfer.label(word, 0, F(11 + k * 18), C_TEXT,
                              ui.FONT_SMALL)
            lb.x_pos = (CELW - lb.w) // 2
            g.add(lb)
        down = [0, 0]

        def _dup_touch(phase, tx, ty):
            if phase == surfer.TOUCH_DOWN:
                down[0], down[1] = tx, ty
            elif phase == surfer.TOUCH_UP:
                dx, dy = tx - down[0], ty - down[1]
                if dx * dx + dy * dy < 36:
                    self.ask("dup")
        g.on_touch = _dup_touch
        host.add(g)
        self.thumbs.append(g)
        ctl("copy", x, CELW)
        x += CELW + GAP
        b = surfer.button(x, STRIP_Y, CELW, bh, "delete")
        b.callback = lambda _v: self.ask("del")
        host.add(b)
        self.thumbs.append(b)
        ctl("delete", x, CELW)

    def _pick(self, node, i):
        down = [0, 0]

        def touch(phase, x, y):
            if phase == surfer.TOUCH_DOWN:
                down[0], down[1] = x, y
            elif phase == surfer.TOUCH_UP:
                dx, dy = x - down[0], y - down[1]
                if dx * dx + dy * dy < 36:
                    self.ask("pick", i)
        node.on_touch = touch

    # ---- the Edit tab: piskel's shape, tulip's parts
    def build_tools(self):
        """The tool palette, on the Edit page.

        DRAWN buttons throughout (a group, a plate rect, the picture),
        because a tool button has a SELECTED state and surfer's button
        has not — the plate recolours, atlas's disabled-button trade in
        the other direction. The pictures are PISKEL'S OWN tool icons
        (assets/piskel, Apache-2.0, baked into one atlas) — white
        strokes drawn for a dark toolbar, which this is; a build that
        never ran the generator gets text labels instead, the task
        bar's fallback rule. Piskel's selections, lasso, dither and
        colour-swap bucket are not here yet; what is here draws."""
        ep = self.epage
        if pixie_icons is not None:
            # ONE decode for the whole palette — a sprite is an image
            # plus a set_src rectangle, appicon's rule.
            self.icon_img = surfer.image(pixie_icons.ATLAS)
        un = surfer.button(F(252), F(4), F(78), F(36), "undo")
        un.callback = lambda _v: self.ask("undo")
        ep.add(un)
        self.tool_ctl["undo"] = (PAGE_OX + F(252), PAGE_OY + F(4),
                                 F(78), F(36))
        ep.add(surfer.label("size", F(6), F(12), C_DIM, ui.FONT_SMALL))
        # The size buttons are SQUARES OF INK, not numerals: a brush is
        # a picture of itself, and the squares wear the selected colour
        # so they double as a swatch you cannot miss.
        for i in range(4):
            bx, bw2, bh2 = F(56 + i * 48), F(42), F(36)
            g = surfer.group(bx, F(4))
            g.set_clip(bw2, bh2)
            r = surfer.rect(0, 0, bw2, bh2, C_PANE)
            g.add(r)
            side = F(6 * (i + 1))
            dot = surfer.rect((bw2 - side) // 2, (bh2 - side) // 2,
                              side, side, self._sw(self.ink))
            g.add(dot)
            self.size_dots[i + 1] = dot
            down = [0, 0]

            def _sz_touch(phase, tx, ty, _n=i + 1, _d=down):
                if phase == surfer.TOUCH_DOWN:
                    _d[0], _d[1] = tx, ty
                elif phase == surfer.TOUCH_UP:
                    dx, dy = tx - _d[0], ty - _d[1]
                    if dx * dx + dy * dy < 36:
                        self.ask("pen_size", _n)
            g.on_touch = _sz_touch
            ep.add(g)
            self.size_rects[i + 1] = r
            self.tool_ctl[i + 1] = (PAGE_OX + bx, PAGE_OY + F(4), bw2, bh2)
        tools = (("pen", "pen", "pen"), ("mirror", "mirr", "mirror"),
                 ("fill", "fill", "fill"), ("erase", "erase", "erase"),
                 ("line", "line", "line"), ("rect", "rect", "rect"),
                 ("oval", "oval", "oval"), ("hand", "hand", "hand"),
                 ("pick", "pick", "pick"), ("lite", "lite", "lite"),
                 ("select", "sel", "select_rect"),
                 ("lasso", "lasso", "select_lasso"))
        for k, (name, lbl, ick) in enumerate(tools):
            bx = F(2 + (k % 4) * 84)
            by = F(48 + (k // 4) * 54)
            self._pal_btn(ep, bx, by, F(80), F(50), lbl, ("tool", name),
                          self.tool_rects, name, icon=ick)
        # The clipboard row. Paste lands at the SELECTION's top-left,
        # which is how a paste is aimed: select the destination first.
        for k, (lbl, want) in enumerate((("cut", "cut"), ("copy", "copy"),
                                         ("paste", "paste"))):
            bx = F(2 + k * 112)
            b = surfer.button(bx, F(212), F(106), F(38), lbl)
            b.callback = lambda _v, w=want: self.ask(w)
            ep.add(b)
            self.tool_ctl[lbl] = (PAGE_OX + bx, PAGE_OY + F(212),
                                  F(106), F(38))
        # THE COLOUR IS A PERMANENT PICKER, not a popup: the page has
        # the room, and a control that is always there needs no second
        # modal system. It sets the PRIMARY ink; `swap` exchanges the
        # pair, `no ink` makes the primary transparent (drawing
        # transparent IS erasing, which is what makes the shape tools
        # able to erase too).
        cp = surfer.colorpicker(F(2), F(258), F(130))
        cp.callback = self._ink_picked
        ep.add(cp)
        # Everything beside the picker is placed from what the picker
        # MEASURED, ui.py's rule for a neighbour whose size you did not
        # choose — the first cut eyeballed it and the buttons landed on
        # the picker's own face.
        cx = F(2) + cp.node.w + F(14)
        self.sw_b = surfer.rect(cx + F(20), F(274), F(44), F(44),
                                self._sw(self.ink2))
        self.sw_a = surfer.rect(cx, F(258), F(44), F(44), self._sw(self.ink))
        ep.add(self.sw_b)
        ep.add(self.sw_a)
        sw = surfer.button(cx, F(330), F(120), F(36), "swap")
        sw.callback = lambda _v: self.ask("swap")
        ep.add(sw)
        self.tool_ctl["swap"] = (PAGE_OX + cx, PAGE_OY + F(330),
                                 F(120), F(36))
        ni = surfer.button(cx, F(372), F(120), F(36), "no ink")
        ni.callback = lambda _v: self.ask("noink")
        ep.add(ni)
        self.tool_ctl["noink"] = (PAGE_OX + cx, PAGE_OY + F(372),
                                  F(120), F(36))
        self._retool()

    def _pal_btn(self, host, x, y, w, h, lbl, askargs, registry, key,
                 icon=None):
        g = surfer.group(x, y)
        g.set_clip(w, h)
        r = surfer.rect(0, 0, w, h, C_PANE)
        g.add(r)
        idx = (pixie_icons.INDEX.get(icon)
               if icon is not None and self.icon_img is not None else None)
        if idx is not None:
            sp = surfer.sprite(self.icon_img,
                               (w - pixie_icons.ICON) // 2,
                               (h - pixie_icons.ICON) // 2)
            sp.set_src(idx * pixie_icons.ICON, 0,
                       pixie_icons.ICON, pixie_icons.ICON)
            g.add(sp)
            self.icon_sprites.append(sp)
        else:
            t = surfer.label(lbl, 0, (h - F(17)) // 2, C_TEXT,
                             ui.FONT_SMALL)
            t.x_pos = (w - t.w) // 2
            g.add(t)
        down = [0, 0]

        def touch(phase, tx, ty):
            if phase == surfer.TOUCH_DOWN:
                down[0], down[1] = tx, ty
            elif phase == surfer.TOUCH_UP:
                dx, dy = tx - down[0], ty - down[1]
                if dx * dx + dy * dy < 36:
                    self.ask(*askargs)
        g.on_touch = touch
        host.add(g)
        registry[key] = r
        self.tool_ctl[key] = (PAGE_OX + x, PAGE_OY + y, w, h)

    def _retool(self):
        for name, r in self.tool_rects.items():
            r.set_color(C_SEL if name == self.tool else C_PANE)
        for size, r in self.size_rects.items():
            r.set_color(C_SEL if size == self.pen else C_PANE)

    def _sw(self, ink):
        return surfer.rgb(ink[0], ink[1], ink[2]) if ink[3] else C_VOID

    def _ink_picked(self, c):
        # A widget callback: state and a repaint only, never a rebuild.
        self.ink = (((c >> 11) & 31) << 3, ((c >> 5) & 63) << 2,
                    (c & 31) << 3, 255)
        self._redot()

    def _redot(self):
        """Everything that WEARS the ink follows it: the swatch pair
        and the four size squares, which double as a swatch you cannot
        miss."""
        if self.sw_a is not None:
            self.sw_a.set_color(self._sw(self.ink))
        if self.sw_b is not None:
            self.sw_b.set_color(self._sw(self.ink2))
        for d in self.size_dots.values():
            d.set_color(self._sw(self.ink))

    # ---- the Canvas tab: the document as a whole
    def build_canvas(self):
        """The document's shape. Width and height apply to EVERY frame
        — a strip whose cels disagree about their size is not a strip —
        while rotate and mirror act on THE FRAME YOU ARE ON, which is
        what an animation wants: one cel of a walk cycle turned, not
        the lot. Per-frame rotation is therefore IN PLACE, about the
        cel's centre — it cannot swap a cel's dimensions out from under
        its neighbours — so corners crop and new ground is transparent.

        Quarter turns are exact; the DESTRUCTIVE group (45, -45) is
        nearest-neighbour and says so in its name."""
        cp_ = self.cpage
        self.cv_ctl = {}

        def field(label, y):
            y = F(y)
            cp_.add(surfer.label(label, F(6), y + F(6), C_DIM, ui.FONT_MID))
            cp_.add(surfer.rect(F(70), y, F(100), F(34), C_VOID))
            ti = surfer.textinput(F(78), y + F(6), F(84), C_TEXT,
                                  ui.FONT_MID)
            cp_.add(ti)
            self.cv_ctl[label] = (PAGE_OX + F(70), PAGE_OY + y,
                                  F(100), F(34))

            def tap(phase, _x, _y, _ti=ti):
                if phase == surfer.TOUCH_UP:
                    self.ask("cv_focus", _ti)
            ti.on_touch = tap        # the binding CHAINS after the caret
            return ti

        self.cv_w = field("width", 8)
        self.cv_h = field("height", 50)
        bx, bw, bh = F(176), F(148), F(34)
        rs = surfer.button(bx, F(8), bw, bh, "resize")
        rs.callback = lambda _v: self.ask("cv_resize")
        cp_.add(rs)
        self.cv_ctl["resize"] = (PAGE_OX + bx, PAGE_OY + F(8), bw, bh)
        sc = surfer.button(bx, F(50), bw, bh, "scale + resize")
        sc.callback = lambda _v: self.ask("cv_resize", 1)
        cp_.add(sc)
        self.cv_ctl["scale"] = (PAGE_OX + bx, PAGE_OY + F(50), bw, bh)
        # TRIM sits with the other two because it is the same KIND of
        # thing — a new width and height for every cel — and the fields
        # above it are where the answer shows up afterwards. It is a
        # button rather than something the asset service did on the way
        # here: the crop is a decision about the document, so it belongs
        # where it can be seen, refused and taken back.
        cp_.add(surfer.label("crop the empty edges", F(6), F(100), C_DIM,
                             ui.FONT_SMALL))
        tr = surfer.button(bx, F(92), bw, bh, "trim to ink")
        tr.callback = lambda _v: self.ask("cv_trim")
        cp_.add(tr)
        self.cv_ctl["trim"] = (PAGE_OX + bx, PAGE_OY + F(92), bw, bh)
        cp_.add(surfer.label("rotate this frame", F(6), F(150), C_DIM,
                             ui.FONT_SMALL))
        for k, deg in enumerate((90, 180, 270)):
            x = F(6 + k * 82)
            b = surfer.button(x, F(172), F(76), F(40), str(deg))
            b.callback = lambda _v, d=deg: self.ask("cv_rot", d)
            cp_.add(b)
            self.cv_ctl[str(deg)] = (PAGE_OX + x, PAGE_OY + F(172),
                                     F(76), F(40))
        # THE DESTRUCTIVE GROUP, and the name is the documentation: a
        # 45-degree turn of a raster is nearest-neighbour — no blur,
        # but pixels drop and double (the rotated lattice sits at root-2
        # pitch against the grid), and two 45s do not make a clean 90.
        # A one-shot effect you clean up by hand, not an operation you
        # round-trip.
        cp_.add(surfer.label("destructive rotate - any angle", F(6), F(226),
                             C_DIM, ui.FONT_SMALL))
        for k, (lbl, deg) in enumerate((("45", 45), ("-45", -45))):
            x = F(6 + k * 82)
            b = surfer.button(x, F(248), F(76), F(40), lbl)
            b.callback = lambda _v, d=deg: self.ask("cv_rot", d)
            cp_.add(b)
            self.cv_ctl[lbl] = (PAGE_OX + x, PAGE_OY + F(248),
                                F(76), F(40))
        # ...AND ANY OTHER ANGLE, typed. It sits in the DESTRUCTIVE row
        # rather than beside the quarter turns because that is what it
        # is: everything off a right angle is nearest-neighbour, and a
        # field that let you type 90 next to a button marked 90 would
        # have two answers of different quality for one number. This
        # one routes a right angle to the exact path itself, so typing
        # 90 is the 90 BUTTON rather than a worse version of it.
        cp_.add(surfer.rect(F(170), F(248), F(72), F(40), C_VOID))
        ang = surfer.textinput(F(176), F(257), F(60), C_TEXT, ui.FONT_SMALL)
        cp_.add(ang)
        self.cv_ang = ang
        self.cv_ctl["angle"] = (PAGE_OX + F(170), PAGE_OY + F(248),
                                F(72), F(40))

        def ang_tap(phase, _x, _y, _ti=ang):
            if phase == surfer.TOUCH_UP:
                self.ask("cv_focus", _ti)
        ang.on_touch = ang_tap           # the binding CHAINS after the caret
        fb = surfer.button(F(246), F(248), F(78), F(40), "turn")
        fb.callback = lambda _v: self.ask("cv_free")
        cp_.add(fb)
        self.cv_ctl["turn"] = (PAGE_OX + F(246), PAGE_OY + F(248),
                               F(78), F(40))
        cp_.add(surfer.label("mirror this frame", F(6), F(302), C_DIM,
                             ui.FONT_SMALL))
        for k, (lbl, ax) in enumerate((("flip h", "h"), ("flip v", "v"))):
            x = F(6 + k * 130)
            b = surfer.button(x, F(324), F(124), F(40), lbl)
            b.callback = lambda _v, ax=ax: self.ask("cv_flip", ax)
            cp_.add(b)
            self.cv_ctl[lbl] = (PAGE_OX + x, PAGE_OY + F(324),
                                F(124), F(40))
        cp_.add(surfer.label("resize and trim change every frame - the",
                             F(6), F(378), C_DIM, ui.FONT_SMALL))
        cp_.add(surfer.label("rest act on the frame you stand on",
                             F(6), F(398), C_DIM, ui.FONT_SMALL))
        self._cv_fields()

    def _cv_fields(self):
        """The fields tell the truth about the document, whenever the
        document changes shape under them."""
        if self.cv_w is None:
            return
        self.cv_w.text = str(self.fw) if self.art is not None else ""
        self.cv_h.text = str(self.fh) if self.art is not None else ""

    def _replace_art(self, new, nfw, nfh):
        """A whole-document operation lands: point everything at the
        new strip. The new image is fully built BEFORE the old one goes
        (dup_frame's order), and the stale memoryview is dropped first."""
        self.amv = None
        self.art.destroy()
        self.art = new
        self.fw, self.fh = nfw, nfh
        self.dirty_doc = True
        self._undo_clear()
        self.reflatten()
        self.refit()
        self.build_strip()
        self.dirty = True
        self._cv_fields()

    def cv_resize(self, scale=False):
        if self.art is None or self.cv_w is None:
            return
        try:
            nw = int(self.cv_w.text.strip())
            nh = int(self.cv_h.text.strip())
        except ValueError:
            self.say("width and height are numbers")
            self._cv_fields()
            return
        if not (1 <= nw <= CV_MAX and 1 <= nh <= CV_MAX):
            self.say("1 to %d a side" % CV_MAX)
            self._cv_fields()
            return
        if (nw, nh) == (self.fw, self.fh):
            return
        new = surfer.image_new(nw * self.frames, nh, 1)
        nmv = memoryview(new)
        omv = self.amv
        if scale:
            # SCALE + RESIZE: the picture stretches to the new box,
            # nearest-neighbour — whole pixels, no blur, pixel art's
            # own resample — per cel, so the strip's alignment holds.
            for c in range(self.frames):
                so = c * self.fw * 4
                do = c * nw * 4
                for y in range(nh):
                    ro = y * self.fh // nh * self.art.stride + so
                    dr = y * new.stride + do
                    for x in range(nw):
                        o = ro + (x * self.fw // nw) * 4
                        d = dr + x * 4
                        nmv[d:d + 4] = omv[o:o + 4]
        else:
            # PLAIN RESIZE: the picture keeps its CENTRE — cropped
            # evenly when the box shrinks, new transparent ground all
            # round when it grows. Row slices over the overlap.
            dx = (nw - self.fw) // 2
            dy = (nh - self.fh) // 2
            sx0 = max(0, -dx)
            dx0 = max(0, dx)
            span = min(self.fw - sx0, nw - dx0) * 4
            if span > 0:
                for c in range(self.frames):
                    for y in range(nh):
                        sy = y - dy
                        if not (0 <= sy < self.fh):
                            continue
                        srow = (sy * self.art.stride
                                + (c * self.fw + sx0) * 4)
                        drow = y * new.stride + (c * nw + dx0) * 4
                        nmv[drow:drow + span] = omv[srow:srow + span]
        # THE BOXES FOLLOW THE PIXELS, and both paths move them
        # differently because both move the picture differently. A
        # hitbox is in the cel's own coordinates, so an op that shifts
        # or stretches the drawing and leaves the boxes standing is a
        # box that has stopped naming anything — out by the ground a
        # centred resize added on one side, or by the whole stretch
        # factor on the other. A side never goes under one, hb_change's
        # rule, or a box scaled down far enough disappears.
        if scale:
            for b in self.hbs:
                b[0] = b[0] * nw // self.fw
                b[1] = b[1] * nh // self.fh
                b[2] = max(1, b[2] * nw // self.fw)
                b[3] = max(1, b[3] * nh // self.fh)
        else:
            ox, oy = (nw - self.fw) // 2, (nh - self.fh) // 2
            for b in self.hbs:
                b[0] += ox
                b[1] += oy
        n = self.frames
        self._replace_art(new, nw, nh)
        self.build_hb_rows()
        self.say("%s %d frame%s to %dx%d"
                 % ("scaled" if scale else "resized",
                    n, "" if n == 1 else "s", nw, nh))

    def _ink_box(self):
        """The bounding box of the ink over EVERY cel, in cel
        coordinates -> (x0, y0, x1, y1) inclusive, or None when nothing
        anywhere is opaque.

        THE UNION, and that is forced rather than chosen: a strip's cels
        must agree about their size, so trimming each to its own ink
        would throw away exactly the registration the shared canvas
        exists to hold — which is the same thing the asset service's
        trim does to a SET of sprites, and the reason pixie now asks it
        not to (see fetch()).

        A row is rejected WHOLESALE first: a row of all-zero bytes
        cannot hold ink, and in padded sheet art most rows are. That
        test is one C call; only a row with a nonzero byte anywhere in
        it pays the per-pixel alpha walk, which is Python and is priced
        as a button press, not a frame path (_cel_map's rule)."""
        mv = self.amv
        stride = self.art.stride
        wide = self.fw * 4
        x0, y0 = self.fw, self.fh
        x1 = y1 = -1
        for c in range(self.frames):
            base = c * wide
            for y in range(self.fh):
                o = y * stride + base
                row = bytes(mv[o:o + wide])
                if not row.strip(b"\x00"):
                    continue
                lo = -1
                for x in range(self.fw):
                    if row[x * 4 + 3]:
                        lo = x
                        break
                if lo < 0:                  # colour under zero alpha
                    continue
                hi = lo
                for x in range(self.fw - 1, lo, -1):
                    if row[x * 4 + 3]:
                        hi = x
                        break
                if lo < x0:
                    x0 = lo
                if hi > x1:
                    x1 = hi
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
        return None if x1 < 0 else (x0, y0, x1, y1)

    def cv_trim(self):
        """Crop every cel to the ink — the padding gone, deliberately
        and here.

        This is the crop the asset service used to do on the way to the
        editor, made a BUTTON instead: a picture arrives as its author
        drew it, and cropping it is then a thing you chose, can see the
        new size of, and can leave undone. The padding is often the
        only thing holding a set of tiles or a prop's four rotations in
        register, and no consumer can put it back.

        It changes the shape of the document, so it is every cel, and
        the undo stack goes with it — `_replace_art`'s rule: a snapshot
        of a 128-wide cel means nothing once the cels are 84 wide."""
        if self.art is None:
            return
        box = self._ink_box()
        if box is None:
            self.say("nothing in it to trim to")
            return
        x0, y0, x1, y1 = box
        nw, nh = x1 - x0 + 1, y1 - y0 + 1
        if (nw, nh) == (self.fw, self.fh):
            self.say("no empty edges - nothing to trim")
            return
        new = surfer.image_new(nw * self.frames, nh, 1)
        nmv = memoryview(new)
        omv = self.amv
        span = nw * 4
        for c in range(self.frames):
            for y in range(nh):
                srow = ((y0 + y) * self.art.stride
                        + (c * self.fw + x0) * 4)
                drow = y * new.stride + c * nw * 4
                nmv[drow:drow + span] = omv[srow:srow + span]
        # THE BOXES RIDE THE CROP. A hitbox is in the cel's own
        # coordinates, so moving the origin and leaving them behind
        # puts every one of them out by exactly the padding that was
        # removed — a guaranteed wrong answer rather than a small one.
        for b in self.hbs:
            b[0] -= x0
            b[1] -= y0
        n, ow, oh = self.frames, self.fw, self.fh
        self._replace_art(new, nw, nh)
        self.build_hb_rows()
        self.say("trimmed %d frame%s from %dx%d to %dx%d"
                 % (n, "" if n == 1 else "s", ow, oh, nw, nh))

    def _cel_map(self, inv):
        """THIS cel through `inv(dx, dy) -> (sx, sy) or None`, in
        place; every other cel rides over verbatim, by rows. In place
        because a strip's cels must agree about their size — a
        per-frame rotate cannot swap a cel's dimensions out from under
        its neighbours — so the cel keeps its box, corners crop, and
        new ground is transparent. Per-pixel in Python: a button press,
        not a frame path."""
        new = surfer.image_new(self.art.w, self.fh, 1)
        nmv = memoryview(new)
        omv = self.amv
        rowlen = self.fw * 4
        for c in range(self.frames):
            if c == self.cel:
                continue
            for y in range(self.fh):
                s = y * self.art.stride + c * rowlen
                d = y * new.stride + c * rowlen
                nmv[d:d + rowlen] = omv[s:s + rowlen]
        base = self.cel * self.fw
        for dy in range(self.fh):
            drow = dy * new.stride
            for dx in range(self.fw):
                got = inv(dx, dy)
                if got is None:
                    continue
                sx, sy = got
                if 0 <= sx < self.fw and 0 <= sy < self.fh:
                    o = sy * self.art.stride + (base + sx) * 4
                    d = drow + (base + dx) * 4
                    nmv[d:d + 4] = omv[o:o + 4]
        self._replace_art(new, self.fw, self.fh)

    def _rot_inv(self, deg):
        """The inverse-rotation map about the cel's centre. Quarter
        turns come out exact (cos/sin land within 1e-16 of 0/1 and the
        rounding absorbs it); anything else is nearest-neighbour — the
        destructive group's business."""
        a = math.radians(deg)
        ca, sa = math.cos(a), math.sin(a)
        cx = (self.fw - 1) / 2.0
        cy = (self.fh - 1) / 2.0

        def inv(dx, dy):
            fx = cx + (dx - cx) * ca + (dy - cy) * sa
            fy = cy - (dx - cx) * sa + (dy - cy) * ca
            return (int(math.floor(fx + 0.5)), int(math.floor(fy + 0.5)))
        return inv

    def cv_rot(self, deg):
        """A turn of THIS frame, by any angle — the three buttons send
        their own, the `turn` field sends whatever was typed.

        NORMALISED FIRST, so -45 and 315 are one turn and a right angle
        typed into the free field lands on the exact path below rather
        than on a nearest-neighbour version of the same number."""
        if self.art is None:
            return
        deg = deg % 360
        if not deg:
            self.say("0 degrees is no turn at all")
            return
        # ONE FRAME, QUARTER TURN: nothing constrains the canvas, so a
        # 128x64 becomes a 64x128 with every pixel kept — the exact
        # transpose. An ANIMATION's cels must all share one size, so
        # there the turn is in place about the cel's centre and the
        # overhang crops; turning the whole strip's shape is what the
        # width and height fields are for.
        if self.frames == 1 and deg in (90, 270):
            fw, fh = self.fw, self.fh
            new = surfer.image_new(fh, fw, 1)
            nmv = memoryview(new)
            omv = self.amv
            for sy in range(fh):
                ro = sy * self.art.stride
                for sx in range(fw):
                    if deg == 90:
                        dx, dy = fh - 1 - sy, sx
                    else:
                        dx, dy = sy, fw - 1 - sx
                    o = ro + sx * 4
                    d = dy * new.stride + dx * 4
                    nmv[d:d + 4] = omv[o:o + 4]
            self._replace_art(new, fh, fw)
            self.say("rotated %s degrees - now %dx%d"
                     % (_deg(deg), self.fw, self.fh))
            return
        # THE SNAPSHOT COMES FIRST, and it is the only way back. This
        # is the lossy path — 45 degrees drops and doubles pixels, and
        # two of them do not make a clean 90 — and `_cel_map` rebuilds
        # the whole strip, which CLEARS the stroke undo stack. So the
        # plate carries the op's own undo, held until it is answered.
        # One cel, not the strip: the turn is in place, so nothing
        # outside this cel moved.
        snap = self._snap_cel()
        self._cel_map(self._rot_inv(deg))
        self.say("rotated frame %d by %s degrees"
                 % (self.cel + 1, _deg(deg)),
                 revert=lambda: self._restore_cel(snap))

    def cv_free(self):
        """The typed angle. -180..180, floats included.

        The RANGE IS THE TYPED ONE, not the normalised one: somebody
        thinking of a turn thinks in "a bit anticlockwise" as readily
        as clockwise, and 350 typed when -10 was meant is a fair
        mistake to make. It is refused rather than wrapped, because a
        field that silently reinterprets what you typed is worse than
        one that says what it takes — and cv_rot normalises after,
        where nobody is reading it."""
        if self.art is None or self.cv_ang is None:
            return
        s = self.cv_ang.text.strip()
        if not s:
            self.say("type an angle first - -180 to 180")
            return
        try:
            deg = float(s)
        except ValueError:
            self.say("%s is not an angle" % s[:12])
            return
        if not (-180.0 <= deg <= 180.0):
            self.say("-180 to 180 degrees")
            return
        self.cv_rot(deg)

    def cv_flip(self, axis):
        if self.art is None:
            return
        fw, fh = self.fw, self.fh
        if axis == "h":
            self._cel_map(lambda dx, dy: (fw - 1 - dx, dy))
        else:
            self._cel_map(lambda dx, dy: (dx, fh - 1 - dy))
        self.say("mirrored frame %d" % (self.cel + 1))

    # ---- the Hitboxes tab: the file's collision boxes
    def build_hitboxes(self):
        """The Hitboxes page: the list, the steppers, and the nudge
        buttons — all acting on the box the list has selected.

        The boxes themselves are DRAWN on the grid (a one-finger drag
        rubber-bands one, the Edit tab's bargain — the pinch still pans
        and zooms), and they are per FILE: every cel shares them, which
        is sprite.hitboxes' contract. Offsets live in the unrotated
        frame and may be negative or past the frame's edge — a reach
        that sticks out of the picture — which is why the outlines ride
        the screen-space overlay and never flat."""
        hp = self.hpage
        hp.add(surfer.label("drag on the grid to draw a box", F(6), F(4),
                            C_DIM, ui.FONT_SMALL))
        self.hb_count = surfer.label("", F(6), F(24), C_TEXT, ui.FONT_SMALL)
        hp.add(self.hb_count)
        self.hb_ctl = {}

        def btn(name, x, y, w, h, lbl, *want):
            x, y, w, h = F(x), y, F(w), F(h)
            b = surfer.button(x, y, w, h, lbl)
            b.callback = lambda _v, a=want: self.ask(*a)
            hp.add(b)
            self.hb_ctl[name] = (PAGE_OX + x, PAGE_OY + y, w, h)

        # The steppers are the door to a row past the window — the
        # strip's rule: a tap only reaches the rows drawn.
        yb = HB_ROWS_Y + HB_SHOW * HB_ROW_H + F(6)
        btn("prev", 4, yb, 100, 38, "prev", "hb_step", -1)
        btn("next", 112, yb, 100, 38, "next", "hb_step", 1)
        for k, (lbl, dx, dy) in enumerate((("x-", -1, 0), ("x+", 1, 0),
                                           ("y-", 0, -1), ("y+", 0, 1))):
            btn(lbl, 4 + k * 82, yb + F(46), 78, 40, lbl, "hb_move",
                (dx, dy))
        for k, (lbl, dw, dh) in enumerate((("w-", -1, 0), ("w+", 1, 0),
                                           ("h-", 0, -1), ("h+", 0, 1))):
            btn(lbl, 4 + k * 82, yb + F(92), 78, 40, lbl, "hb_size",
                (dw, dh))
        btn("delete", 4, yb + F(138), 160, 40, "delete box", "hb_del")
        self.build_hb_rows()

    def build_hb_rows(self):
        """The list, rebuilt whole on any change — a keystroke rate,
        not a frame rate. Each row is a GROUP with the handler on the
        group (the tappable-row rule), and the window FOLLOWS the
        selection, the strip's rule, so the steppers reach every box."""
        if self.hb_count is None:
            return
        for n in self.hb_rows:
            (n.node if hasattr(n, "node") else n).destroy()
        del self.hb_rows[:]
        self.hb_row_ctl = []
        self.hb_shown = []
        n = len(self.hbs)
        if self.art is None:
            self.hb_count.set_text("open a picture first")
        elif not n:
            self.hb_count.set_text("no boxes - drag on the grid")
        else:
            self.hb_count.set_text("%d of %d boxes" % (n, MAX_HB))
        if self.hb_sel is not None:
            if self.hb_sel < self.hb_first:
                self.hb_first = self.hb_sel
            elif self.hb_sel >= self.hb_first + HB_SHOW:
                self.hb_first = self.hb_sel - HB_SHOW + 1
        self.hb_first = max(0, min(self.hb_first, max(0, n - HB_SHOW)))
        rw, rh = LEFT_W - F(8), HB_ROW_H - F(2)
        for k in range(HB_SHOW):
            i = self.hb_first + k
            if i >= n:
                break
            b = self.hbs[i]
            y = HB_ROWS_Y + k * HB_ROW_H
            g = surfer.group(F(4), y)
            g.set_clip(rw, rh)
            g.add(surfer.rect(0, 0, rw, rh,
                              C_SEL if i == self.hb_sel else C_PANE))
            g.add(surfer.label("%d   at %d,%d   %dx%d"
                               % (i + 1, b[0], b[1], b[2], b[3]),
                               F(10), (rh - F(17)) // 2, C_TEXT,
                               ui.FONT_SMALL))
            down = [0, 0]

            def _tap(phase, tx, ty, _i=i, _d=down):
                if phase == surfer.TOUCH_DOWN:
                    _d[0], _d[1] = tx, ty
                elif phase == surfer.TOUCH_UP:
                    ddx, ddy = tx - _d[0], ty - _d[1]
                    if ddx * ddx + ddy * ddy < 36:
                        # ASK: acting here rebuilds the very group the
                        # dispatch is walking.
                        self.ask("hb_sel", _i)
            g.on_touch = _tap
            self.hpage.add(g)
            self.hb_rows.append(g)
            self.hb_shown.append(i)
            self.hb_row_ctl.append((i, PAGE_OX + F(4), PAGE_OY + y, rw, rh))

    def hb_active(self):
        """Is a one-finger drag on the grid drawing a HITBOX right now?"""
        return self.tabs.value == HB_TAB and self.art is not None

    def _hb_at(self, x, y):
        """Screen point -> frame pixel, UNCLAMPED — a hitbox may hang
        past the picture (negative offsets are legal), so unlike
        _cel_at this answers everywhere in the box."""
        fx = self.vx + (x - BOX_X) / self.cell
        fy = self.vy + (y - BOX_Y) / self.cell
        return (int(math.floor(fx)), int(math.floor(fy)))

    def hb_drag_to(self, x, y):
        p = self._hb_at(x, y)
        if self.hb_drag is None:
            self.hb_drag = {"a": p, "b": p}
        else:
            self.hb_drag["b"] = p
        self._band_render()       # the rubber band, on the overlay

    def hb_drag_end(self):
        """Release: a drag banks a new box; a TAP selects the box under
        the finger instead, newest first — the topmost of a stack."""
        d = self.hb_drag
        self.hb_drag = None
        if d is None:
            return
        ax, ay = d["a"]
        bx, by = d["b"]
        x0, y0 = min(ax, bx), min(ay, by)
        w, h = abs(bx - ax) + 1, abs(by - ay) + 1
        if w == 1 and h == 1:
            for i in range(len(self.hbs) - 1, -1, -1):
                hx, hy, hw, hh = self.hbs[i]
                if hx <= x0 < hx + hw and hy <= y0 < hy + hh:
                    self.hb_sel = i
                    self.build_hb_rows()
                    break
            self._band_render()
            return
        if len(self.hbs) >= MAX_HB:
            self.say("%d boxes is the ceiling" % MAX_HB)
            self._band_render()
            return
        self.hbs.append([x0, y0, w, h])
        self.hb_sel = len(self.hbs) - 1
        self.dirty_doc = True
        self.build_hb_rows()
        self._band_render()

    def hb_change(self, dx, dy, dw, dh):
        """Nudge or resize the selected box, a pixel a tap. No clamp on
        the position — outside the frame is legal — and a side never
        goes under one."""
        if self.hb_sel is None or self.hb_sel >= len(self.hbs):
            self.say("no box selected - drag on the grid to draw one")
            return
        b = self.hbs[self.hb_sel]
        b[0] += dx
        b[1] += dy
        b[2] = max(1, b[2] + dw)
        b[3] = max(1, b[3] + dh)
        self.dirty_doc = True
        self.build_hb_rows()
        self._band_render()

    def hb_del(self):
        if self.hb_sel is None or self.hb_sel >= len(self.hbs):
            self.say("no box selected")
            return
        self.hbs.pop(self.hb_sel)
        self.hb_sel = (min(self.hb_sel, len(self.hbs) - 1)
                       if self.hbs else None)
        self.dirty_doc = True
        self.build_hb_rows()
        self._band_render()

    def _hb_outline(self, mv, stride, b, col):
        """One box as a 2 px screen-space outline on the overlay,
        clipped to the window — a box hanging past the picture still
        shows the part that is on screen. Spans recorded like the
        band's, so the next render clears exactly what this wrote."""
        cell = self.cell
        x0 = int((b[0] - self.vx) * cell)
        y0 = int((b[1] - self.vy) * cell)
        x1 = int((b[0] + b[2] - self.vx) * cell) - 1
        y1 = int((b[1] + b[3] - self.vy) * cell) - 1
        cx0, cx1 = max(0, x0), min(BOX_W - 1, x1)
        cy0, cy1 = max(0, y0), min(BOX_H - 1, y1)
        if cx1 < cx0 or cy1 < cy0:
            return
        span = (cx1 - cx0 + 1) * 4
        row = col * (cx1 - cx0 + 1)
        for yy in (y0, y0 + 1, y1 - 1, y1):
            if not (cy0 <= yy <= cy1):
                continue
            o = yy * stride + cx0 * 4
            mv[o:o + span] = row
            self.ov_spans.append((o, span))
        for xx in (x0, x0 + 1, x1 - 1, x1):
            if not (cx0 <= xx <= cx1):
                continue
            for yy in range(cy0, cy1 + 1):
                o = yy * stride + xx * 4
                mv[o:o + 4] = col
                self.ov_spans.append((o, 4))

    def editing(self):
        """Is a one-finger drag a BRUSH right now? Only on the Edit tab,
        with something open, with a tool that draws — `hand` keeps the
        pan, which is why it exists."""
        return (self.tabs.value == 0 and self.art is not None
                and self.tool != "hand")

    # ---- pixels
    # Drawing is PER-PIXEL through the art's buffer, and that is forced:
    # blit COMPOSITES (it cannot write "transparent here") and fill has
    # no alpha, so the only way to erase — and the only way to write one
    # honest pixel — is bytes. ARGB8888 is little-endian BGRA (probed,
    # not assumed). Every write lands in `flat` in the same breath, so
    # the grid, the pane and the thumbs all read the truth; the checker
    # is re-derived with the same arithmetic flatten() used.
    def _put_px(self, sx, sy, ink):
        if not (0 <= sx < self.fw and 0 <= sy < self.fh):
            return
        r, g, b, a = ink
        gx = self.cel * self.fw + sx
        o = sy * self.art.stride + gx * 4
        mv = self.amv
        mv[o] = b
        mv[o + 1] = g
        mv[o + 2] = r
        mv[o + 3] = a
        if a == 255:
            c = surfer.rgb(r, g, b)
        else:
            k = self.chk
            c = (C_CHK_B if ((gx // k) & 1) ^ ((sy // k) & 1)
                 else C_CHK_A)
            if a:
                cr = ((c >> 11) & 31) << 3
                cg = ((c >> 5) & 63) << 2
                cb = (c & 31) << 3
                c = surfer.rgb((r * a + cr * (255 - a)) // 255,
                               (g * a + cg * (255 - a)) // 255,
                               (b * a + cb * (255 - a)) // 255)
        fo = sy * self.flat.stride + gx * 2
        self.pmv[fo] = c & 0xff
        self.pmv[fo + 1] = c >> 8
        self.px_dirty = True
        self.touched = True

    def _read_px(self, sx, sy):
        gx = self.cel * self.fw + sx
        o = sy * self.art.stride + gx * 4
        mv = self.amv
        return (mv[o + 2], mv[o + 1], mv[o], mv[o + 3])

    def _stamp(self, sx, sy, ink=None):
        ink = self.ink if ink is None else ink
        for dy in range(self.pen):
            for dx in range(self.pen):
                self._put_px(sx + dx, sy + dy, ink)

    def _daub(self, p):
        t = self.tool
        if t == "erase":
            self._stamp(p[0], p[1], (0, 0, 0, 0))
        elif t == "lite":
            for dy in range(self.pen):
                for dx in range(self.pen):
                    sx, sy = p[0] + dx, p[1] + dy
                    if not (0 <= sx < self.fw and 0 <= sy < self.fh):
                        continue
                    r, g, b, a = self._read_px(sx, sy)
                    if a:
                        self._put_px(sx, sy, (min(255, r + 20),
                                              min(255, g + 20),
                                              min(255, b + 20), a))
        else:
            self._stamp(p[0], p[1])
            if t == "mirror":
                # The vertical-axis pen: the same daub, reflected in the
                # CEL's own middle — a brush wider than a pixel reflects
                # as a block, so the far edge lines up.
                self._stamp(self.fw - p[0] - self.pen, p[1])

    def _pts_line(self, a, b):
        x0, y0 = a
        x1, y1 = b
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            yield (x0, y0)
            if x0 == x1 and y0 == y1:
                return
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def _shape_pts(self, tool, a, b):
        if tool == "line":
            for p in self._pts_line(a, b):
                yield p
            return
        x0, x1 = min(a[0], b[0]), max(a[0], b[0])
        y0, y1 = min(a[1], b[1]), max(a[1], b[1])
        if tool == "rect":
            for x in range(x0, x1 + 1):
                yield (x, y0)
                yield (x, y1)
            for y in range(y0 + 1, y1):
                yield (x0, y)
                yield (x1, y)
            return
        # oval: parametric outline, dense enough that no step skips a
        # pixel at this size — duplicates are harmless, a pixel written
        # twice is that pixel.
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        rx, ry = (x1 - x0) / 2.0, (y1 - y0) / 2.0
        steps = max(8, int(4 * (rx + ry)))
        for k in range(steps):
            th = 6.283185 * k / steps
            yield (int(cx + rx * math.cos(th) + 0.5),
                   int(cy + ry * math.sin(th) + 0.5))

    def _flood(self, sx, sy):
        """Scanline flood fill inside the CEL, matching the exact ARGB
        value under the tap."""
        target = self._read_px(sx, sy)
        if target == self.ink:
            return
        stack = [(sx, sy)]
        while stack:
            x, y = stack.pop()
            if not (0 <= y < self.fh):
                continue
            while x > 0 and self._read_px(x - 1, y) == target:
                x -= 1
            up = down = False
            while x < self.fw and self._read_px(x, y) == target:
                self._put_px(x, y, self.ink)
                if y > 0:
                    m = self._read_px(x, y - 1) == target
                    if m and not up:
                        stack.append((x, y - 1))
                    up = m
                if y < self.fh - 1:
                    m = self._read_px(x, y + 1) == target
                    if m and not down:
                        stack.append((x, y + 1))
                    down = m
                x += 1

    # ---- undo
    # A step is a STROKE — down to up, the bucket and the shapes
    # included — and what it keeps is the CEL as it was when the stroke
    # began, since every Edit tool acts inside one cel. Pushed on
    # release, and only when the stroke actually changed a pixel, so a
    # tap that drew nothing never eats a slot. The stack clears when
    # the document changes SHAPE (open, slice, dup, del, canvas ops):
    # a snapshot of cel 3 means nothing after a delete renumbers the
    # cels.
    def _snap_cel(self):
        fw4 = self.fw * 4
        base = self.cel * fw4
        out = bytearray(fw4 * self.fh)
        for y in range(self.fh):
            s = y * self.art.stride + base
            out[y * fw4:(y + 1) * fw4] = self.amv[s:s + fw4]
        return (self.cel, (self.fw, self.fh), bytes(out))

    def _push_snap(self):
        """The end of a stroke, however it ended — release, a second
        finger, a cel change mid-drag. Idempotent: no snapshot or no
        change means no step."""
        if self.snap is not None and self.touched:
            self.undo_stack.append(self.snap)
            if len(self.undo_stack) > UNDO_MAX:
                self.undo_stack.pop(0)
        self.snap = None
        self.touched = False

    def _undo_clear(self):
        del self.undo_stack[:]
        self.snap = None
        self.touched = False

    def _restore_cel(self, snap):
        """Put a `_snap_cel` back. -> False if it cannot be, which is
        the whole guard: a snapshot names a cel and a cel size, and the
        document may have been reshaped since.

        ONE restore, shared by the stroke stack's undo and by the
        plate's Revert, because two of these agree exactly until
        somebody fixes a bug in one of them."""
        cel, dims, px = snap
        if self.art is None or dims != (self.fw, self.fh) \
                or cel >= self.frames:
            return False
        # Stand on the cel being restored, or an undo of a stroke made
        # two cels ago changes pixels nobody is looking at.
        self.cel = cel
        fw4 = self.fw * 4
        base = cel * fw4
        for y in range(self.fh):
            d = y * self.art.stride + base
            self.amv[d:d + fw4] = px[y * fw4:(y + 1) * fw4]
        self.art.flush()
        self.dirty_doc = True
        # The dup/del path: flat is derived, so rebuild it and everyone
        # pointing at it rather than patching pixels twice.
        self.reflatten()
        self.build_strip()
        self.dirty = True
        return True

    def undo(self):
        if self.art is None or not self.undo_stack:
            self.say("nothing to undo")
            return
        if not self._restore_cel(self.undo_stack.pop()):
            return               # unreachable while _undo_clear holds
        self.say("undone - %d more" % len(self.undo_stack))

    def _cel_at(self, x, y):
        """Screen point -> cel pixel, or None outside the cel."""
        if self.flat is None or not (BOX_X <= x < W and BOX_Y <= y < H):
            return None
        fx = self.vx + (x - BOX_X) / self.cell
        fy = self.vy + (y - BOX_Y) / self.cell
        if fx < 0 or fy < 0 or fx >= self.fw or fy >= self.fh:
            return None
        return (int(fx), int(fy))

    def stroke_to(self, x, y):
        p = self._cel_at(x, y)
        if p is None:
            return
        t = self.tool
        if self.stroke is None:
            # A new stroke retires whatever band is standing — the old
            # selection included, or a pen daub would land under bytes
            # the band later "restores".
            if self.pvu or self.sel is not None:
                self._preview_clear()
                self._drop_sel()
                self._band_render()
            self.stroke = {"a": p, "b": p}
            if t not in ("pick", "select", "lasso"):
                # BEFORE the first daub: this is the picture undo
                # restores.
                self.snap = self._snap_cel()
                self.touched = False
            if t == "lasso":
                self.stroke["path"] = [p]
            if t in ("pen", "mirror", "erase", "lite"):
                self._daub(p)
            elif t == "fill":
                self._flood(p[0], p[1])
            elif t == "pick":
                self.ink = self._read_px(p[0], p[1])
                self._redot()
        else:
            if t in ("pen", "mirror", "erase", "lite"):
                for q in self._pts_line(self.stroke["b"], p):
                    self._daub(q)
            elif t == "pick":
                self.ink = self._read_px(p[0], p[1])
                self._redot()
            elif t == "lasso":
                path = self.stroke["path"]
                if path[-1] != p:
                    path.append(p)
            self.stroke["b"] = p
        if t in ("line", "rect", "oval"):
            # The rubber band: repainted from scratch every move, so it
            # follows the finger rather than trailing it.
            self._preview_clear()
            self._preview_draw()
        elif t in ("select", "lasso"):
            self._band_render()
        # Everything repaints the grid it draws on.
        self.dirty = True

    # A SHAPE IN FLIGHT previews in FLAT, which is the one place both
    # draw paths read: the baked grid rebakes from it and the scaled
    # sprite shows it directly, so the rubber band follows the finger
    # at every zoom. The bytes it covers are saved and put back —
    # restored in REVERSE, because the shape's point walk crosses
    # itself and the first save of a pixel is the true one.
    def _preview_clear(self):
        for fo, b0, b1 in reversed(self.pvu):
            self.pmv[fo] = b0
            self.pmv[fo + 1] = b1
        if self.pvu:
            del self.pvu[:]
            self.flat.flush()
            if self.zsp is not None:
                self.zsp.damage()

    def _preview_draw(self):
        s = self.stroke
        if s is None or self.tool not in ("line", "rect", "oval"):
            return
        col = self._sw(self.ink)
        b0, b1 = col & 0xff, col >> 8
        base = self.cel * self.fw
        for px_, py_ in self._shape_pts(self.tool, s["a"], s["b"]):
            if not (0 <= px_ < self.fw and 0 <= py_ < self.fh):
                continue
            fo = py_ * self.flat.stride + (base + px_) * 2
            self.pvu.append((fo, self.pmv[fo], self.pmv[fo + 1]))
            self.pmv[fo] = b0
            self.pmv[fo + 1] = b1
        self.flat.flush()
        if self.zsp is not None:
            self.zsp.damage()

    def _drop_sel(self):
        self.sel = None
        self.sel_mask = None
        self.sel_path = None

    def _band_render(self):
        """The selection band, in SCREEN pixels, on an overlay above
        both grid paths.

        The first version drew the band into FLAT, which meant SOURCE
        pixels: at cell 48 each "ant" was a 48-px slab and the art
        under the selection could not be seen — and clearing it needed
        a rebake nobody triggered, so a retired band's pixels stayed
        lit. The overlay is box-sized ARGB with its own sprite (kept
        above both grid sprites), the band is two SCREEN pixels thick
        at every zoom, and the dashes march on the app timer below.
        The clear touches only the SPANS the last draw wrote — a
        whole-overlay clear would be a megabyte of writes per tick."""
        if self.ov is None:
            self.ov = surfer.image_new(BOX_W, BOX_H, 1)
            self.ovmv = memoryview(self.ov)
            self.ovsp = surfer.sprite(self.ov, 0, 0)
            self.box.add(self.ovsp)
        mv = self.ovmv
        stride = self.ov.stride
        for o, ln in self.ov_spans:
            mv[o:o + ln] = self.ov_zero[:ln]
        had = bool(self.ov_spans)
        del self.ov_spans[:]
        r = None
        path = None
        closed = True
        if self.stroke is not None and self.tool == "select":
            a, b = self.stroke["a"], self.stroke["b"]
            r = (min(a[0], b[0]), min(a[1], b[1]),
                 max(a[0], b[0]), max(a[1], b[1]))
        elif self.stroke is not None and self.tool == "lasso":
            path = self.stroke.get("path")
            closed = False            # the loop closes on release
        elif self.sel is not None:
            if self.sel_path is not None:
                path = self.sel_path
            else:
                r = self.sel
        if path is not None and len(path) >= 2 and self.flat is not None:
            # THE LASSO'S BAND IS ITS OWN PATH, drawn segment by
            # segment in screen space through cel centres — the same
            # two-pixel dashes, marching the same march.
            cell = self.cell
            ants = self.ants * 3
            white = b"\xff\xff\xff\xff"
            black = b"\x00\x00\x00\xff"
            segs = len(path) if closed else len(path) - 1
            for i in range(segs):
                pa, pb = path[i], path[(i + 1) % len(path)]
                sa = (int((pa[0] + 0.5 - self.vx) * cell),
                      int((pa[1] + 0.5 - self.vy) * cell))
                sb = (int((pb[0] + 0.5 - self.vx) * cell),
                      int((pb[1] + 0.5 - self.vy) * cell))
                for sx, sy in self._pts_line(sa, sb):
                    if not (0 <= sx < BOX_W - 1 and 0 <= sy < BOX_H - 1):
                        continue
                    c = white if ((sx + sy + ants) // 6) & 1 else black
                    for yy in (sy, sy + 1):
                        o = yy * stride + sx * 4
                        mv[o:o + 4] = c
                        mv[o + 4:o + 8] = c
                        self.ov_spans.append((o, 8))
        if r is not None and self.flat is not None:
            cell = self.cell
            bx0 = max(0, int((r[0] - self.vx) * cell))
            by0 = max(0, int((r[1] - self.vy) * cell))
            bx1 = min(BOX_W - 1, int((r[2] + 1 - self.vx) * cell) - 1)
            by1 = min(BOX_H - 1, int((r[3] + 1 - self.vy) * cell) - 1)
            if bx1 > bx0 and by1 > by0:
                ants = self.ants * 3
                white = b"\xff\xff\xff\xff"
                black = b"\x00\x00\x00\xff"

                def hline(y):
                    for yy in (y, y + 1):
                        if not (0 <= yy < BOX_H):
                            continue
                        row = yy * stride
                        for x in range(bx0, bx1 + 1):
                            mv[row + x * 4:row + x * 4 + 4] = (
                                white if ((x + ants) // 6) & 1 else black)
                        self.ov_spans.append((row + bx0 * 4,
                                              (bx1 - bx0 + 1) * 4))

                def vline(x):
                    if not (0 <= x < BOX_W - 1):
                        return
                    for y in range(by0, by1 + 1):
                        o = y * stride + x * 4
                        c = white if ((y + ants) // 6) & 1 else black
                        mv[o:o + 4] = c
                        mv[o + 4:o + 8] = c
                        self.ov_spans.append((o, 8))
                hline(by0)
                hline(by1 - 1)
                vline(bx0)
                vline(bx1 - 1)
        # THE HITBOX OUTLINES, on the same overlay and only on their
        # own tab — over the pixels they would be noise. Screen space
        # because a box may hang PAST the frame (negative offsets are
        # legal), which a band drawn in flat could never show: flat
        # only covers the frame's own pixels.
        if self.tabs.value == HB_TAB and self.flat is not None:
            for i, b in enumerate(self.hbs):
                self._hb_outline(mv, stride, b,
                                 HB_SELB if i == self.hb_sel else HB_BOXB)
            d = self.hb_drag
            if d is not None:
                ax, ay = d["a"]
                bx2, by2 = d["b"]
                self._hb_outline(mv, stride,
                                 (min(ax, bx2), min(ay, by2),
                                  abs(bx2 - ax) + 1, abs(by2 - ay) + 1),
                                 HB_SELB)
        if had or self.ov_spans:
            self.ov.flush()
            self.ovsp.damage()

    def _ants_tick(self):
        if (self.sel is not None
                or (self.stroke is not None and self.tool == "select")):
            self.ants += 1
            self._band_render()
        return True

    def stroke_end(self):
        s, t = self.stroke, self.tool
        self.stroke = None
        if s is not None and t == "select":
            x0, x1 = sorted((s["a"][0], s["b"][0]))
            y0, y1 = sorted((s["a"][1], s["b"][1]))
            self.sel = (x0, y0, x1, y1)
            self.sel_mask = None
            self.sel_path = None
            self._band_render()   # the band STAYS, on its own overlay
            return
        if s is not None and t == "lasso":
            pts = s.get("path") or []
            if len(pts) >= 3:
                x0 = min(q[0] for q in pts)
                x1 = max(q[0] for q in pts)
                y0 = min(q[1] for q in pts)
                y1 = max(q[1] for q in pts)
                mask = self._lasso_mask(pts, x0, y0,
                                        x1 - x0 + 1, y1 - y0 + 1)
                if any(mask):
                    self.sel = (x0, y0, x1, y1)
                    self.sel_mask = mask
                    self.sel_path = list(pts)
            self._band_render()
            return
        self._preview_clear()
        if s is not None and t in ("line", "rect", "oval"):
            for q in self._shape_pts(t, s["a"], s["b"]):
                self._stamp(q[0], q[1])
        self._push_snap()
        self.dirty = True

    def _lasso_mask(self, pts, x0, y0, w, h):
        """Which pixels the loop encloses: even-odd scanline fill
        through cel centres, with the DRAWN PATH itself OR'd in — the
        outline you traced is part of what you selected, which is also
        what makes a thin lasso stroke selectable at all."""
        mask = bytearray(w * h)
        n = len(pts)
        for row in range(h):
            yc = y0 + row + 0.5
            xs = []
            for i in range(n):
                ay = pts[i][1] + 0.5
                by = pts[(i + 1) % n][1] + 0.5
                if (ay <= yc) != (by <= yc):
                    ax = pts[i][0] + 0.5
                    bx = pts[(i + 1) % n][0] + 0.5
                    t = (yc - ay) / (by - ay)
                    xs.append(ax + t * (bx - ax))
            xs.sort()
            base = row * w
            for k in range(0, len(xs) - 1, 2):
                for col in range(w):
                    if xs[k] <= x0 + col + 0.5 < xs[k + 1]:
                        mask[base + col] = 1
        for i in range(n):
            for q in self._pts_line(pts[i], pts[(i + 1) % n]):
                cx_, cy_ = q[0] - x0, q[1] - y0
                if 0 <= cx_ < w and 0 <= cy_ < h:
                    mask[cy_ * w + cx_] = 1
        return bytes(mask)

    # ---- the clipboard
    def _clip_take(self):
        x0, y0, x1, y1 = self.sel
        w, h = x1 - x0 + 1, y1 - y0 + 1
        out = bytearray(w * h * 4)
        base = self.cel * self.fw
        for y in range(h):
            s = (y0 + y) * self.art.stride + (base + x0) * 4
            out[y * w * 4:(y + 1) * w * 4] = self.amv[s:s + w * 4]
        if self.sel_mask is not None:
            # The lasso's shape rides in the clip as TRANSPARENCY, so
            # paste needs no mask of its own — it already skips a == 0.
            m = self.sel_mask
            for i in range(w * h):
                if not m[i]:
                    out[i * 4 + 3] = 0
        self.clip = (w, h, bytes(out))

    def sel_copy(self):
        if self.art is None or self.sel is None:
            self.say("select something first")
            return
        self._clip_take()
        self.say("copied %dx%d" % (self.clip[0], self.clip[1]))

    def sel_cut(self):
        if self.art is None or self.sel is None:
            self.say("select something first")
            return
        self._clip_take()
        self._preview_clear()             # the band's bytes, put back
        self.snap = self._snap_cel()
        self.touched = False
        x0, y0, x1, y1 = self.sel
        m = self.sel_mask
        w = x1 - x0 + 1
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                if m is None or m[(y - y0) * w + (x - x0)]:
                    self._put_px(x, y, (0, 0, 0, 0))
        self._push_snap()
        self._band_render()
        self.dirty = True
        self.say("cut %dx%d" % (self.clip[0], self.clip[1]))

    def sel_paste(self):
        """At the SELECTION's top-left — a paste is aimed by selecting
        its destination — or the cel's corner with nothing selected.
        Transparent clip pixels leave the ground alone, which is what
        lets a cut sprite land on a new background whole."""
        if self.art is None:
            return
        if self.clip is None:
            self.say("nothing copied yet")
            return
        w, h, px = self.clip
        dx0, dy0 = (self.sel[0], self.sel[1]) if self.sel else (0, 0)
        self._preview_clear()
        self.snap = self._snap_cel()
        self.touched = False
        for y in range(h):
            ro = y * w * 4
            for x in range(w):
                o = ro + x * 4
                a = px[o + 3]
                if a:
                    self._put_px(dx0 + x, dy0 + y,
                                 (px[o + 2], px[o + 1], px[o], a))
        self._push_snap()
        self._band_render()
        self.dirty = True
        self.say("pasted %dx%d" % (w, h))

    def _edited(self):
        """Everything downstream of a changed pixel, once per frame.

        Writing an image is INVISIBLE twice over — the compositor tracks
        nodes and the P4's PPA reads physical memory — so the flush and
        the damage are both load-bearing, and the thumbs' sprites point
        at the very flat that changed."""
        self.px_dirty = False
        self.dirty_doc = True
        self.dirty = True
        self.art.flush()
        self.flat.flush()
        if self.nat is not None:
            surfer.image_scale(self.nat, self.flat)
        for sp in self.thumb_sprites:
            sp.damage()
        if self.zsp is not None:
            self.zsp.damage()

    def ask(self, what, arg=0):
        self.pending = (what, arg)

    def goto(self, i):
        if not self.frames:
            return
        i = max(0, min(i, self.frames - 1))
        if i == self.cel:
            return
        self.cel = i
        self.stroke = None        # a stroke belongs to ONE cel
        self._preview_clear()
        self._drop_sel()          # ...and so does a selection
        self._band_render()
        self._push_snap()
        self.clamp()
        self.build_strip()
        self.dirty = True

    def dup_frame(self):
        """A new cel is a COPY of the one you are on — which is how cel
        animation is drawn, and the only way to make one here until there
        is a brush."""
        if self.art is None or self.frames >= MAX_FRAMES:
            self.say("%d frames is the ceiling" % MAX_FRAMES)
            return
        n = self.frames + 1
        wide = surfer.image_new(self.fw * n, self.fh, 1)
        # Everything up to and including the current cel, then the copy,
        # then the rest — so the new one lands NEXT to its original
        # rather than at the end, which is where you want to draw it.
        # EVERY cel is placed onto the virgin strip individually; the
        # old shape (blit the whole strip, then shift the tail) wrote
        # every overlapping cel per blit and COMPOSITED where it wrote,
        # so duplicating the last cel of a walk cycle shifted the lot
        # and layered each frame's ink over its neighbour's.
        for j in range(n):
            self._copy_cel(self.art, wide, j if j <= self.cel else j - 1, j)
        self.art.destroy()
        self.art = wide
        self.frames = n
        self.cel += 1
        self.dirty_doc = True
        self._undo_clear()
        self.reflatten()
        self.build_strip()
        self.dirty = True

    def del_frame(self):
        if self.art is None or self.frames < 2:
            self.say("an animation needs a frame")
            return
        n = self.frames - 1
        wide = surfer.image_new(self.fw * n, self.fh, 1)
        d = 0
        for i in range(self.frames):
            if i == self.cel:
                continue
            self._copy_cel(self.art, wide, i, d)
            d += 1
        self.art.destroy()
        self.art = wide
        self.frames = n
        self.cel = min(self.cel, n - 1)
        self.dirty_doc = True
        self._undo_clear()
        self.reflatten()
        self.build_strip()
        self.dirty = True

    def _copy_cel(self, src, dst, i, j):
        """Cel i of `src` into cel j of `dst` — EXACTLY that cel.

        `blit` takes no source rect from Python, and it COMPOSITES. The
        old whole-strip-at-an-offset trick trusted the destination edge
        to clip, but an edge only clips at the EDGES: every interior cel
        the shifted strip overlapped was written too, and with alpha art
        each one accumulated its neighbour's ink — reported as "copy the
        10th frame and every frame wears it". A scratch exactly one cel
        wide is what makes the clipping honest: the strip goes in at
        -i*fw and the scratch's own edges keep ONE cel, which then lands
        in `dst` touching fw pixels and no more. Both scratch and a new
        strip start TRANSPARENT, and compositing onto transparent is a
        copy (measured byte-for-byte), so nothing bleeds.

        The caller must aim each destination cel's write at VIRGIN
        pixels exactly once — dup and del both build their new strip
        from empty for this reason."""
        tmp = surfer.image_new(self.fw, self.fh, 1)
        tmp.blit(src, -i * self.fw, 0)
        dst.blit(tmp, j * self.fw, 0)
        tmp.destroy()

    def save(self):
        """The document, back out as one file.

        `surfer.write_png` encodes the ART — the ARGB copy with the real
        alpha — and never the flattened view, or every save would bake
        the checkerboard into the picture. anim.tag adds the counts only
        when there is more than one cel, so a single sprite stays an
        ordinary PNG that nothing has to know about."""
        if self.art is None:
            return
        if not self.path:
            self.say("no filename — Save as gives it one")
            return
        try:
            n = self._write(self.path)
        except Exception as e:                            # noqa: BLE001
            self.say("could not save: %s" % e)
            return
        self.dirty_doc = False
        self.say("saved %s  %d frame%s  %d bytes"
                 % (self.name, self.frames, "" if self.frames == 1 else "s",
                    n))

    def _write(self, path):
        """The document as bytes, onto the disk. Raises; the two callers
        each have their own place to put the complaint."""
        data = surfer.write_png(self.art)
        if self.frames > 1:
            meta = dict(self.meta)
            meta["frames"] = self.frames
            data = anim.tag(data, meta)
        # The boxes ride every save; an empty list REMOVES the chunk, so
        # a picture with no boxes reads like one that never had any.
        data = anim.tag_hitboxes(data, [tuple(b) for b in self.hbs])
        with open(path, "wb") as f:
            f.write(data)
        fs.sync()
        return len(data)

    # ---- the Cels sheet
    def sheet_counts(self):
        """Which frame counts this picture can be cut into: the divisors
        of its width, up to MAX_FRAMES. anim.py DERIVES the frame width
        from the count, so a count that does not divide evenly would
        leave a sliver of pixels no cel owns."""
        if self.art is None:
            return []
        return [n for n in range(1, MAX_FRAMES + 1)
                if self.art.w % n == 0]

    def open_sheet(self):
        """The modal that slices a foreign sprite sheet.

        The counts are OFFERED, never typed: the valid answers are
        enumerable — the divisors of the width — and a row of buttons
        each naming the cel size it would make ("10 - 64x64") cannot be
        answered wrongly, where a number field must validate and then
        explain. atlas's rule about the cycled `app` button, inverted:
        show the choices.

        Built on OPEN rather than once, because the counts belong to
        the picture — that is a rebuild per document, not per tap. The
        scrim and panel are SIBLINGS, midicontrol's shape: a hit walks
        up ANCESTORS only, so a tap on the panel that misses a button
        dies in the panel instead of reaching the scrim and closing
        what you were reading."""
        if self.sheet:
            return
        if self.art is None:
            self.say("open a picture first")
            return
        counts = self.sheet_counts()
        cols = 3
        bw, bh, gap = F(148), F(40), F(8)
        rows = (len(counts) + cols - 1) // cols
        pw = cols * bw + (cols - 1) * gap + F(28)
        fy = F(44) + rows * (bh + gap) + F(4)
        ph = fy + bh + F(12)
        px = (W - pw) // 2
        py = max(BAR_H + F(8), (H - ph) // 2)

        scrim = surfer.group(0, 0)
        scrim.set_clip(W, H)

        def scrim_touch(phase, _x, _y):
            if phase == surfer.TOUCH_UP:
                self.ask("sheet_off")
        scrim.on_touch = scrim_touch
        self.ui.add(scrim)

        panel = surfer.group(px, py)
        panel.add(surfer.rect(0, 0, pw, ph, C_GRID))
        panel.add(surfer.rect(2, 2, pw - 4, ph - 4, C_TOP))
        title = surfer.label("cels", F(14), F(10), C_TEXT, ui.FONT_MID)
        panel.add(title)
        # Measured, never estimated — ui.py's rule for a label whose
        # neighbour depends on how wide it came out.
        panel.add(surfer.label("counts that cut %d px evenly"
                               % self.art.w,
                               F(14) + title.w + F(12), F(14), C_DIM,
                               ui.FONT_SMALL))
        self.sheet_rows = []
        for k, n in enumerate(counts):
            bx = F(14) + (k % cols) * (bw + gap)
            by = F(44) + (k // cols) * (bh + gap)
            legend = ("1  (whole picture)" if n == 1 else
                      "%d  -  %dx%d" % (n, self.art.w // n, self.art.h))
            b = surfer.button(bx, by, bw, bh, legend)
            b.callback = lambda _v, n=n: self.ask("slice", n)
            panel.add(b)
            self.sheet_rows.append((n, px + bx, py + by, bw, bh))
        panel.add(surfer.label("fps", F(14), fy + F(9), C_DIM, ui.FONT_MID))
        fbw = F(48)
        down = surfer.button(F(60), fy, fbw, bh, "-")
        down.callback = lambda _v: self.ask("fps", -1)
        panel.add(down)
        up = surfer.button(F(178), fy, fbw, bh, "+")
        up.callback = lambda _v: self.ask("fps", 1)
        panel.add(up)
        self.sheet_fps_cx = F(143)        # between the - and the +
        self.sheet_fps = surfer.label("%d" % (self.meta.get("fps") or 10),
                                      0, fy + F(9), C_ACC, ui.FONT_MID)
        self.sheet_fps.x_pos = self.sheet_fps_cx - self.sheet_fps.w // 2
        panel.add(self.sheet_fps)
        done = surfer.button(pw - F(114), fy, F(100), bh, "done")
        done.callback = lambda _v: self.ask("sheet_off")
        panel.add(done)
        self.ui.add(panel)
        self.sheet = [scrim, panel]
        self.sheet_ctl = {"fps-": (px + F(60), py + fy, fbw, bh),
                          "fps+": (px + F(178), py + fy, fbw, bh),
                          "done": (px + pw - F(114), py + fy, F(100), bh)}

    def close_sheet(self):
        # Called from frame(), never from a handler: the buttons live in
        # the very group this destroys. Destroying a group takes its
        # children with it — ui.pick's teardown is the precedent.
        for n in self.sheet:
            n.destroy()
        del self.sheet[:]
        self.sheet_rows = []
        self.sheet_ctl = {}
        self.sheet_fps = None
        self.sas_name = None
        self.sas_where = None
        self.sas_note = None
        self.sas_note_text = ""
        self.sas_armed = False
        # The gesture anchors went stale while the scrim held the glass.
        self.own = []
        self.skip = []
        self.g1 = self.g2 = None
        self.dirty = True

    def set_frames(self, n):
        """Cut the picture into n cels. The pixels do not move — only
        what the machine believes about them, and Save writes the belief
        into the file as anim.py's tEXt chunk. That is what turns a
        foreign sprite sheet (Piskel exports one with no metadata at
        all) into a Tulip animation `art.node()` plays everywhere."""
        if self.art is None or n < 1 or n > MAX_FRAMES:
            return
        if self.art.w % n:
            self.say("%d does not cut %d px evenly" % (n, self.art.w))
            return
        if n == self.frames:
            return
        self.playing = False
        self.frames = n
        self.fw = self.art.w // n
        self.fh = self.art.h
        self.cel = 0
        self.strip_first = 0
        self.dirty_doc = True
        self._undo_clear()
        self.reflatten()
        self.refit()
        self.build_strip()
        self.dirty = True
        self._cv_fields()
        if n > 1:
            self.say("%d cels of %dx%d - Save writes the animation tag"
                     % (n, self.fw, self.fh))
        else:
            self.say("one picture again - Save writes a plain PNG")

    def set_fps(self, d):
        v = max(1, min(60, int(self.meta.get("fps") or 10) + d))
        if v == self.meta.get("fps"):
            return
        self.meta["fps"] = v
        if self.frames > 1:
            self.dirty_doc = True
            self.dirty = True
        if self.playing and self.play is not None:
            self.play.fps = float(v)
        if self.sheet_fps is not None:
            self.sheet_fps.set_text("%d" % v)
            self.sheet_fps.x_pos = self.sheet_fps_cx - self.sheet_fps.w // 2

    # ---- Save As
    def open_saveas(self):
        """A name and a folder — the two halves of "where".

        The name is a textinput fed from frame() (surfer's has no
        keyboard of its own — midicontrol's bargain, one field wide),
        prefilled with the current name because Save As usually means
        "this, but called something else". The folder goes through
        `ui.pick` with `dirs=True` — atlas's Save dialog, which is what
        that mode of the one picker exists for — so this panel never
        grows a file browser of its own."""
        if self.sheet:
            return
        if self.art is None:
            self.say("open a picture first")
            return
        pw, ph = F(560), F(240)
        px = (W - pw) // 2
        py = max(BAR_H + F(8), (H - ph) // 2)

        scrim = surfer.group(0, 0)
        scrim.set_clip(W, H)

        def scrim_touch(phase, _x, _y):
            if phase == surfer.TOUCH_UP:
                self.ask("sheet_off")
        scrim.on_touch = scrim_touch
        self.ui.add(scrim)

        p = self.path
        if p and "/" in p:
            self.sas_dir = p.rsplit("/", 1)[0] or "/"
        else:
            try:
                self.sas_dir = os.getcwd()
            except OSError:
                self.sas_dir = "."

        panel = surfer.group(px, py)
        panel.add(surfer.rect(0, 0, pw, ph, C_GRID))
        panel.add(surfer.rect(2, 2, pw - 4, ph - 4, C_TOP))
        panel.add(surfer.label("save as", F(14), F(10), C_TEXT,
                               ui.FONT_MID))
        panel.add(surfer.label("name", F(14), F(58), C_DIM, ui.FONT_MID))
        panel.add(surfer.rect(F(84), F(52), pw - F(98), F(34), C_VOID))
        self.sas_name = surfer.textinput(F(92), F(58), pw - F(114), C_TEXT,
                                         ui.FONT_MID)
        self.sas_name.text = (p.rsplit("/", 1)[-1] if p
                              else (self.name or "picture.png"))
        self.sas_name.focus(True)
        panel.add(self.sas_name)
        panel.add(surfer.label("into", F(14), F(106), C_DIM, ui.FONT_MID))
        self.sas_where = surfer.label(self.sas_dir, F(84), F(110), C_DIM,
                                      ui.FONT_SMALL)
        panel.add(self.sas_where)
        fold = surfer.button(F(84), F(136), F(150), F(40), "folder...")
        fold.callback = lambda _v: self.ask("sas_pick")
        panel.add(fold)
        self.sas_note = surfer.label("", F(14), ph - F(42), C_ACC,
                                     ui.FONT_SMALL)
        panel.add(self.sas_note)
        bw, bh, by = F(110), F(40), ph - F(52)
        sv = surfer.button(pw - F(244), by, bw, bh, "save")
        sv.callback = lambda _v: self.ask("saveas_go")
        panel.add(sv)
        cn = surfer.button(pw - F(124), by, bw, bh, "cancel")
        cn.callback = lambda _v: self.ask("sheet_off")
        panel.add(cn)
        self.ui.add(panel)
        self.sheet = [scrim, panel]
        self.sheet_ctl = {"save": (px + pw - F(244), py + by, bw, bh),
                          "cancel": (px + pw - F(124), py + by, bw, bh),
                          "folder": (px + F(84), py + F(136), F(150), F(40)),
                          "name": (px + F(84), py + F(52), pw - F(98),
                                   F(34))}

    # ---- New: a blank 32x32
    def new_doc(self):
        img = surfer.image_new(32, 32, 1)     # transparent, ARGB
        self.adopt(img, "untitled.png")
        # adopt leaves self.path alone, and a blank has NO file behind
        # it: Save says so and points at Save as, which prefills the
        # name above.
        self.path = ""
        self.say("a blank 32x32 - Save as gives it a home")

    def open_newconfirm(self):
        """The unsaved-changes question, asked where the answer can be
        tapped — the editor's quit dialog's reasoning, for New."""
        if self.sheet:
            return
        pw, ph = F(460), F(140)
        px = (W - pw) // 2
        py = max(BAR_H + F(8), (H - ph) // 2)
        scrim = surfer.group(0, 0)
        scrim.set_clip(W, H)

        def scrim_touch(phase, _x, _y):
            if phase == surfer.TOUCH_UP:
                self.ask("sheet_off")
        scrim.on_touch = scrim_touch
        self.ui.add(scrim)
        panel = surfer.group(px, py)
        panel.add(surfer.rect(0, 0, pw, ph, C_GRID))
        panel.add(surfer.rect(2, 2, pw - 4, ph - 4, C_TOP))
        panel.add(surfer.label("unsaved changes", F(14), F(12), C_TEXT,
                               ui.FONT_MID))
        panel.add(surfer.label("%s has edits nothing has saved"
                               % (self.name or "this picture"),
                               F(14), F(44), C_DIM, ui.FONT_SMALL))
        for k, (lbl, want) in enumerate((("cancel", "sheet_off"),
                                         ("discard", "new_go"),
                                         ("save + new", "new_save"))):
            bx = F(14 + k * 148)
            b = surfer.button(bx, ph - F(52), F(140), F(40), lbl)
            b.callback = lambda _v, w=want: self.ask(w)
            panel.add(b)
            self.sheet_ctl[lbl] = (px + bx, py + ph - F(52),
                                   F(140), F(40))
        self.ui.add(panel)
        self.sheet = [scrim, panel]

    def open_revertconfirm(self):
        """Are you sure? — asked where the answer can be TAPPED, the
        editor's quit dialog's reasoning and New's.

        This is the one control in the bar that can only lose work, and
        it loses ALL of it since the last save — not a stroke, not a
        turn, the document. Nothing on this machine undoes that
        afterwards, so the question is the whole feature."""
        if self.sheet:
            return
        pw, ph = F(460), F(140)
        px = (W - pw) // 2
        py = max(BAR_H + F(8), (H - ph) // 2)
        scrim = surfer.group(0, 0)
        scrim.set_clip(W, H)

        def scrim_touch(phase, _x, _y):
            if phase == surfer.TOUCH_UP:
                self.ask("sheet_off")
        scrim.on_touch = scrim_touch
        self.ui.add(scrim)
        panel = surfer.group(px, py)
        panel.add(surfer.rect(0, 0, pw, ph, C_GRID))
        panel.add(surfer.rect(2, 2, pw - 4, ph - 4, C_TOP))
        panel.add(surfer.label("Are you sure?", F(14), F(12), C_TEXT,
                               ui.FONT_MID))
        panel.add(surfer.label("This will revert to your last save.",
                               F(14), F(44), C_DIM, ui.FONT_SMALL))
        # THE FILE IS NAMED, because "your last save" is a promise about
        # a particular one and the bar's title is the only other place
        # it appears.
        panel.add(surfer.label(self.path or "", F(14), F(66), C_DIM,
                               ui.FONT_SMALL))
        bw, bh, by = F(140), F(40), ph - F(52)
        cn = surfer.button(F(14), by, bw, bh, "cancel")
        cn.callback = lambda _v: self.ask("sheet_off")
        panel.add(cn)
        self.sheet_ctl["cancel"] = (px + F(14), py + by, bw, bh)
        # ...and the one that acts is RED here too, the same red as the
        # button that opened it: a confirm whose yes looks like its no
        # is a confirm nobody reads.
        self._flat_btn(panel, pw - F(154), by, bw, bh, "revert",
                       C_WARN, "revert_go", ctl=self.sheet_ctl,
                       ox=px, oy=py)
        self.ui.add(panel)
        self.sheet = [scrim, panel]

    def revert_doc(self):
        """Back to what is on the disk. Everything since is gone.

        `open_file` is the whole implementation, and that is the point:
        reverting IS opening it again, so the frame count, the hitboxes
        and the Animation chunk all come back off the file rather than
        being unwound from what is in memory."""
        p = self.path
        if not p:
            return
        if self.open_file(p):
            self.dirty_doc = False
            self._undo_clear()
            self.say("reverted to the last save of %s"
                     % p.rsplit("/", 1)[-1])

    def _sas_say(self, s):
        self.sas_note_text = s
        if self.sas_note is not None:
            self.sas_note.set_text(s)

    def _sas_set_dir(self, path):
        """ui.pick's answer — absolute, the picker's contract."""
        self.sas_dir = path
        self.sas_armed = False
        if self.sas_where is not None:
            self.sas_where.set_text(path)

    def saveas_go(self):
        if self.art is None or self.sas_name is None:
            return
        nm = self.sas_name.text.strip()
        if not nm:
            self._sas_say("it needs a name")
            return
        if "/" in nm or "\\" in nm or ".." in nm:
            # A name with a path in it is a write outside the folder the
            # panel names — friend's _art_name_ok rule, one screen up.
            self._sas_say("just a name - the folder is chosen above")
            return
        if not nm.lower().endswith(".png"):
            nm += ".png"
        dest = self.sas_dir or "."
        path = dest.rstrip("/") + "/" + nm
        # "The same file" has to survive the open path being relative:
        # a picture opened as `sheet.png` and saved-as into the cwd is
        # one file with two spellings, and arming on it would make plain
        # overwrite-in-place cost a mystery second tap.
        cur = self.path
        if cur and "/" not in cur:
            try:
                cur = os.getcwd().rstrip("/") + "/" + cur
            except OSError:
                pass
        exists = False
        try:
            os.stat(path)
            exists = True
        except OSError:
            pass
        if exists and path != cur and not self.sas_armed:
            # ARMED, not refused and not silently taken: the settings
            # reboot button's two-tap shape. Any edit to the name or a
            # new folder disarms it.
            self.sas_armed = True
            self._sas_say("%s exists - save again to replace it" % nm)
            return
        try:
            n = self._write(path)
        except Exception as e:                            # noqa: BLE001
            self._sas_say("could not save: %s" % e)
            return
        self.path = path
        self.name = nm
        self.head.set_text("pixie — %s" % nm)
        self.ui.retitle(nm)
        self.dirty_doc = False
        # Remembered, open_file's rule: the last thing saved is the
        # answer to "what am I editing" next boot.
        self.ui.save_data({"file": path})
        self.close_sheet()
        self.say("saved %s  %d frame%s  %d bytes"
                 % (nm, self.frames, "" if self.frames == 1 else "s", n))

    def toggle_play(self):
        """The native pane PLAYS it, which is the only way to see whether
        an animation reads — a row of stills cannot tell you that."""
        if self.art is None or self.frames < 2:
            return
        self.playing = not self.playing
        self.play.hidden = not self.playing
        self.psp.hidden = self.playing
        self.play.fps = float(self.meta.get("fps") or 10) if self.playing else 0
        if not self.playing:
            self.dirty = True

    # ---- zoom and pan
    def recell(self):
        if self.zoom < MIN_CELL:
            self.zoom = float(MIN_CELL)
        elif self.zoom > MAX_CELL:
            self.zoom = float(MAX_CELL)
        # SNAPPED to a whole number of pixels. The gesture stays
        # continuous — self.zoom is what the fingers move — but a cell
        # 3.4 px wide draws some columns 3 and some 4, and pixel art with
        # uneven pixels is the one thing this screen must not show.
        self.cell = int(self.zoom + 0.5)

    def clamp(self):
        """Keep the picture in the box: centred while it fits, and
        otherwise never dragged past its own edge."""
        if self.flat is None:
            return
        vw, vh = BOX_W / self.cell, BOX_H / self.cell
        # THE CEL, not the strip. Panning off the end of one drawing into
        # its neighbour would show you two at once.
        iw, ih = self.fw, self.fh
        self.vx = ((iw - vw) / 2.0 if iw <= vw
                   else min(max(self.vx, 0.0), iw - vw))
        self.vy = ((ih - vh) / 2.0 if ih <= vh
                   else min(max(self.vy, 0.0), ih - vh))

    def zoom_to(self, z, px, py):
        """Zoom about a point on the screen, keeping the source pixel
        under it where it is — which is what makes a pinch feel attached
        to the picture rather than to the box."""
        if self.flat is None:
            return
        sx = self.vx + (px - BOX_X) / self.cell
        sy = self.vy + (py - BOX_Y) / self.cell
        self.zoom = z
        self.recell()
        self.vx = sx - (px - BOX_X) / self.cell
        self.vy = sy - (py - BOX_Y) / self.cell
        self.clamp()
        self.dirty = True

    def nudge(self, d):
        self.zoom_to(self.zoom + d, BOX_X + BOX_W // 2, BOX_Y + BOX_H // 2)

    def pan(self, dx, dy):
        if self.flat is None:
            return
        self.vx -= dx / self.cell
        self.vy -= dy / self.cell
        self.clamp()
        self.dirty = True

    # ---- drawing
    def render(self):
        if self.flat is None:
            return
        self.psp.hidden = self.playing
        # A picture that FITS has nowhere to pan, so say which state the
        # box is in rather than letting a correct no-op read as a bug.
        self.cap.set_text("%s  %dx%d%s" % (
            self.name, self.fw, self.fh,
            "   cel %d/%d%s" % (self.cel + 1, self.frames,
                                "  *" if self.dirty_doc else "")
            if self.frames > 1 else ("  *" if self.dirty_doc else "")))
        fits = (self.fw <= BOX_W / self.cell
                and self.fh <= BOX_H / self.cell)
        self.hint.set_text("all of it fits - pinch, scroll or + to zoom in"
                           if fits else
                           "drag to pan  ~  pinch, scroll or + - to zoom")
        if self.cell >= BAKE_CELL:
            # A shape in flight is already IN flat (see _preview_draw),
            # so the bake shows the rubber band with no work here.
            self.bake()
        else:
            self.scaled()
        self._band_render()   # the band follows pan and zoom
        self.native()

    def scaled(self):
        """Low zoom: one sprite, `set_src` for the window and `scale` for
        the enlargement. Nothing per pixel happens anywhere."""
        if self.mode != "scale":
            self.mode = "scale"
            self.bsp.hidden = True
            self.zsp.hidden = False
            self.shown = ("scale",)
        cell = self.cell
        iw, ih = self.fw, self.fh
        sx = int(self.vx // 1)
        sy = int(self.vy // 1)
        # One cell of margin each way, so the partly-visible edge columns
        # are there to be clipped rather than missing.
        sw = BOX_W // cell + 2
        sh = BOX_H // cell + 2
        if sx < 0:
            sw += sx
            sx = 0
        if sy < 0:
            sh += sy
            sy = 0
        sw = max(1, min(sw, iw - sx))
        sh = max(1, min(sh, ih - sy))
        # ...offset into the STRIP only here, at the read.
        self.zsp.set_src(self.cel * self.fw + sx, sy, sw, sh)
        self.zsp.scale = float(cell)
        self.zsp.x_pos = int((sx - self.vx) * cell)
        self.zsp.y_pos = int((sy - self.vy) * cell)

    def bake(self):
        """High zoom: one `fill` per pixel into the box's own image, each
        cell a pixel short of its pitch so the paper shows as the grid."""
        if self.mode != "bake":
            self.mode = "bake"
            self.zsp.hidden = True
            self.bsp.hidden = False
            self.shown = ("bake",)
        cell = self.cell
        cv, mv, stride = self.canvas, self.pmv, self.pstride
        iw, ih = self.fw, self.fh
        cel = self.cel * self.fw
        cv.fill(C_VOID)
        # The paper the lines are drawn on — only where the image is, so
        # the void around it stays void rather than growing a border.
        #
        # CLIPPED IN PYTHON FIRST. surf_image_fill clips for itself, but
        # the binding takes int16s: a 1024 px image at cell 48 is 49,152
        # wide, which wraps NEGATIVE on the way in and fills nothing.
        ox = int(-self.vx * cell)
        oy = int(-self.vy * cell)
        px0, py0 = max(0, ox), max(0, oy)
        px1 = min(BOX_W, ox + iw * cell)
        py1 = min(BOX_H, oy + ih * cell)
        if px1 > px0 and py1 > py0:
            cv.fill(C_GRID, px0, py0, px1 - px0, py1 - py0)

        sx0 = max(0, int(self.vx // 1))
        sy0 = max(0, int(self.vy // 1))
        cols = min(iw - sx0, BOX_W // cell + 2)
        rws = min(ih - sy0, BOX_H // cell + 2)
        gap = cell - 1
        for gy in range(rws):
            y = oy + (sy0 + gy) * cell
            if y >= BOX_H:
                break
            base = (sy0 + gy) * stride + (cel + sx0) * 2
            for gx in range(cols):
                o = base + gx * 2
                cv.fill(mv[o] | (mv[o + 1] << 8),
                        ox + (sx0 + gx) * cell, y, gap, gap)
        # Writing an image is INVISIBLE to the compositor — it tracks
        # nodes — so a missing damage() is a box that never changes and
        # looks exactly like a viewer that stopped working.
        self.bsp.damage()

    def native(self):
        """The WHOLE cel, with the grid's window drawn on it.

        At 1:1 where it fits, and through `nat` — the strip downscaled
        until one cel fits the pane — where it does not, because a pane
        that clips is a pane that lies about how much picture there is:
        the bird sheet's crop landed exactly on cell boundaries and ten
        frames read as eight."""
        pane = self.pane
        img = self.nat if self.nat is not None else self.flat
        s = self.nat_s
        n = max(self.frames, 1)
        # Cel boundaries IN THE DRAWN IMAGE, so a downscale's rounding
        # cannot let a sliver of the neighbouring cel show: boundary i
        # is i*img.w//n whatever the scale did to the total width.
        b0 = (self.cel * img.w) // n
        cw = max(1, (self.cel + 1) * img.w // n - b0)
        ch = img.h
        pane.fill(C_PANE)
        px = (NAT_W - cw) // 2
        py = (NAT_H - ch) // 2
        # ONE CEL. blit takes no source rect from Python, so the whole
        # strip goes in at an offset that lands the wanted cel where it
        # belongs and the pane's own edges clip the rest — the same trick
        # _copy_cel uses, and the reason neither needs a pixel loop.
        pane.blit(img, px - b0, py)
        # ...and MASK its neighbours. The pane's own edges clip the rest
        # of the strip only when the strip is wider than the pane, which
        # for a small sprite it is not — so five cels of a walk cycle all
        # showed at once in the view whose whole job is to show ONE.
        if self.frames > 1:
            pane.fill(C_PANE, 0, 0, px, NAT_H)
            pane.fill(C_PANE, px + cw, 0, NAT_W - px - cw, NAT_H)
        # Four fills, not four rects: a rect cannot be resized, so an
        # outline of nodes would be destroyed and rebuilt every frame a
        # finger moves.
        #
        # CLAMPED TO THE PICTURE, in the DRAWN image's coordinates —
        # source coordinates times the pane's scale. The window is
        # bigger than the image whenever the image fits, so an unclamped
        # box slides off up and to the left and draws its two remaining
        # sides in the corner of the pane — which reads as a stray
        # rectangle rather than as "you are looking at all of it".
        vw, vh = BOX_W / self.cell, BOX_H / self.cell
        mx0, my0 = max(0, int(self.vx * s)), max(0, int(self.vy * s))
        mx1 = min(cw, int((self.vx + vw) * s + 0.999))
        my1 = min(ch, int((self.vy + vh) * s + 0.999))
        rw, rh = max(1, mx1 - mx0), max(1, my1 - my0)
        x0, y0 = px + mx0, py + my0
        pane.fill(C_MARK, x0, y0, rw, 1)
        pane.fill(C_MARK, x0, y0 + rh - 1, rw, 1)
        pane.fill(C_MARK, x0, y0, 1, rh)
        pane.fill(C_MARK, x0 + rw - 1, y0, 1, rh)
        self.psp.damage()

    # ---- input
    def ask_files(self):
        # Opening the dialog from inside its own button's handler is
        # fine; what may not happen here is the OPEN, which rebuilds the
        # tree this dispatch is walking. ui.pick defers that itself — the
        # callback runs from pick_tick(), a frame later.
        ui.pick(self.open_file, title="Open a picture", ok="Open",
                exts=IMG_EXT)

    def gestures(self, pts):
        """One finger pans, two pinch. Polled rather than dispatched:
        `on_touch` hands an app ONE stream, and a pinch is two.

        Ownership is decided by a contact's FIRST sample, paint.py's
        rule: a drag that starts on the task bar or on the native pane
        must not start panning the moment it crosses into the box.

        **It takes the CONTACT LIST rather than calling `touches()`**,
        and that is not tidiness — it is the only way this is testable.
        `surfer.touches()` asks the HAL what is on the glass, and
        `surfer._touch` injects into the DISPATCH; the one cannot fake
        the other, so a test that pushed two synthetic fingers would find
        `touches()` still reporting the mouse. A function of the list is
        a function a test can hand a list. (`ui.dirs_from_held` is the
        same shape for the same reason.)"""
        seen = []
        mine = []
        for t in pts:
            tid, x, y = t[0], t[1], t[2]
            seen.append(tid)
            if tid not in self.own and tid not in self.skip:
                # The floating zoom buttons live INSIDE the box, so a
                # contact that starts on one belongs to the WIDGET —
                # without this a tap on + would also paint a pixel
                # under it, or pan the view a hair.
                on_zoom = any(zx <= x < zx + zw and zy <= y < zy + zh
                              for zx, zy, zw, zh in self.zoom_ctl.values())
                if not on_zoom and BOX_X <= x < W and BOX_Y <= y < H:
                    self.own.append(tid)
                else:
                    self.skip.append(tid)
            if tid in self.own:
                mine.append((x, y))
        self.own = [i for i in self.own if i in seen]
        self.skip = [i for i in self.skip if i in seen]

        if len(mine) >= 2:
            self.g1 = None
            if self.stroke is not None:
                # A second finger is a pinch, not art — but a pen's
                # daubs already landed, so the step still banks. A
                # shape's rubber band vanishes uncommitted, which is
                # what cancelling means.
                self.stroke = None
                self._preview_clear()
                self._drop_sel()
                self._band_render()
                self._push_snap()
            if self.hb_drag is not None:
                # ...and a box in flight vanishes uncommitted, the
                # shape tools' rule for a second finger.
                self.hb_drag = None
                self._band_render()
            (ax, ay), (bx, by) = mine[0], mine[1]
            dx, dy = bx - ax, by - ay
            d = (dx * dx + dy * dy) ** 0.5
            cx, cy = (ax + bx) / 2.0, (ay + by) / 2.0
            if self.g2 is None or d < 1.0:
                # Anchor on the SPREAD and the zoom it started from, so
                # the pinch is a ratio against where it began rather than
                # an accumulation of per-frame ratios that drifts.
                self.g2 = (d, self.zoom, cx, cy)
                return
            d0, z0, pcx, pcy = self.g2
            self.pan(cx - pcx, cy - pcy)
            self.g2 = (d0, z0, cx, cy)
            self.zoom_to(z0 * d / d0, cx, cy)
        elif len(mine) == 1:
            self.g2 = None
            x, y = mine[0]
            # ON THE EDIT TAB A FINGER IS THE TOOL — the whole point of
            # the tab. `hand` keeps the pan, and the pinch above still
            # zooms, so nothing is lost, only defaulted differently.
            if self.editing():
                self.g1 = None
                self.stroke_to(x, y)
            elif self.hb_active():
                # ON THE HITBOXES TAB A FINGER DRAWS A BOX — the Edit
                # tab's bargain: the pinch still pans and zooms, so
                # nothing is lost, only defaulted differently.
                self.g1 = None
                self.hb_drag_to(x, y)
            else:
                if self.g1 is not None:
                    self.pan(x - self.g1[0], y - self.g1[1])
                self.g1 = (x, y)
        else:
            self.g1 = self.g2 = None
            if self.stroke is not None:
                self.stroke_end()
            if self.hb_drag is not None:
                self.hb_drag_end()

    def scrolled(self, evs):
        """A wheel over the box zooms it, about the pointer.

        THIS IS THE LAPTOP'S PINCH. surfer feeds `touches()` from DIRECT
        touch devices only — a mac trackpad is INDIRECT_ABSOLUTE, and
        taking it would inject a contact every time a palm rested on it
        — so two fingers there can never be a pinch, and a two-finger
        scroll is a WHEEL. Same gesture, same hand, the one surfer can
        actually deliver.

        A list of events rather than a poll, for `gestures`' reason: a
        function of what came in is a function a test can hand a list.
        `surfer.wheel()` only ever reports what no scrollview took, so
        the Files dialog scrolls under the same gesture without this
        seeing any of it.

        A cell a notch is the right rate because the zoom is INTEGER
        anyway: WHEEL_PX-sized deltas divided down to a fraction of a
        cell would spend three notches doing nothing visible."""
        for x, y, _dx, dy in evs:
            if not (BOX_X <= x < W and BOX_Y <= y < H) or not dy:
                continue
            self.zoom_to(self.zoom + (1 if dy < 0 else -1), x, y)

    def keys(self):
        """A desktop has no second finger. `+`/`-` zoom about the middle,
        the arrows pan a tenth of the box, `0` is native and `m` is the
        biggest cell there is.

        ON THE CANVAS TAB the keys feed the focused field instead — a
        textinput has no keyboard of its own, and a `4` that zoomed the
        grid while you typed a width would be the tracker's overloading
        bug without the tracker's excuse."""
        if self.tabs.value == 2:
            for k in surfer.keys():
                if k[0] == surfer.KEY_ENTER:
                    # ENTER COMMITS THE FIELD YOU ARE IN, which now
                    # means two different operations: the size pair
                    # resizes, the angle turns. Enter that always
                    # resized would reshape the document from the
                    # rotate row, which is a long way from what was
                    # asked and is not one of the things undo keeps.
                    self.ask("cv_free" if self.cv_focus is self.cv_ang
                             and self.cv_ang is not None else "cv_resize")
                elif self.cv_focus is not None:
                    self.cv_focus.key(k)
            return
        for kind, text, _shift, _ctrl in surfer.keys():
            if kind == surfer.KEY_TEXT:
                if text in ("+", "="):
                    self.nudge(1)
                elif text in ("-", "_"):
                    self.nudge(-1)
                elif text == "0":
                    self.zoom_to(MIN_CELL, BOX_X + BOX_W // 2,
                                 BOX_Y + BOX_H // 2)
                elif text == "m":
                    self.zoom_to(MAX_CELL, BOX_X + BOX_W // 2,
                                 BOX_Y + BOX_H // 2)
                elif text == "[" or text == ",":
                    self.goto(self.cel - 1)
                elif text == "]" or text == ".":
                    self.goto(self.cel + 1)
                elif text == " ":
                    self.toggle_play()
                elif text == "n":
                    self.dup_frame()
                elif text == "s":
                    self.save()
                elif text in ("z", "\x1a"):
                    # z, and ctrl-z as its control character — the
                    # chord every hand tries first.
                    self.undo()
                elif text in ("x", "\x18"):
                    self.sel_cut()
                elif text == "c":
                    # plain c only: ctrl-c is the machine's interrupt
                    self.sel_copy()
                elif text in ("v", "\x16"):
                    self.sel_paste()
            elif kind == surfer.KEY_LEFT:
                self.pan(BOX_W // 10, 0)
            elif kind == surfer.KEY_RIGHT:
                self.pan(-(BOX_W // 10), 0)
            elif kind == surfer.KEY_UP:
                self.pan(0, BOX_H // 10)
            elif kind == surfer.KEY_DOWN:
                self.pan(0, -(BOX_H // 10))

    def frame(self):
        # THE OUTLINES FOLLOW THE TAB, and nothing else notices a tab
        # change — the tabs widget owns the page switch and tells nobody.
        # Entering the Hitboxes tab puts the boxes up; leaving takes
        # them down and drops a box in flight.
        if self.tabs.value != self._last_tab:
            self._last_tab = self.tabs.value
            self.hb_drag = None
            self._band_render()
            self.dirty = True
        # A strip button ASKS and this acts, one frame later: those
        # handlers run inside surfer's touch dispatch and every one of
        # them rebuilds the very group being walked. The launcher's rule,
        # and the editor's Quit button's.
        if self.pending is not None:
            what, arg = self.pending
            self.pending = None
            if what == "pick":
                self.goto(arg)
            elif what == "dup":
                self.dup_frame()
            elif what == "del":
                self.del_frame()
            elif what == "save":
                self.save()
            elif what == "play":
                self.toggle_play()
            elif what == "cels":
                self.open_sheet()
            elif what == "slice":
                # Answering the one question closes the sheet: you came
                # to say how many, and Play is what you do next.
                self.set_frames(arg)
                self.close_sheet()
            elif what == "fps":
                self.set_fps(arg)
            elif what == "tool":
                self.tool = arg
                self.stroke = None
                self._preview_clear()
                self._drop_sel()
                self._band_render()
                self._push_snap()
                self._retool()
            elif what == "undo":
                self.undo()
            elif what == "cut":
                self.sel_cut()
            elif what == "copy":
                self.sel_copy()
            elif what == "paste":
                self.sel_paste()
            elif what == "pen_size":
                self.pen = arg
                self._retool()
            elif what == "swap":
                self.ink, self.ink2 = self.ink2, self.ink
                self._redot()
            elif what == "noink":
                self.ink = (0, 0, 0, 0)
                self._redot()
            elif what == "cv_resize":
                self.cv_resize(bool(arg))
            elif what == "cv_trim":
                self.cv_trim()
            elif what == "cv_free":
                self.cv_free()
            elif what == "note_revert":
                self.note_revert()
            elif what == "note_dismiss":
                self.unsay()
            elif what == "cv_rot":
                self.cv_rot(arg)
            elif what == "cv_flip":
                self.cv_flip(arg)
            elif what == "hb_sel":
                self.hb_sel = arg
                self.build_hb_rows()
                self._band_render()
            elif what == "hb_step":
                if self.hbs:
                    cur = self.hb_sel if self.hb_sel is not None else 0
                    self.hb_sel = max(0, min(len(self.hbs) - 1, cur + arg))
                    self.build_hb_rows()
                    self._band_render()
            elif what == "hb_move":
                self.hb_change(arg[0], arg[1], 0, 0)
            elif what == "hb_size":
                self.hb_change(0, 0, arg[0], arg[1])
            elif what == "hb_del":
                self.hb_del()
            elif what == "cv_focus":
                self.cv_focus = arg
                for ti in (self.cv_w, self.cv_h, self.cv_ang):
                    if ti is not None:
                        ti.focus(ti is arg)
            elif what == "new":
                # ASK before discarding work; go straight through when
                # there is nothing to lose.
                if self.art is not None and self.dirty_doc:
                    self.open_newconfirm()
                else:
                    self.new_doc()
            elif what == "new_go":
                self.close_sheet()
                self.new_doc()
            elif what == "new_save":
                self.close_sheet()
                if self.path:
                    self.save()
                    if not self.dirty_doc:      # the save really landed
                        self.new_doc()
                else:
                    # A blank has no file to save into: hand the person
                    # to Save As instead, and New is one tap away after.
                    self.open_saveas()
            elif what == "revert":
                # NOTHING TO REVERT TO is said rather than asked. A
                # dialog whose yes cannot do anything is worse than the
                # sentence explaining why — and a picture that has never
                # been saved (a blank, or one atlas handed over) has no
                # file behind it at all.
                if not self.path:
                    self.say("nothing saved yet - Save as gives it a file")
                elif self.art is None:
                    self.say("nothing open")
                else:
                    self.open_revertconfirm()
            elif what == "revert_go":
                self.close_sheet()
                self.revert_doc()
            elif what == "saveas":
                self.open_saveas()
            elif what == "saveas_go":
                self.saveas_go()
            elif what == "sas_pick":
                ui.pick(self._sas_set_dir, title="Save into which folder?",
                        ok="Save here", exts=(), dirs=True,
                        start=self.sas_dir)
            elif what == "sheet_off":
                self.close_sheet()
        # THE PICKER OWNS THE INPUT WHILE IT IS UP, and the keys and the
        # wheel are DRAINED rather than ignored: a pinch or a scroll aimed
        # at the dialog would otherwise pile up and all arrive at the
        # canvas the moment it closes. The Cels sheet is the same bargain:
        # its scrim swallows the DISPATCHED touches, but gestures() POLLS
        # the contact list and the wheel and would pan straight through it.
        # ui.chrome_grabbing() is that same bargain for the MACHINE's
        # chrome — the Apps launcher, an alert — which a poll draws
        # under exactly as it would the picker.
        if not ui.chrome_grabbing() and not self.sheet:
            self.gestures(surfer.touches())
            self.scrolled(surfer.wheel())
            self.keys()
        else:
            # Drained, so nothing piles up — and Save As's name field is
            # the one place a key still MEANS something: a textinput has
            # no keyboard of its own (midicontrol's bargain), so the app
            # feeds the focused field and only that field. Never while
            # the folder picker is over the top of it.
            for k in surfer.keys():
                if ui.pick_open():
                    continue
                if k[0] == surfer.KEY_ESC:
                    self.ask("sheet_off")
                elif self.sas_name is not None:
                    if k[0] == surfer.KEY_ENTER:
                        self.ask("saveas_go")
                    elif self.sas_name.key(k):
                        # An edit disarms the overwrite question: it is
                        # about the name it was asked about.
                        self.sas_armed = False
            surfer.wheel()        # ...and the wheel the list left behind
        # Everything downstream of a changed pixel, ONCE a frame however
        # many the stroke touched.
        if self.px_dirty:
            self._edited()
        if self.dirty:
            self.dirty = False
            self.render()
        return True

    def closing(self):
        # Sprites first, then images: a sprite outliving its pixels draws
        # from freed memory and MicroPython exits with status 0 and no
        # traceback anywhere. The palette's icon sprites and their atlas
        # are the same bargain.
        self.drop_art()
        self.bsp.destroy()
        self.psp.destroy()
        for sp in self.icon_sprites:
            sp.destroy()
        del self.icon_sprites[:]
        if self.ovsp is not None:
            self.ovsp.destroy()
        for img in (self.canvas, self.pane, self.icon_img, self.ov):
            if img is not None:
                img.destroy()
        self.icon_img = None


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Pixie().present()
if __name__ == "__main__":
    ui.run_standalone()
