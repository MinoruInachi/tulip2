"""nodes -- a touch node editor, the seed of a max/pd for Tulip.

A PALETTE of generators down the left; a CANVAS on the right that pans
with a finger and zooms with a pinch (a wheel, or +/- on a laptop);
nodes dragged out of the palette onto it; PATCH CORDS rubber-banded from
an output port to an input port; and a tap on a node opening an
INSPECTOR of surfer knobs over it. Every source that can reach the
`audio out` node through the cords actually sounds, through one Oscs
block per source, so the graph is the patch and not a picture of one.

What is here, and why it is shaped this way:

- **A node is ONE baked image behind a sprite**, one face per KIND
  (title bar, port dots, port names), shared by every node of that kind.
  The sprite's `.scale` is the zoom, which is the compositor's own
  transform -- a zoom costs the machine nothing and the app no redraw.
  The sprite sits in a GROUP clipped to its scaled size with the touch
  handler on the group, so a hit does not depend on how the hal
  measures a scaled sprite.
- **The cords live in the PAPER**: the canvas background is an Image,
  and every cord is a bezier drawn into it. A node that moves marks the
  paper dirty and `frame()` redraws it ONCE, however many moves the
  frame carried -- so the cords follow the node at frame rate and a
  held drag costs one redraw a frame, never one a touch event.
- **A port drag is answered on UP by arithmetic**, not by a node under
  the finger: every input port on every node is a known point in world
  space, and the nearest inside a fingertip's radius takes the cord. A
  connected input dragged off picks its cord UP, so a cord is deleted by
  dropping it on nothing.
- **A tap ASKS and `frame()` ACTS** -- the launcher's rule. The palette
  ghost, the inspector, node deletion and re-ordering all destroy nodes,
  and a handler runs from inside the dispatch that is walking them.
- **Widgets are surfer's**: the inspector's knobs, selector, textinput
  and buttons. Their callbacks only write PARAMS and readouts.

Not here yet, deliberately: node types beyond the four, video, saving
to a named file, cords you can tap to delete, and a run/stop transport.
"""
import math

import surfer

import ui
import synth

amy = synth.amy

W, H = ui.W, ui.APP_H
px = ui.px

# ---- palette / canvas geometry, in points ------------------------------
PAL_W = px(150)
ROW_H = px(44)
CANVAS_X = PAL_W
CW, CH = W - PAL_W, H

# ---- a node's geometry, in WORLD units (zoom 1 = one pixel) --------------
NODE_W = 128
TITLE_H = 22
PORT_PITCH = 22
PORT_R = 6            # the dot's radius
PORT_INSET = 9        # the dot's centre, in from the edge
PAD = 6

ZOOM_MIN, ZOOM_MAX = 0.5, 2.5
TAP_SLOP = 6          # px -- under surfer's 8, the scrollview's steal
GRID = 48             # world units between paper lines

# ---- colours -------------------------------------------------------------
C_PAPER = surfer.rgb(30, 34, 44)
C_GRIDL = surfer.rgb(40, 45, 58)
C_PAL = surfer.rgb(44, 48, 60)
C_PAL_ROW = surfer.rgb(58, 63, 78)
C_PAL_HOT = surfer.rgb(88, 96, 120)
C_INK = surfer.rgb(236, 238, 244)
C_DIM = surfer.rgb(160, 166, 180)
C_BODY = surfer.rgb(70, 76, 96)
C_TITLE = {
    "osc": surfer.rgb(214, 108, 40),
    "audioin": surfer.rgb(60, 150, 90),
    "audioout": surfer.rgb(60, 110, 200),
    "mixer4": surfer.rgb(150, 70, 170),
}
C_PORT_IN = surfer.rgb(120, 220, 255)
C_PORT_OUT = surfer.rgb(255, 214, 90)
C_CORD = surfer.rgb(255, 214, 90)
C_CORD_LIVE = surfer.rgb(255, 255, 255)
C_SCRIM = surfer.rgb(0, 0, 0)
C_PANEL = surfer.rgb(52, 56, 70)
C_PANEL_EDGE = surfer.rgb(110, 118, 140)
C_RED = surfer.rgb(200, 60, 50)
C_KNOB = surfer.rgb(205, 210, 225)   # the A8 art's tint: chrome reads dim on this panel

WAVES = (("sine", amy.SINE), ("pulse", amy.PULSE), ("saw", amy.SAW_DOWN),
         ("tri", amy.TRIANGLE), ("noise", amy.NOISE))

# ---- the generators ----------------------------------------------------
# kind -> title, input port names, output port names, default params.
# Port ORDER is the wire: a cord is (src, out index, dst, in index).
KINDS = {
    "osc": ("AMY osc", (), ("L", "R"),
            {"freq": 220.0, "wave": 0, "amp": 0.5}),
    "audioin": ("audio in", (), ("L", "R"), {}),
    "audioout": ("audio out", ("L", "R"), (), {}),
    "mixer4": ("mixer4",
               ("1L", "1R", "2L", "2R", "3L", "3R", "4L", "4R"), ("L", "R"),
               {"vol1": 0.8, "vol2": 0.8, "vol3": 0.8, "vol4": 0.8,
                "pan1": 0.5, "pan2": 0.5, "pan3": 0.5, "pan4": 0.5}),
}
PALETTE = ("osc", "audioin", "audioout", "mixer4")

snd = synth.Group("nodes")


def node_h(kind):
    _t, ins, outs, _p = KINDS[kind]
    return TITLE_H + max(len(ins), len(outs), 1) * PORT_PITCH + PAD


def port_pos(kind, out, i):
    """A port's centre in NODE-LOCAL world units."""
    x = NODE_W - PORT_INSET if out else PORT_INSET
    return x, TITLE_H + PORT_PITCH // 2 + i * PORT_PITCH


def freq_of(v):
    """knob 0..1 -> Hz, log over 20..5000"""
    return 20.0 * math.pow(250.0, v)


def knob_of_freq(f):
    f = min(5000.0, max(20.0, f))
    return math.log(f / 20.0) / math.log(250.0)


class Node:
    """One box on the canvas. World position, params, and the two
    surfer nodes that draw it (a clipped group holding a scaled sprite).
    `oscs` is the AMY block for a SOURCE, allocated when the node is
    made and released with it."""

    def __init__(self, nid, kind, x, y, params=None):
        self.id = nid
        self.kind = kind
        self.x, self.y = x, y
        self.params = dict(KINDS[kind][3])
        if params:
            self.params.update(params)
        self.h = node_h(kind)
        self.group = None
        self.sprite = None
        self.oscs = None
        self.sounding = False

    @property
    def title(self):
        return KINDS[self.kind][0]

    @property
    def ins(self):
        return KINDS[self.kind][1]

    @property
    def outs(self):
        return KINDS[self.kind][2]


class Nodes(ui.App):
    def build(self):
        self.faces = {}            # kind -> baked Image (shared)
        self.nodes = []            # Node, in draw order
        self.cords = []            # (src Node, out i, dst Node, in i)
        self.next_id = 1
        self.zoom = 1.0
        self.ox, self.oy = 0, 0    # pan, in screen pixels
        self.todo = []             # deferred actions: run in frame()
        self.paper_dirty = True
        self.audio_dirty = True
        self.drag = None           # the gesture in flight, or None
        self.band = None           # live cord: (x0, y0, x1, y1) screen
        self.pinch = None
        self.inspector = None
        self.insp_node = None
        self.focused = None        # textinput taking keys
        self.pal_hot = None
        self.pal_ghost = None
        self.placed = 0            # taps that placed a node at centre

        for k in PALETTE:
            self.faces[k] = self._bake_face(k)

        # -- the canvas: paper (the cords) under the nodes, clipped --
        self.canvas = surfer.group(CANVAS_X, 0)
        self.canvas.set_clip(CW, CH)
        self.paper_img = surfer.image_new(CW, CH)
        self.paper = surfer.sprite(self.paper_img, 0, 0)
        self.paper.on_touch = self._paper_touch
        self.canvas.add(self.paper)
        self.ui.add(self.canvas)

        # -- the palette --
        self._build_palette()

        # -- zoom buttons, floating at the canvas' bottom-right --
        bw, bh = px(44), px(36)
        self.zin = surfer.button(W - 2 * bw - 14, H - bh - 8, bw, bh, "+")
        self.zin.callback = lambda _v: self._zoom_by(1.25)
        self.zout = surfer.button(W - bw - 8, H - bh - 8, bw, bh, "-")
        self.zout.callback = lambda _v: self._zoom_by(0.8)
        self.ui.add(self.zin)
        self.ui.add(self.zout)

        self.hint = surfer.label("", CANVAS_X + 10, H - 26, C_DIM,
                                 ui.FONT_SMALL)
        self.ui.add(self.hint)

        self._load()
        if not self.nodes:
            self._starter()
        self._say("drag a generator onto the canvas - tap a node to "
                  "inspect it - drag a port to patch")

    # ------------------------------------------------------------ faces
    def _bake_face(self, kind):
        title, ins, outs, _p = KINDS[kind]
        h = node_h(kind)
        img = surfer.image_new(NODE_W, h)
        img.fill(C_BODY)
        img.fill(C_TITLE[kind], 0, 0, NODE_W, TITLE_H)
        t = surfer.text_image(title, C_INK, ui.FONT_SMALL)
        img.blit(t, 8, (TITLE_H - t.h) // 2)
        t.destroy()
        for i, name in enumerate(ins):
            x, y = port_pos(kind, False, i)
            img.circle(x, y, PORT_R, C_PORT_IN)
            lab = surfer.text_image(name, C_DIM, ui.FONT_SMALL)
            img.blit(lab, x + PORT_R + 4, y - lab.h // 2)
            lab.destroy()
        for i, name in enumerate(outs):
            x, y = port_pos(kind, True, i)
            img.circle(x, y, PORT_R, C_PORT_OUT)
            lab = surfer.text_image(name, C_DIM, ui.FONT_SMALL)
            img.blit(lab, x - PORT_R - 4 - lab.w, y - lab.h // 2)
            lab.destroy()
        return img

    # ---------------------------------------------------------- palette
    def _build_palette(self):
        self.ui.add(surfer.rect(0, 0, PAL_W, H, C_PAL))
        self.ui.add(surfer.label("generators", 10, 8, C_INK, ui.FONT_MID))
        self.pal_rows = []
        y = px(40)
        for kind in PALETTE:
            g = surfer.group(0, y)
            g.set_clip(PAL_W, ROW_H)
            bg = surfer.rect(6, 3, PAL_W - 12, ROW_H - 6, C_PAL_ROW)
            g.add(bg)
            g.add(surfer.rect(6, 3, 8, ROW_H - 6, C_TITLE[kind]))
            g.add(surfer.label(KINDS[kind][0], 22, (ROW_H - 17) // 2,
                               C_INK, ui.FONT_MID))
            g.on_touch = self._pal_touch(kind, bg)
            self.ui.add(g)
            self.pal_rows.append((kind, 0, y, PAL_W, ROW_H))
            y += ROW_H

    def _pal_touch(self, kind, bg):
        def hit(phase, x, y):
            if self.inspector or self.pinch:
                return
            if phase == surfer.TOUCH_DOWN:
                self.drag = {"what": "pal", "kind": kind, "x0": x, "y0": y,
                             "moved": False, "bg": bg}
                bg.set_color(C_PAL_HOT)
            elif phase == surfer.TOUCH_MOVE:
                d = self.drag
                if not d or d["what"] != "pal":
                    return
                if not d["moved"]:
                    if abs(x - d["x0"]) < TAP_SLOP and abs(y - d["y0"]) < TAP_SLOP:
                        return
                    d["moved"] = True
                    # the ghost: the kind's own face, at the canvas' zoom,
                    # on ROOT so it rides over the palette and the canvas
                    gh = surfer.sprite(self.faces[kind], 0, 0)
                    gh.scale = self.zoom
                    self.ui.add(gh)
                    self.pal_ghost = gh
                if self.pal_ghost:
                    self.pal_ghost.x_pos = int(x - NODE_W * self.zoom / 2)
                    self.pal_ghost.y_pos = int(y - TITLE_H * self.zoom / 2)
            else:
                d = self.drag
                self.drag = None
                bg.set_color(C_PAL_ROW)
                if not d or d["what"] != "pal":
                    return
                if d["moved"]:
                    if x >= CANVAS_X:
                        wx, wy = self.to_world(x - NODE_W * self.zoom / 2,
                                               y - TITLE_H * self.zoom / 2)
                        self.todo.append(("add", kind, wx, wy))
                    self.todo.append(("unghost",))
                else:
                    # a tap: put it in the middle, stepped so two taps do
                    # not stack one exactly over the other
                    cx, cy = self.to_world(CANVAS_X + CW // 2, CH // 2)
                    k = self.placed % 8
                    self.placed += 1
                    self.todo.append(("add", kind, cx - NODE_W // 2 + k * 16,
                                      cy - 40 + k * 16))
        return hit

    # -------------------------------------------------- world <-> screen
    def to_screen(self, wx, wy):
        return (CANVAS_X + self.ox + wx * self.zoom,
                self.oy + wy * self.zoom)

    def to_world(self, sx, sy):
        return ((sx - CANVAS_X - self.ox) / self.zoom,
                (sy - self.oy) / self.zoom)

    def port_screen(self, n, out, i):
        x, y = port_pos(n.kind, out, i)
        return self.to_screen(n.x + x, n.y + y)

    def _place(self, n):
        """Put a node's group where its world position says, at zoom."""
        sx, sy = self.to_screen(n.x, n.y)
        n.group.x_pos = int(sx) - CANVAS_X
        n.group.y_pos = int(sy)
        n.group.set_clip(max(1, int(NODE_W * self.zoom)),
                         max(1, int(n.h * self.zoom)))
        n.sprite.scale = self.zoom

    def _relayout(self):
        for n in self.nodes:
            self._place(n)
        self.paper_dirty = True

    def _zoom_at(self, z, sx, sy):
        z = min(ZOOM_MAX, max(ZOOM_MIN, z))
        if z == self.zoom:
            return
        wx, wy = self.to_world(sx, sy)
        self.zoom = z
        # keep the world point under the finger where it was
        self.ox = int(sx - CANVAS_X - wx * z)
        self.oy = int(sy - wy * z)
        self._relayout()

    def _zoom_by(self, f):
        self._zoom_at(self.zoom * f, CANVAS_X + CW // 2, CH // 2)

    # ------------------------------------------------------------ nodes
    def add_node(self, kind, wx, wy, params=None, nid=None):
        if nid is None:
            nid = self.next_id
        self.next_id = max(self.next_id, nid + 1)
        n = Node(nid, kind, int(wx), int(wy), params)
        n.group = surfer.group(0, 0)
        n.sprite = surfer.sprite(self.faces[kind], 0, 0)
        n.group.add(n.sprite)
        n.group.on_touch = self._node_touch(n)
        self.canvas.add(n.group)
        self.nodes.append(n)
        if kind == "osc":
            n.oscs = snd.Oscs(1)
        elif kind == "audioin":
            n.oscs = snd.Oscs(2)
        self._place(n)
        self.paper_dirty = True
        self.audio_dirty = True
        return n

    def remove_node(self, n):
        """From frame() only: destroys the node's group."""
        self.cords = [c for c in self.cords if c[0] is not n and c[2] is not n]
        if n in self.nodes:
            self.nodes.remove(n)
        if n.oscs:
            n.oscs.release()
            n.oscs = None
        n.group.destroy()
        n.group = n.sprite = None
        self.paper_dirty = True
        self.audio_dirty = True

    def _raise(self, n):
        """To the top of the draw order. Detach + re-add drops surfer's
        capture on the node, so this is only ever done from frame()."""
        if n.group is None or self.nodes[-1] is n:
            return
        self.nodes.remove(n)
        self.nodes.append(n)
        n.group.detach()
        self.canvas.add(n.group)

    def node_at(self, wx, wy):
        for n in reversed(self.nodes):
            if n.x <= wx < n.x + NODE_W and n.y <= wy < n.y + n.h:
                return n
        return None

    def port_at(self, sx, sy, want_out):
        """The (node, index) of the nearest port of that direction within
        a fingertip of the screen point, or (None, -1)."""
        best, bi, bd = None, -1, px(18) ** 2
        for n in self.nodes:
            names = n.outs if want_out else n.ins
            for i in range(len(names)):
                x, y = self.port_screen(n, want_out, i)
                d = (x - sx) ** 2 + (y - sy) ** 2
                if d < bd:
                    best, bi, bd = n, i, d
        return best, bi

    def cord_into(self, n, i):
        for c in self.cords:
            if c[2] is n and c[3] == i:
                return c
        return None

    def connect(self, src, oi, dst, ii):
        if src is dst:
            return False
        old = self.cord_into(dst, ii)
        if old:
            self.cords.remove(old)
        self.cords.append((src, oi, dst, ii))
        self.paper_dirty = True
        self.audio_dirty = True
        return True

    # ------------------------------------------------------------ touch
    def _node_touch(self, n):
        def hit(phase, x, y):
            if self.inspector or self.pinch:
                return
            if phase == surfer.TOUCH_DOWN:
                d = {"what": "node", "node": n, "x0": x, "y0": y,
                     "moved": False}
                # a port under the finger starts a cord instead of a move
                pn, pi = self.port_at(x, y, True)
                if pn is n:
                    d["what"] = "cord"
                    d["src"], d["oi"] = n, pi
                else:
                    pn, pi = self.port_at(x, y, False)
                    if pn is n:
                        old = self.cord_into(n, pi)
                        if old:
                            # pick the cord up: it comes off this input
                            # and dangles from its source until dropped
                            self.cords.remove(old)
                            d["what"] = "cord"
                            d["src"], d["oi"] = old[0], old[1]
                            self.paper_dirty = True
                            self.audio_dirty = True
                        else:
                            d["what"] = "none"    # an empty input: nothing
                if d["what"] == "node":
                    sx, sy = self.to_screen(n.x, n.y)
                    d["dx"], d["dy"] = x - sx, y - sy
                self.drag = d
            elif phase == surfer.TOUCH_MOVE:
                d = self.drag
                if not d or d.get("node") is not n:
                    return
                if not d["moved"]:
                    if abs(x - d["x0"]) < TAP_SLOP and abs(y - d["y0"]) < TAP_SLOP:
                        return
                    d["moved"] = True
                if d["what"] == "node":
                    wx, wy = self.to_world(x - d["dx"], y - d["dy"])
                    n.x, n.y = int(wx), int(wy)
                    self._place(n)
                    self.paper_dirty = True
                elif d["what"] == "cord":
                    x0, y0 = self.port_screen(d["src"], True, d["oi"])
                    self.band = (x0, y0, x, y)
                    self.paper_dirty = True
            else:
                d = self.drag
                self.drag = None
                if not d or d.get("node") is not n:
                    return
                if d["what"] == "cord":
                    self.band = None
                    self.paper_dirty = True
                    if d["moved"]:
                        dn, di = self.port_at(x, y, False)
                        if dn is not None:
                            self.connect(d["src"], d["oi"], dn, di)
                        else:
                            self._say("dropped on nothing - cord removed")
                    else:
                        self.todo.append(("inspect", n))
                elif d["what"] == "node":
                    self.todo.append(("raise", n))
                    if not d["moved"]:
                        self.todo.append(("inspect", n))
                    else:
                        self.audio_dirty = False   # a move changes no sound
        return hit

    def _paper_touch(self, phase, x, y):
        if self.inspector or self.pinch:
            return
        if phase == surfer.TOUCH_DOWN:
            self.drag = {"what": "pan", "x0": x, "y0": y,
                         "ox": self.ox, "oy": self.oy}
        elif phase == surfer.TOUCH_MOVE:
            d = self.drag
            if not d or d["what"] != "pan":
                return
            self.ox = d["ox"] + (x - d["x0"])
            self.oy = d["oy"] + (y - d["y0"])
            self._relayout()
        else:
            self.drag = None

    def _poll_pinch(self):
        """Two fingers on the canvas zoom about their midpoint. Polled,
        pixie's rule: the on_touch dispatch only ever sees contact 0."""
        pts = surfer.touches()
        if len(pts) >= 2:
            (_a, x0, y0), (_b, x1, y1) = pts[0], pts[1]
            dist = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2) or 1.0
            mx, my = (x0 + x1) // 2, (y0 + y1) // 2
            if self.pinch is None:
                self.drag = None
                self.band = None
                self.pinch = (dist, self.zoom)
            else:
                d0, z0 = self.pinch
                self._zoom_at(z0 * dist / d0, mx, my)
        elif self.pinch is not None:
            self.pinch = None

    def _poll_wheel(self):
        for x, y, _dx, dy in surfer.wheel():
            if x < CANVAS_X or self.inspector:
                continue
            self._zoom_at(self.zoom * (1.1 if dy > 0 else 0.9), x, y)

    # ------------------------------------------------------------ paper
    def _redraw_paper(self):
        img = self.paper_img
        img.fill(C_PAPER)
        step = GRID * self.zoom
        if step >= 12:
            x = (self.ox % step)
            while x < CW:
                img.fill(C_GRIDL, int(x), 0, 1, CH)
                x += step
            y = (self.oy % step)
            while y < CH:
                img.fill(C_GRIDL, 0, int(y), CW, 1)
                y += step
        w = max(2.0, 3.0 * self.zoom)
        for src, oi, dst, ii in self.cords:
            x0, y0 = self.port_screen(src, True, oi)
            x1, y1 = self.port_screen(dst, False, ii)
            self._cord(img, x0, y0, x1, y1, C_CORD, w)
        if self.band:
            x0, y0, x1, y1 = self.band
            self._cord(img, x0, y0, x1, y1, C_CORD_LIVE, w)
        img.flush()
        self.paper.damage()

    def _cord(self, img, x0, y0, x1, y1, color, w):
        # paper coordinates are screen coordinates less the canvas' x
        x0 -= CANVAS_X
        x1 -= CANVAS_X
        # a cord leaves an output to the RIGHT and enters an input from
        # the LEFT, however the two nodes are placed
        dx = max(40.0, abs(x1 - x0) * 0.5)
        img.bezier([(x0, y0), (x0 + dx, y0), (x1 - dx, y1), (x1, y1)],
                   color, w)

    # ------------------------------------------------------------ audio
    def _reach(self, n, gain=1.0, pan=0.5, seen=None):
        """Does this node's output reach `audio out`? Follows the cords
        through mixers, taking the channel's volume and pan on the way.
        First path found wins."""
        seen = seen or set()
        if n.id in seen:
            return None
        seen.add(n.id)
        for src, _oi, dst, ii in self.cords:
            if src is not n:
                continue
            if dst.kind == "audioout":
                return gain, pan
            if dst.kind == "mixer4":
                ch = ii // 2 + 1
                r = self._reach(dst, gain * dst.params["vol%d" % ch],
                                dst.params["pan%d" % ch], seen)
                if r:
                    return r
        return None

    def _apply_audio(self):
        for n in self.nodes:
            if not n.oscs:
                continue
            r = self._reach(n)
            if r is None:
                if n.sounding:
                    n.oscs.all_off()
                    n.sounding = False
                continue
            gain, pan = r
            if n.kind == "osc":
                p = n.params
                n.oscs.send(0, wave=WAVES[p["wave"]][1], freq=p["freq"],
                            vel=p["amp"] * gain, pan=pan)
            else:
                n.oscs.send(0, wave=amy.AUDIO_IN0, vel=gain, pan=pan)
                n.oscs.send(1, wave=amy.AUDIO_IN1, vel=gain, pan=pan)
            n.sounding = True

    # -------------------------------------------------------- inspector
    def _open_inspector(self, n):
        """From frame(). A scrim that closes on a tap, and a panel beside
        it (a SIBLING, so a tap on the panel that misses a button dies
        there instead of closing it)."""
        self._close_inspector()
        self.insp_node = n
        scrim = surfer.group(0, 0)
        scrim.set_clip(W, H)
        scrim.on_touch = lambda ph, _x, _y: (
            ph == surfer.TOUCH_UP and self.todo.append(("close",)))
        self.ui.add(scrim)

        pw = min(CW - 20, px(520))
        ph_ = px(250)
        if n.kind == "mixer4":
            pw = min(W - 20, px(560))
            ph_ = px(300)
        x0 = CANVAS_X + (CW - pw) // 2
        if x0 + pw > W - 10:
            x0 = max(10, W - 10 - pw)
        y0 = (H - ph_) // 2
        panel = surfer.group(x0, y0)
        panel.set_clip(pw, ph_)
        panel.on_touch = lambda _p, _x, _y: None      # swallow
        panel.add(surfer.rect(0, 0, pw, ph_, C_PANEL_EDGE))
        panel.add(surfer.rect(2, 2, pw - 4, ph_ - 4, C_PANEL))
        panel.add(surfer.rect(2, 2, pw - 4, px(30), C_TITLE[n.kind]))
        panel.add(surfer.label("%s  #%d" % (n.title, n.id), 12, 8, C_INK,
                               ui.FONT_MID))
        self.insp_widgets = {}
        self.insp_labels = {}
        self.focused = None
        self._fill_inspector(panel, n, pw, ph_)

        # delete (a DRAWN button: surfer's has no red), then close
        bw, bh = px(90), px(36)
        dg = surfer.group(pw - 2 * bw - 24, ph_ - bh - 10)
        dg.set_clip(bw, bh)
        dg.add(surfer.rect(0, 0, bw, bh, C_RED))
        dl = surfer.label("delete", 0, 0, C_INK, ui.FONT_MID)
        dl.x_pos = (bw - dl.w) // 2
        dl.y_pos = (bh - dl.h) // 2
        dg.add(dl)
        dg.on_touch = lambda p, _x, _y: (
            p == surfer.TOUCH_UP and self.todo.append(("delete", n)))
        panel.add(dg)
        cb = surfer.button(pw - bw - 12, ph_ - bh - 10, bw, bh, "close")
        cb.callback = lambda _v: self.todo.append(("close",))
        panel.add(cb)
        self.ui.add(panel)
        self.inspector = (scrim, panel)

    def _fill_inspector(self, panel, n, pw, ph_):
        p = n.params
        y = px(44)
        if n.kind == "osc":
            # freq: a knob AND a field, because a knob cannot say 440.00
            kf = surfer.knob(20, y + 4, 64)
            kf.value = knob_of_freq(p["freq"])
            kf.color = C_KNOB
            panel.add(kf)
            panel.add(surfer.label("freq", 30, y + 74, C_DIM, ui.FONT_SMALL))
            fbox = surfer.rect(100, y + 20, px(110), px(30), C_PAPER)
            panel.add(fbox)
            ti = surfer.textinput(106, y + 26, px(98), C_INK, ui.FONT_SMALL)
            ti.text = "%.1f" % p["freq"]
            panel.add(ti)
            panel.add(surfer.label("Hz  (type, Enter)", 100, y + 54, C_DIM,
                                   ui.FONT_SMALL))
            self.insp_widgets["freq"] = kf
            self.insp_widgets["freq_ti"] = ti
            self.focused = ti
            ti.focus(True)

            def freq_moved(v):
                p["freq"] = round(freq_of(v), 1)
                ti.text = "%.1f" % p["freq"]
                self.audio_dirty = True
            kf.callback = freq_moved

            # wave: a selector, with a readout naming the position
            sx = 250
            sel = surfer.selector(sx, y + 4, len(WAVES))
            sel.value = p["wave"]
            panel.add(sel)
            wl = surfer.label(WAVES[p["wave"]][0], sx, y + 74, C_INK,
                              ui.FONT_SMALL)
            panel.add(wl)
            panel.add(surfer.label("wave", sx, y + 92, C_DIM, ui.FONT_SMALL))
            self.insp_widgets["wave"] = sel
            self.insp_labels["wave"] = wl

            def wave_moved(v):
                p["wave"] = int(v) % len(WAVES)
                wl.set_text(WAVES[p["wave"]][0])
                self.audio_dirty = True
            sel.callback = wave_moved

            ka = surfer.knob(sx + 110, y + 4, 64)
            ka.value = p["amp"]
            ka.color = C_KNOB
            panel.add(ka)
            al = surfer.label("amp %.2f" % p["amp"], sx + 108, y + 74, C_DIM,
                              ui.FONT_SMALL)
            panel.add(al)
            self.insp_widgets["amp"] = ka
            self.insp_labels["amp"] = al

            def amp_moved(v):
                p["amp"] = round(v, 3)
                al.set_text("amp %.2f" % p["amp"])
                self.audio_dirty = True
            ka.callback = amp_moved
        elif n.kind == "mixer4":
            colw = (pw - 24) // 4
            for ch in range(1, 5):
                cx = 12 + (ch - 1) * colw
                panel.add(surfer.label("ch %d" % ch, cx + 8, y, C_INK,
                                       ui.FONT_SMALL))
                kv = surfer.knob(cx + 8, y + 22, 64)
                kv.value = p["vol%d" % ch]
                kv.color = C_KNOB
                panel.add(kv)
                vl = surfer.label("vol %.2f" % p["vol%d" % ch], cx + 8,
                                  y + 92, C_DIM, ui.FONT_SMALL)
                panel.add(vl)
                kp = surfer.knob(cx + 8, y + 116, 64)
                kp.value = p["pan%d" % ch]
                kp.color = C_KNOB
                panel.add(kp)
                pl = surfer.label(self._pan_text(p["pan%d" % ch]), cx + 8,
                                  y + 186, C_DIM, ui.FONT_SMALL)
                panel.add(pl)
                self.insp_widgets["vol%d" % ch] = kv
                self.insp_widgets["pan%d" % ch] = kp
                self.insp_labels["vol%d" % ch] = vl
                self.insp_labels["pan%d" % ch] = pl
                kv.callback = self._mix_cb(p, "vol%d" % ch, vl, "vol %.2f")
                kp.callback = self._mix_cb(p, "pan%d" % ch, pl, None)
        elif n.kind == "audioin":
            panel.add(surfer.label("the machine's audio input, L and R.",
                                   14, y, C_INK, ui.FONT_SMALL))
            panel.add(surfer.label("desktop: Devices > Audio Input.  web: "
                                   "the audio input? box under the canvas.",
                                   14, y + 22, C_DIM, ui.FONT_SMALL))
        else:
            panel.add(surfer.label("the machine's speakers. anything "
                                   "patched here sounds.", 14, y, C_INK,
                                   ui.FONT_SMALL))

    def _pan_text(self, v):
        if abs(v - 0.5) < 0.02:
            return "pan C"
        return "pan %s%d" % ("R" if v > 0.5 else "L", int(abs(v - 0.5) * 200))

    def _mix_cb(self, p, key, lab, fmt):
        def cb(v):
            p[key] = round(v, 3)
            lab.set_text(fmt % v if fmt else self._pan_text(v))
            self.audio_dirty = True
        return cb

    def _close_inspector(self):
        if not self.inspector:
            return
        scrim, panel = self.inspector
        self.inspector = None
        self.insp_node = None
        self.focused = None
        self.insp_widgets = {}
        self.insp_labels = {}
        panel.destroy()
        scrim.destroy()
        self._save()

    def _commit_freq(self):
        ti = self.insp_widgets.get("freq_ti")
        n = self.insp_node
        if not ti or not n:
            return
        try:
            f = float(ti.text)
        except ValueError:
            self._say("not a number: %r" % ti.text)
            return
        f = min(5000.0, max(20.0, f))
        n.params["freq"] = round(f, 1)
        self.insp_widgets["freq"].value = knob_of_freq(f)
        ti.text = "%.1f" % f
        self.audio_dirty = True

    # ------------------------------------------------------------- keys
    def _keys(self):
        for k in surfer.keys():
            kind = k[0]
            if self.inspector:
                if kind == surfer.KEY_ESC:
                    self.todo.append(("close",))
                elif kind == surfer.KEY_ENTER:
                    self._commit_freq()
                elif self.focused:
                    self.focused.key(k)
                continue
            if kind == surfer.KEY_TEXT:
                ch = k[1]
                if ch in "+=":
                    self._zoom_by(1.25)
                elif ch == "-":
                    self._zoom_by(0.8)
                elif ch == "0":
                    self.zoom = 1.0
                    self.ox = self.oy = 0
                    self._relayout()

    # ------------------------------------------------------------ frame
    def frame(self):
        self._poll_pinch()
        self._poll_wheel()
        self._keys()
        todo, self.todo = self.todo, []
        for act in todo:
            what = act[0]
            if what == "add":
                n = self.add_node(act[1], act[2], act[3])
                self._say("added %s #%d" % (n.title, n.id))
                self._save()
            elif what == "unghost":
                if self.pal_ghost:
                    self.pal_ghost.destroy()
                    self.pal_ghost = None
            elif what == "inspect":
                self._open_inspector(act[1])
            elif what == "close":
                self._close_inspector()
            elif what == "delete":
                self._close_inspector()
                self.remove_node(act[1])
                self._say("removed %s #%d" % (act[1].title, act[1].id))
                self._save()
            elif what == "raise":
                self._raise(act[1])
        if self.paper_dirty:
            self.paper_dirty = False
            self._redraw_paper()
        if self.audio_dirty:
            self.audio_dirty = False
            self._apply_audio()
        return True

    def activate(self):
        snd.unmute()

    def deactivate(self):
        snd.mute()

    def closing(self):
        self._save()
        snd.release()

    def _say(self, s):
        self.hint.set_text(s)
        self.hint_text = s

    # -------------------------------------------------------- the patch
    def _starter(self):
        """An osc into a mixer into the speakers, so the first thing on
        screen is a patch and not a blank page."""
        o = self.add_node("osc", 40, 60)
        m = self.add_node("mixer4", 260, 40)
        a = self.add_node("audioout", 480, 80)
        self.connect(o, 0, m, 0)
        self.connect(o, 1, m, 1)
        self.connect(m, 0, a, 0)
        self.connect(m, 1, a, 1)

    def to_dict(self):
        return {
            "nodes": [(n.id, n.kind, n.x, n.y, n.params) for n in self.nodes],
            "cords": [(s.id, oi, d.id, ii) for s, oi, d, ii in self.cords],
            "view": (self.ox, self.oy, self.zoom),
        }

    def _save(self):
        self.ui.save_data(self.to_dict())

    def _load(self):
        d = self.ui.load_data(None)
        if not d:
            return
        try:
            self.ox, self.oy, self.zoom = d.get("view", (0, 0, 1.0))
            self.zoom = min(ZOOM_MAX, max(ZOOM_MIN, float(self.zoom)))
            byid = {}
            for nid, kind, x, y, params in d.get("nodes", ()):
                if kind in KINDS:
                    byid[nid] = self.add_node(kind, x, y, params, nid)
            for s, oi, t, ii in d.get("cords", ()):
                if s in byid and t in byid:
                    self.connect(byid[s], oi, byid[t], ii)
        except Exception as e:      # a bad file is a fresh page, not a crash
            print("nodes: saved patch ignored:", e)
            for n in list(self.nodes):
                self.remove_node(n)
            self.ox = self.oy = 0
            self.zoom = 1.0


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)

Nodes().present()

if __name__ == "__main__":
    ui.run_standalone()
