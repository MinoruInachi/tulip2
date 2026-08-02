# paint — a multitouch scribble pad, built to look at the touchscreen.
#
# The point is CALIBRATION: draw along the bezels and into the corners
# and see whether the ink lands under your finger. So the canvas is the
# whole screen bar a tool strip, and every contact the panel reports
# draws its own stroke at once — the GT911 gives 5 with stable track
# ids, and following an id is what makes a stroke a stroke rather than a
# scatter of dots.
#
# Three things about how it is put together:
#
# - **Ink goes into an IMAGE, not into nodes.** A stroke is
#   `img.line(...)` into one big canvas image and the tiles over it are
#   repainted; there is no node per stroke. That keeps the node pool out
#   of it entirely (surfer's is 4096 for the whole machine) and it obeys
#   DESIGN.md's rule about the frame path — drawing happens on a touch
#   event, never in compose.
# - **The canvas is TILED**, 8x5 sprites over that one image, each
#   `set_src`-ing its own cell. `node.damage()` has no rect form, so one
#   full-canvas sprite would repaint 896x560 on every frame a finger
#   moves — ~17 ms on the P4X, which is most of a frame and exactly the
#   lag a calibration test must not have. A stroke touches one or two
#   112px tiles, so it costs about a fortieth of that.
# - **`surfer.touches()` bypasses widget dispatch.** It is a raw poll of
#   the panel: it knows nothing about the slider or the swatches, so the
#   app owns the exclusion. A contact whose FIRST sample is over the
#   tool strip is remembered as not-ours and never draws, even if it
#   later slides onto the canvas — otherwise dragging the width slider
#   would paint a line the moment your thumb crossed the edge.
#
# `surfer.touches()` is the same call on both backends: the desktop hal
# reports the held mouse as contact 0, so this runs under `make run`
# with one finger and on the panel with five, on one code path.
import surfer

import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H

# 128 is chosen so the canvas is 896x560, which tiles EXACTLY 8x5 at
# 112 — no partial edge tiles to special-case in the damage maths.
STRIP_W = 128
CX = STRIP_W                      # canvas origin on screen; y origin is 0
CW, CH = W - STRIP_W, H
TILE = 112
TX, TY = CW // TILE, CH // TILE   # 8 x 5 = 40 sprites

PAPER = surfer.rgb(250, 250, 252)
FACE = surfer.rgb(38, 40, 48)     # tool strip
EDGE = surfer.rgb(22, 24, 30)
SEL = surfer.rgb(255, 255, 255)   # selected swatch ring
INK = surfer.rgb(226, 230, 238)
DIM = surfer.rgb(140, 146, 160)

# Eight to start with. The last is paper-white on purpose: on white
# paper that IS the eraser, and it costs nothing to provide.
PALETTE = [(20, 20, 24), (220, 40, 40), (240, 130, 30), (240, 205, 40),
           (60, 180, 70), (40, 110, 220), (150, 60, 200), (250, 250, 252)]

SW = 48                           # swatch side
MIN_W, MAX_W = 1, 34              # brush width ends of the slider


class Paint(ui.App):
    def build(self):
        scene = surfer.group(0, 0)
        self.ui.add(scene)
        self.scene = scene

        # ---------------------------------------------------------- canvas
        self.canvas = surfer.image_new(CW, CH, 0)      # 0 = opaque 565
        self.canvas.fill(PAPER)
        self.tiles = []
        for ty in range(TY):
            for tx in range(TX):
                sp = surfer.sprite(self.canvas, CX + tx * TILE, ty * TILE)
                sp.set_src(tx * TILE, ty * TILE, TILE, TILE)
                scene.add(sp)
                self.tiles.append(sp)

        # ------------------------------------------------------ tool strip
        scene.add(surfer.rect(0, 0, STRIP_W, H, FACE))
        scene.add(surfer.rect(STRIP_W - 2, 0, 2, H, EDGE))

        # the working copy: the picker edits THIS, not the PALETTE
        # constant, so a restart comes back to the shipped eight.
        self.palette = [surfer.rgb(*c) for c in PALETTE]
        self.color = self.palette[0]
        self.slot = 0
        self.width = 6
        self.picker = False
        self.contacts = None
        self.live = {}      # track id -> last (x, y) IN CANVAS COORDS
        self.ignore = set()  # ids that began on the strip: never ours

        # --- swatches: 2 cols x 4 rows.
        # A thing you can tap is a GROUP with the handler on it, sized by
        # set_clip — not a rect with something drawn over it, which leaves
        # only the gaps clickable.
        self.rings, self.chips = [], []
        for i in range(8):
            sx = 12 + (i % 2) * (SW + 8)
            sy = 12 + (i // 2) * (SW + 8)
            g = surfer.group(sx, sy)
            g.set_clip(SW, SW)
            ring = surfer.rect(0, 0, SW, SW, SEL if i == 0 else FACE)
            chip = surfer.rect(4, 4, SW - 8, SW - 8, surfer.rgb(*PALETTE[i]))
            g.add(ring)
            g.add(chip)

            def picked(phase, _x, _y, i=i):   # i=i: bind now, not at call
                if phase == 0:
                    self.select(i)
            g.on_touch = picked
            scene.add(g)
            self.rings.append(ring)
            self.chips.append(chip)

        # --- colour-picker icon. Drawn, not baked: three overlapping discs
        # read as "colour" at 48px and cost no asset.
        self.icon = surfer.image_new(SW, SW, 0)
        self.icon.fill(FACE)
        self.icon.circle(18, 19, 12, surfer.rgb(220, 60, 60))
        self.icon.circle(30, 19, 12, surfer.rgb(60, 190, 90))
        self.icon.circle(24, 31, 12, surfer.rgb(70, 130, 235))
        ig = surfer.group(12, 240)
        ig.set_clip(SW, SW)
        ig.add(surfer.sprite(self.icon, 0, 0))
        ig.on_touch = (lambda phase, _x, _y:
                       self.toggle_picker() if phase == 0 else None)
        scene.add(ig)

        clear_b = surfer.button(68, 240, SW, SW, "clr")
        scene.add(clear_b)
        clear_b.callback = self.clear

        # --- width slider. w > h, so the SHAPE makes it horizontal; value
        # is a float 0..1. The height is not free to choose: a horizontal
        # slider is refused outright unless h >= the transposed cap's
        # height (40 here), and `slider create failed` is all it says.
        wid = surfer.slider(12, 302, 104, 44)
        scene.add(wid)

        # --- brush preview: a dot at the live colour and width. An image
        # again, because a rect cannot be resized (n.w is read-only) and a
        # widget has no size setter either.
        self.prev = surfer.image_new(104, 72, 0)
        self.prev_sp = surfer.sprite(self.prev, 12, 356)
        scene.add(self.prev_sp)

        wid.callback = self.width_moved
        wid.value = float(self.width - MIN_W) / (MAX_W - MIN_W)

        # --- readout. The number that matters for calibration is where
        # the panel THINKS your finger is, so show it live.
        self.read = surfer.label("0 contacts", 10, 442, DIM, ui.FONT_SMALL)
        scene.add(self.read)
        scene.add(surfer.label("id x,y", 10, 462, DIM, ui.FONT_SMALL))
        self.coords = surfer.label("-", 10, 482, INK, ui.FONT_SMALL)
        scene.add(self.coords)

        # ------------------------------------------------- picker overlay
        # Built once and hidden, not built per open: `hidden` is
        # write-only on a node, so which one is up lives in self.picker
        # instead of being read back off the tree.
        self.pg = surfer.group(0, 0)
        self.pg.add(surfer.rect(CX + 40, 60, 240, 250, EDGE))
        self.pg.add(surfer.label("set this swatch", CX + 56, 74, INK,
                                 ui.FONT_SMALL))
        cp = surfer.colorpicker(CX + 56, 100, 180)
        self.pg.add(cp)
        self.pg.hidden = True
        scene.add(self.pg)
        cp.callback = self.chose

        self.draw_preview()

    # ------------------------------------------------------------ tools
    def select(self, i):
        self.rings[self.slot].set_color(FACE)
        self.rings[i].set_color(SEL)
        self.slot = i
        self.color = self.palette[i]
        self.draw_preview()

    def chose(self, col):
        self.palette[self.slot] = col
        self.chips[self.slot].set_color(col)
        self.color = col
        self.draw_preview()

    def toggle_picker(self):
        self.picker = not self.picker
        self.pg.hidden = not self.picker
        self.forget()      # a finger mid-stroke must not resume through it

    def draw_preview(self):
        self.prev.fill(FACE)
        r = self.width // 2
        self.prev.circle(52, 36, r if r > 0 else 1, self.color)
        self.prev_sp.damage()

    def width_moved(self, v):
        self.width = int(MIN_W + v * (MAX_W - MIN_W) + 0.5)
        self.draw_preview()

    def clear(self, _v=None):
        self.canvas.fill(PAPER)
        for sp in self.tiles:
            sp.damage()
        self.forget()

    # ---------------------------------------------------------- painting
    def forget(self):
        self.live.clear()
        self.ignore.clear()

    def mark(self, dirty, x0, y0, x1, y1, pad):
        lo_x = int(min(x0, x1)) - pad
        hi_x = int(max(x0, x1)) + pad
        lo_y = int(min(y0, y1)) - pad
        hi_y = int(max(y0, y1)) + pad
        tx0 = max(0, lo_x // TILE)
        tx1 = min(TX - 1, hi_x // TILE)
        ty0 = max(0, lo_y // TILE)
        ty1 = min(TY - 1, hi_y // TILE)
        for ty in range(ty0, ty1 + 1):
            for tx in range(tx0, tx1 + 1):
                dirty.add(ty * TX + tx)

    def deactivate(self):
        self.forget()

    def frame(self):
        if self.picker:
            return True
        pts = surfer.touches()
        seen = set()
        dirty = set()
        col, wd = self.color, self.width
        pad = wd // 2 + 2
        for t in pts:
            tid, sx, sy = t[0], t[1], t[2]
            seen.add(tid)
            if tid in self.ignore:
                continue
            x, y = sx - CX, sy
            if tid not in self.live:
                # First sample decides ownership for the whole contact:
                # a drag that STARTS on the strip belongs to the widget
                # under it, and must not start painting when it crosses.
                if sx < CX:
                    self.ignore.add(tid)
                    continue
                self.canvas.circle(x, y, wd / 2.0 if wd > 1 else 1, col)
                self.mark(dirty, x, y, x, y, pad)
            else:
                lx, ly = self.live[tid]
                # round caps and joins, so a fast flick is still a line
                self.canvas.line(lx, ly, x, y, col, wd)
                self.mark(dirty, lx, ly, x, y, pad)
            self.live[tid] = (x, y)

        for tid in [k for k in self.live if k not in seen]:
            del self.live[tid]
        for tid in [k for k in self.ignore if k not in seen]:
            self.ignore.discard(tid)

        for i in dirty:
            self.tiles[i].damage()

        n = len(pts)
        if n != self.contacts:
            self.contacts = n
            self.read.set_text("%d contact%s" % (n, "" if n == 1 else "s"))
        self.coords.set_text(" ".join("%d:%d,%d" % (t[0], t[1], t[2])
                                      for t in pts[:3]) if pts else "-")
        return True

    def closing(self):
        # A surfer Image is NOT freed when Python drops it — only
        # destroy() releases the pixels, and this canvas is ~1 MB. Nodes
        # first, then the image they were drawn from: quit() runs this
        # hook BEFORE it destroys the group, so the sprites over the
        # canvas have to go by hand here.
        for sp in self.tiles:
            sp.destroy()
        self.prev_sp.destroy()
        self.canvas.destroy()
        self.prev.destroy()
        self.icon.destroy()


if __name__ == "__main__":      # imported by tulip mode -> screen is up
    surfer.init(ui.W, ui.H)
Paint().present()
if __name__ == "__main__":
    ui.run_standalone()
