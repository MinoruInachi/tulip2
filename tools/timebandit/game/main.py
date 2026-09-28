"""Time Bandit (Atari ST, 1985) -- one player: the Timegates and the
lands ported so far, in all sixteen variants each.

A port, not an emulation: the art and every level's data come out of the
original disk through tools/timebandit/export.py, and the rules below are
read out of the 68000 code (tools/timebandit/NOTES.md says where).

Arrows / d-pad walk; A (space or Z) fires, and a direction pressed with
fire held turns without walking. On a text screen, type and press
Return; Esc leaves it.
"""
import sys
import surfer
import ui
import art
import tbdata as T

S = 3                    # the exported art is pre-scaled this much
CELL = 16 * S            # a cell on screen
UNIT = 4 * S             # the game moves in quarter cells
CYCLE_MASKS = 6          # cycling palette entries a map can show at once
VIEW = 44                # the one-player view is 44 units (176 px) square
VIEW_PX = VIEW * UNIT
MARGIN = 12              # units kept between the bandit and the view edge
TICK = 0.050             # 3 VBLs at 60 Hz ($28820 x3 per main loop): a US
                         # ST, and Hatari as it runs here. 0.060 is PAL
SOLID_BELOW = 146        # tiles under $92 are walls ($26c74)
BREAKABLE = 142          # a shot turns it into RUBBLE_FLOOR ($29f00)
RUBBLE_FLOOR = 147
RUBBLE = 235             # $eb: blocks
ARROWS = 236             # 236..239: one-way, blocks the dir it points from
TREASURE, LOCK, KEY = 240, 244, 245
DX = (0, 1, 0, -1)       # dir 0 up, 1 right, 2 down, 3 left -- the game's
DY = (-1, 0, 1, 0)
# the bandit's 18 frames, by the dir he walks: 0-2 his back, 3-5 his
# front, 6-11 facing right, 12-17 facing left
WALK = ((0, 1, 2, 1), (6, 7, 8, 9, 10, 11), (3, 4, 5, 4),
        (12, 13, 14, 15, 16, 17))

# shots ($26940 cooldown, $29fe0 spawn, measured in Hatari): a shot every
# 4 ticks while fire is held, two in flight, 2 units a tick, 12 ticks of
# life, stopped dead by a wall. Frames 50 + dir*2 + (0|1).
RELOAD = 3
SHOTS = 2
SHOT_SPEED = 2
SHOT_LIFE = 12
SHOT_FRAME = 50

DOT, PILL = 233, 234     # SHADOWLAND's maze: eaten on arrival ($27ab2)
TRAPS = (231, 232)       # WELKIN ISLAND: spring once, cost a life ($27b26)
SPRUNG = 157             # ...and are plain ground after
ALL_DOTS = 181           # dots + pellets eaten runs script 0 ($27ac8)
FLOOR = 146
PATCH_POOL = 144         # changed cells drawn at once: the view's 12x12
GATE_KIND = 24           # still pictures (the hub's gates) from here
MONSTER_KIND = 42        # actor kinds from here on are monsters
LIVES = 14               # the row of little men
EXPLODE = 10             # kinds 10/11 alternate ($2a16e), 8 ticks
BURST = 12               # a monster touching the player, 6 ticks
# actor type flags (word 4 of $31588; the game tests the two bytes apart)
F_HP = 0x100             # has hit points: type word 7 ($29ab0)
F_BOUNCE = 0x40          # turns straight back at a wall ($29f18)
F_PUSH = 0x10            # a shot turns it to roll the shot's way ($2a0b6)
F_REFLECT = 0x04         # a shot that hits it comes back ($2a1fe)
F_HUNT = 0x01            # follows the bandit's trail ($29d86)
F_STRAIGHT = 0x400       # never chooses; turns only at walls ($29f36)
F_FOLLOW = 0x800         # takes the dir of the actor ahead ($29bbc)
F_SHOOTS = 0x08          # fires a missile when it chases, on screen ($29e1a)
F_SPLITS = 0x80          # shot, it bursts into word-7 children ($2a22a)
F_SHRAPNEL = 0x02        # dying, it throws three short missiles ($2a2a4)
F_TOKEN = 0x200          # touching it sets var 8, harmlessly ($2a46a)
F_STAYS = 0x20           # never despawned off screen ($29b18)
UNSEEN_LIMIT = 225       # ticks off screen before an actor is dropped
TRAIL = 32               # cells of trail the bandit leaves ($27d28)
TRIGGER_WAIT = 45        # ticks before a script cell runs again ($27910)
# a script's spawn direction under each variant's flips ($26f7c)
DIR_REMAP = (0, 1, 2, 3, 2, 1, 0, 3, 0, 3, 2, 1, 2, 3, 0, 1)
# what opcodes 0 and 1 print, for a player on the keyboard ($24c0b)
PRESS_ESC = b"\x03\x11\xbc\x02\x11PRESS ESCAPE TO EXIT..."

# the levels this port has, for the selector: (name, level, variants)
PORTED = (("THE TIMEGATES", 0, 1), ("THE SENTINEL", 13, 16),
          ("CHEOPS' CURSE", 10, 16), ("THE GUARDIAN", 12, 16),
          ("THE EXCALIBUR", 7, 16), ("CASTLE GREYMOON", 1, 16),
          ("OLD BOMB FACTORY", 2, 16),
          ("KING'S CROWN", 3, 16),
          ("MAJOR HAZARD", 4, 16),
          ("SHADOWLAND", 5, 16),
          ("OMEGA COMPLEX", 6, 16),
          ("HOTEL CALIFORNIA", 8, 16),
          ("DARKSIDE DARE", 9, 16),
          ("GRIDVILLE", 11, 16),
          ("WELKIN ISLAND", 14, 16),
          ("UNDERWORLD ARENA", 15, 16),
          ("GHOST TOWN", 16, 16))
# THE FACTORY (factory.py): a gate the port adds to the Timegates, on a
# floor cell of the upper field two steps from the start. Walking onto it
# opens the editor; leaving it puts him on the cell below, facing down
FACTORY_CELL = (4, 3)
FACTORY_LEVEL = 99       # the level number a factory map plays as
# THE END (level 17, after the journal's letter): a sunset over the
# bandit, played by the level's tick script, then a new game. The ST
# shows it full screen, 20x12 cells from unit (0, 8) with no panel
# ($29858, $28ee6, $2a896); at the port's 3x that is 576 rows, so the
# foot of the grass is cut to fit: 80 x 45 units
END_LEVEL = 17
END_VIEW = (80, 45)
END_CAM = (0, 8)
END_FROZEN = 20000       # $4a: he watches, and does not walk
GAME_OVER_WAIT = 20      # ticks from op $2B to the game's end ($27e3c)
# its picture, the port's own: a saw-tooth roof, a smoking chimney, lit
# windows -- one character a pixel
FACTORY_ICON = (
    "...........ss...",
    "..........sSSs..",
    "...........ss...",
    "...........CC...",
    "...R...R...CC...",
    "..RR..RR..RCC...",
    ".RRR.RRR.RRCC...",
    ".RRRRRRRRRRRRRR.",
    ".BBBBBBBBBBBBBB.",
    ".BwwBwwBwwBwwBB.",
    ".BwwBwwBwwBwwBB.",
    ".BBBBBBBBBBBBBB.",
    ".BwwBBBddBBBwwB.",
    ".BwwBBBddBBBwwB.",
    ".BBBBBBddBBBBBB.",
    "kkkkkkkkkkkkkkkk")
FACTORY_INK = {"s": (182, 182, 182), "S": (255, 255, 255),
               "C": (109, 109, 146), "R": (73, 73, 109),
               "B": (182, 36, 36), "w": (255, 219, 0),
               "d": (36, 36, 36), "k": (0, 0, 0)}
_FACTORY_IMG = []


def factory_icon():
    """The gate's picture at the art's scale, ARGB, made once and kept
    (the atlases' rule: nothing is drawing it by the time it could go)."""
    if not _FACTORY_IMG:
        img = surfer.image_new(16 * S, 16 * S, True)
        for y, row in enumerate(FACTORY_ICON):
            for x, ch in enumerate(row):
                if ch != ".":
                    img.fill(surfer.rgb(*FACTORY_INK[ch]), x * S, y * S, S, S)
        img.flush()
        _FACTORY_IMG.append(img)
    return _FACTORY_IMG[0]


LABELS = ["%d%s" % (v // 4 + 1, "ABCD"[v % 4]) for v in range(16)]

TS = 2                   # text screens: the ST's 320x200 at 2x
TEXT_W, TEXT_H = 320 * TS, 200 * TS

W, H = ui.W, ui.APP_H
BG = surfer.rgb(0, 0, 0)
RED = surfer.rgb(255, 36, 36)
YELLOW = surfer.rgb(255, 219, 0)
CYAN = surfer.rgb(73, 219, 219)
WHITE = surfer.rgb(219, 219, 219)


def src(n):
    return ((n % 20) * CELL, (n // 20) * CELL, CELL, CELL)


class Rng:
    """The game's generator ($2921c): x = x*125, answer x>>3."""

    def __init__(self, seed=0x12B9B09F):
        self.x = seed

    def __call__(self):
        self.x = (self.x * 125) & 0xFFFFFFFF
        if not self.x:
            self.x = 0x12B9B09F
        return self.x >> 3


def rol32(v, n):
    n &= 31
    return ((v << n) | (v >> (32 - n))) & 0xFFFFFFFF


def signed(b):
    return b - 256 if b > 127 else b


def wrap(text, width=38):
    out = []
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            if line and len(line) + 1 + len(word) > width:
                out.append(line)
                line = word
            else:
                line = (line + " " + word) if line else word
        out.append(line)
    return "\n".join(out)


class Actor:
    def __init__(self, kind, ux, uy, sprite):
        self.kind, self.ux, self.uy, self.sprite = kind, ux, uy, sprite
        self.dir = self.e = self.wait = self.mask = 0
        self.step = 0
        self.life = -1
        self.hp = 0
        self.cool = 0            # $40: ticks before it can hurt again
        self.flags = 0
        self.last = 0            # $44: the dir it arrived at this cell by
        self.ttl = 0             # $20: ticks to live, 0 for ever
        self.unseen = 0          # $32: ticks since it was on screen
        self.leader = None       # the actor in the slot before, for F_FOLLOW


class Restart(Exception):
    """A journal load: the saved game replaces this one and play starts
    over from it ($270be jumps to $25434), abandoning the script."""


class TextScreen:
    """The game's text screens ($2b312): a 40-column ST screen in its own
    fonts, drawn into one image. A glyph is 8x10, two layers; the colour
    byte's high nibble is the first layer's pen, the low nibble the
    second's, ORed into an index of the text palette ($30df2)."""

    def __init__(self, parent):
        self.group = surfer.group(0, 0)
        self.group.add(surfer.rect(0, 0, W, H, BG))
        self.canvas = surfer.image_new(TEXT_W, TEXT_H)
        self.sprite = surfer.sprite(self.canvas, (W - TEXT_W) // 2,
                                    max(0, (H - TEXT_H) // 2))
        self.group.add(self.sprite)
        self.group.hidden = True
        parent.add(self.group)
        self.glyphs = {}
        self.pal = [surfer.rgb(*c) for c in T.TEXT_PALETTE]
        self.shown = False
        self.font = 6            # set per land by load_level; a script's
        self.reset()             # own font code then stays in force

    def reset(self):
        self.x = self.y = self.margin = 0
        self.color = 0x2B
        self.line = 12

    def show(self, on):
        self.shown = on
        self.group.hidden = not on

    def clear(self):
        self.canvas.fill(BG, 0, 0, TEXT_W, TEXT_H)
        self.x = self.y = self.margin = 0
        self.sprite.damage()

    def glyph(self, ch):
        key = (self.font, self.color, ch)
        g = self.glyphs.get(key)
        if g is None:
            data = T.FONTS[self.font]
            i = (ch - 0x20) * 20
            img = surfer.image_new(8 * TS, 10 * TS)
            hi, lo = self.color >> 4, self.color & 15
            for row in range(10):
                a = data[i + 2 * row] if i + 2 * row < len(data) else 0
                b = data[i + 2 * row + 1] if i + 2 * row + 1 < len(data) else 0
                for col in range(8):
                    bit = 0x80 >> col
                    c = (hi if a & bit else 0) | (lo if b & bit else 0)
                    if c:
                        img.fill(self.pal[c], col * TS, row * TS, TS, TS)
            self.glyphs[key] = g = img
        return g

    def picture(self, pix, x, y):
        """A 16x16 picture of text-palette indices at ST pixel (x, y),
        opaque (the journal's gate icons and artifacts)."""
        img = self.glyphs.get(pix)
        if img is None:
            img = surfer.image_new(16 * TS, 16 * TS)
            for row in range(16):
                col = 0
                while col < 16:
                    c, run = pix[row * 16 + col], 1
                    while col + run < 16 and pix[row * 16 + col + run] == c:
                        run += 1
                    img.fill(self.pal[c], col * TS, row * TS, run * TS, TS)
                    col += run
            self.glyphs[pix] = img
        self.canvas.blit(img, x * TS, y * TS)
        self.sprite.damage()

    def at(self, col, y):
        self.x = self.margin = col
        self.y = y

    def put(self, ch):
        if 0x20 <= ch < 0x20 + len(T.FONTS[self.font]) // 20:
            if self.x < 40 and self.y < 200:
                self.canvas.blit(self.glyph(ch), self.x * 8 * TS,
                                 self.y * TS)
        self.x += 1

    def write(self, data, pc=0):
        """Draw one zero-terminated string; answers where it ended."""
        while pc < len(data):
            c = data[pc]
            pc += 1
            if c == 0:
                break
            if c == 1:
                self.x = self.margin
                self.y += self.line
            elif c == 2:
                self.color = data[pc]
                pc += 1
            elif c == 3:
                self.x = self.margin = data[pc]
                self.y = data[pc + 1]
                pc += 2
            elif c in (4, 5, 6):
                self.font = c
            elif c == 7:
                self.line = data[pc]
                pc += 1
            elif c == 8:
                x, y = self.x, self.y
                while self.x < 40:
                    self.put(0x20)
                self.x, self.y = x, y
            elif c == 9:
                self.canvas.fill(BG, 0, self.y * TS, TEXT_W,
                                 max(0, 178 - self.y) * TS)
            elif c == 10:
                self.clear()
            elif c >= 0x20:
                self.put(c)
        self.sprite.damage()
        return pc


def st_rgb(v):
    """An ST palette word as a colour; a cycling word (negative) shows
    its row's first phase."""
    if v & 0x8000:
        v = T.CYCLE[(0x10000 - v) % len(T.CYCLE)][0]
    return surfer.rgb(((v >> 8) & 7) * 255 // 7, ((v >> 4) & 7) * 255 // 7,
                      (v & 7) * 255 // 7)


_TILES = []               # tiles.bin once: 256 tiles x 256 palette indices


def tile_indices():
    if not _TILES:
        _TILES.append(art.load("tiles.bin"))
    return _TILES[0]

HS = 2                   # the panel: ST pixels at 2x, like the text screens
HUD_W, HUD_H = 176, 70   # ST pixels: one row of icons, 2 keys + 9 artifacts
# where things sit in it, in ST pixels. The ST's own rows, relative to
# its panel origin ($2023e: column 24, y 115) are CUBITS 0, the men 12,
# the rank 25 and the icons 38 ($2a896, $2a6ca, $2a7f0, $2a9fa); the
# level name, which the ST prints under the view at y 188, heads the
# panel here because the port's view runs the full height
HUD_NAME, HUD_CUBITS, HUD_MEN, HUD_RANK, HUD_ICONS = 0, 14, 26, 39, 52


class Hud:
    """The right-hand panel ($2a896): the level name and its label,
    CUBITS, a man for each life, the rank and what a kill is worth, then
    the keys and the artifacts. Drawn in the game's own font 4 through
    the LEVEL's palette -- the panel is on the game screen, so its
    colours are whatever the land's palette says, and change with it."""

    def __init__(self, parent, x, y, panel_y):
        # the logo and credits over it ($259d6), as the ST's panel has
        lw, lh = T.HUD["logo_w"], T.HUD["logo_h"]
        self.logo = surfer.image_new(lw * HS, lh * HS)
        self.logo_sprite = surfer.sprite(self.logo, x, y)
        parent.add(self.logo_sprite)
        self.canvas = surfer.image_new(HUD_W * HS, HUD_H * HS)
        self.sprite = surfer.sprite(self.canvas, x, panel_y)
        parent.add(self.sprite)
        self.cache = {}
        self.words = None
        self.shown = None

    def palette(self, words):
        words = tuple(words)
        if words != self.words:
            self.words = words
            self.pal = [st_rgb(w) for w in words]
            self.cache = {}
            self.shown = None
            self.draw_logo()

    def draw_logo(self):
        """In the level's palette, a row at a time in runs."""
        pix, w = T.HUD["logo"], T.HUD["logo_w"]
        img = self.logo
        for row in range(T.HUD["logo_h"]):
            base, col = row * w, 0
            while col < w:
                c, run = pix[base + col], 1
                while col + run < w and pix[base + col + run] == c:
                    run += 1
                img.fill(self.pal[c], col * HS, row * HS, run * HS, HS)
                col += run
        self.logo_sprite.damage()

    def glyph(self, ch, color):
        key = (ch, color)
        g = self.cache.get(key)
        if g is None:
            data = T.FONTS[T.HUD["font"]]
            i = (ch - 0x20) * 20
            g = surfer.image_new(8 * HS, 10 * HS)
            g.fill(self.pal[0], 0, 0, 8 * HS, 10 * HS)
            hi, lo = color >> 4, color & 15
            for row in range(10):
                a = data[i + 2 * row] if i + 2 * row < len(data) else 0
                b = data[i + 2 * row + 1] if i + 2 * row + 1 < len(data) else 0
                for col in range(8):
                    bit = 0x80 >> col
                    c = (hi if a & bit else 0) | (lo if b & bit else 0)
                    if c:
                        g.fill(self.pal[c], col * HS, row * HS, HS, HS)
            self.cache[key] = g
        return g

    def text(self, s, x, y, color):
        for ch in s:
            if 0x20 <= ch < 0x7F:
                self.canvas.blit(self.glyph(ch, color), x * HS, y * HS)
            x += 8
        return x

    def icon(self, pix, x, y):
        img = self.cache.get(pix)
        if img is None:
            img = surfer.image_new(16 * HS, 16 * HS)
            for row in range(16):
                col = 0
                while col < 16:
                    c, run = pix[row * 16 + col], 1
                    while col + run < 16 and pix[row * 16 + col + run] == c:
                        run += 1
                    img.fill(self.pal[c], col * HS, row * HS, run * HS, HS)
                    col += run
            self.cache[pix] = img
        self.canvas.blit(img, x * HS, y * HS)

    def draw(self, state):
        if state == self.shown:
            return
        self.shown = state
        name, label, cubits, lives, rank, keys, arts = state
        H = T.HUD
        self.canvas.fill(self.pal[0], 0, 0, HUD_W * HS, HUD_H * HS)
        x = self.text(name, 0, HUD_NAME, H["name"])
        if label:
            self.text(b" (" + label + b")", x, HUD_NAME, H["label"])
        x = self.text(b"CUBITS:", 0, HUD_CUBITS, H["text"])
        self.text(b"%d" % cubits, x + 8, HUD_CUBITS, H["text"])
        self.text(b"*" * max(0, min(lives, 15)), 0, HUD_MEN, H["text"])
        name, _, mult, _ = H["ranks"][rank]
        x = self.text(name, 0, HUD_RANK, H["text"])
        self.text(H["points"][mult], x, HUD_RANK, H["text"])
        # two key slots, then an artifact a slot for each bit of var 6
        # ($26792), from $5d0be + bit*128; wrapped at the panel's edge
        # where the ST would run on past its own
        slots = [H["key"]] * min(keys, 2) + [None] * (2 - min(keys, 2))
        slots += [T.JOURNAL["artifacts"][b] for b in range(16)
                  if arts & (1 << b)]
        per = HUD_W // 16
        for i, pix in enumerate(slots[:per]):
            if pix:
                self.icon(pix, i * 16, HUD_ICONS)
        self.sprite.damage()


class Timebandit(ui.App):
    last = None             # the running game, for poking at from the prompt

    def build(self):
        Timebandit.last = self
        self.vx = 40
        self.vy = max(0, (H - VIEW_PX) // 2)
        self.ui.add(surfer.rect(0, 0, W, H, BG))

        self.map = surfer.sprite(surfer.image_new(1, 1), self.vx, self.vy)
        self.map.scale = S
        self.ui.add(self.map)
        # the colour cycle ($2855a): one A8 mask of the map per cycling
        # palette entry, stacked right over it and retinted every tick --
        # a negative palette word -n shows T.CYCLE[n][phase]. Built here
        # so they sit above the map and under everything else
        self.blank_a8 = surfer.image_new(1, 1, surfer.A8)
        self.cyc_pool = []
        for _ in range(CYCLE_MASKS):
            m = surfer.sprite(self.blank_a8, self.vx, self.vy)
            m.scale = S
            m.hidden = True
            self.ui.add(m)
            self.cyc_pool.append(m)
        self.cyc = []            # (sprite, mask image, cycle row)
        self.cyc_phase = 0

        self.stage = surfer.group(self.vx, self.vy)
        self.stage.set_clip(VIEW_PX, VIEW_PX)
        self.ui.add(self.stage)
        self.home = (self.vx, self.vy)
        self.vw = self.vh = VIEW     # the view, in units: THE END's is wider
        self.live = None            # THE END's own sprite atlas
        self.over_at = 0            # op $2B: the tick the game ends at

        def pool(n):
            out = []
            for _ in range(n):
                s = surfer.sprite(art.image("sprites_p4_x3.png"), 0, 0)
                s.hidden = True
                self.stage.add(s)
                out.append(s)
            return out

        # drawn in this order: changed cells, pickups, gates, monsters,
        # shots, the bandit
        self.patch_pool = pool(PATCH_POOL)
        self.item_pool = pool(32)
        self.gate_pool = pool(20)
        self.factory_gate = surfer.sprite(factory_icon(), 0, 0)
        self.factory_gate.hidden = True
        self.stage.add(self.factory_gate)
        self.factory = None         # the editor, while it is up
        self.actor_pool = pool(60)
        self.shot_pool = pool(SHOTS)
        self.bandit = pool(1)[0]
        self.bandit.hidden = False

        px = self.vx + VIEW_PX + 40
        self.px = px
        # the logo at the top, the DEBUG button level with the view's
        # foot, and the game panel just over the button's row: the room
        # left over goes between the signatures and the level name
        dbg_y = self.vy + VIEW_PX - 36
        top = dbg_y - 24
        self.panel = Hud(self.ui, px, self.vy, top - HUD_H * HS - 4)
        self.pos_label = surfer.label("", px, top, CYAN, ui.FONT_SMALL)
        self.ui.add(self.pos_label)
        self.shown_pos = None
        self.msg = surfer.label("", px + 90, top, WHITE, ui.FONT_SMALL)
        self.ui.add(self.msg)

        # the port's own tools -- level select and the cheats -- behind a
        # DEBUG button, in a modal over the game (paused while it is up)
        dbg = surfer.button(px, dbg_y, 110, 36, "DEBUG")
        dbg.callback = lambda _: self.ui.soon(lambda: self.debug(True))
        self.ui.add(dbg)
        # while a factory map is being played: back to the editor
        self.edit_btn = surfer.button(px + 124, dbg_y, 130, 36, "STUDIO")
        self.edit_btn.callback = lambda _: self.ui.soon(self.edit_factory)
        self.edit_btn.node.hidden = True
        self.ui.add(self.edit_btn)
        # what THE END hides: the ST draws no panel there ($2a896)
        self.chrome = [self.panel.logo_sprite, self.panel.sprite,
                       self.pos_label, self.msg, dbg.node]
        self.build_debug()

        self.text = TextScreen(self.ui)
        self.script = None          # a running script (a generator)
        self.waiting = None         # what it is waiting on, if anything

        self.rng = Rng()
        self.vars = [0] * 256
        self.visits = {}            # level -> variant ($20862)
        self.completed = {}         # level -> variant it was LEFT in by
                                    # its exit cell or op $1a ($20874)
        self.entry = (5, 5)         # where this level was entered ($2085a)
        self.hub_leaves = 0         # $20858: var 1 in the hub
        self.invuln = 0             # $48: script-granted safety
        self.trig_cool = 0          # $70
        self.frozen = 0             # $4a: ticks of no steering
        self.pal_mods = {}          # palette number -> words the scripts set
        self.pal_sfx = None
        self.item_strs = {}
        self.hist = [0] * 32        # player -$80: the last cells he stood in
        self.hcnt = [0] * 32        # player -$40: ticks in each
        self.hidx = 0               # player +$68
        self.rating = T.HUD["start_rating"]     # +$72, 450 at the start
        self.rank = T.HUD["start_rank"]         # +$78, AVERAGE
        self.mult = T.HUD["ranks"][self.rank][2]    # +$7a
        self.score = 0
        self.lives = LIVES
        self.keys = 0
        self.treasure_bonus = 0
        self.next_tick = 0.0
        self.load_level(0, 0, 5, 5)

    # --- the panel -------------------------------------------------------

    def build_debug(self):
        """Built once and shown: a scrim that closes it and a panel that
        swallows what misses its widgets -- siblings, so a tap on the
        panel's background never reaches the scrim."""
        dw, dh = 440, 290
        dx, dy = (W - dw) // 2, (H - dh) // 2
        self.dbg = surfer.group(0, 0)
        scrim = surfer.group(0, 0)
        scrim.set_clip(W, H)
        scrim.on_touch = lambda ph, x, y: (
            ph == surfer.TOUCH_UP and self.ui.soon(lambda: self.debug(False)))
        self.dbg.add(scrim)
        g = surfer.group(dx, dy)
        g.set_clip(dw, dh)
        g.on_touch = lambda ph, x, y: None
        g.add(surfer.rect(0, 0, dw, dh, surfer.rgb(40, 40, 56)))
        g.add(surfer.label("DEBUG", 20, 16, CYAN, ui.FONT_MID))
        g.add(surfer.label("LEVEL", 20, 56, WHITE, ui.FONT_SMALL))
        self.pick_level = surfer.dropdown(20, 76, 250, [p[0] for p in PORTED])
        g.add(self.pick_level)
        self.pick_var = surfer.dropdown(290, 76, 130, LABELS)
        g.add(self.pick_var)
        go = surfer.button(20, 126, 120, 36, "GO")
        go.callback = lambda _: self.ui.soon(self.go_close)
        g.add(go)
        self.invincible = False
        inv = surfer.checkbox(20, 186)
        inv.callback = self.set_invincible
        g.add(inv)
        g.add(surfer.label("INVINCIBLE", 60, 190, WHITE, ui.FONT_SMALL))
        self.ghost = False
        gh = surfer.checkbox(220, 186)
        gh.callback = self.set_ghost
        g.add(gh)
        g.add(surfer.label("WALK THROUGH WALLS", 260, 190, WHITE,
                           ui.FONT_SMALL))
        close = surfer.button(dw - 140, dh - 56, 120, 36, "CLOSE")
        close.callback = lambda _: self.ui.soon(lambda: self.debug(False))
        g.add(close)
        self.dbg.add(g)
        self.dbg.hidden = True
        self.dbg_open = False
        self.ui.add(self.dbg)

    def debug(self, on):
        self.dbg_open = on
        self.dbg.hidden = not on
        if not on:
            self.next_tick = 0.0     # the game was paused under it

    def go_close(self):
        self.debug(False)
        self.go()

    def set_invincible(self, on):
        self.invincible = bool(on)

    def set_ghost(self, on):
        self.ghost = bool(on)

    def go(self):
        name, n, count = PORTED[self.pick_level.value]
        v = min(self.pick_var.value, count - 1)
        self.visits[n] = v
        if n == 0:
            self.load_level(0, 0, 5, 5)
            return
        hub = __import__("level0_v0")
        for rec in hub.EXITS:
            if rec[0] == n:
                self.load_level(n, v, rec[1], rec[2])
                return

    # --- levels ---------------------------------------------------------

    def fx(self, x):
        return self.L.W - 1 - x if self.L.MIRROR_X else x

    def fy(self, y):
        return self.L.H - 1 - y if self.L.MIRROR_Y else y

    def load_level(self, n, v, cx, cy, L=None):
        """Level n as variant v, entered at (cx, cy) as the exit record
        gives it -- unmirrored; this level's flips apply ($28e78)."""
        L = L or level_module(n, v)     # ...or a factory map, as a level
        self.L = L
        self.entry = (cx, cy)
        self.level = n
        self.variant = v
        self.text.font = T.LAND_FONTS.get(n, 6)
        self.pal_words = self.pal_mods.setdefault(L.PALETTE,
                                                  list(L.PALETTE_WORDS))
        self.pal_sfx = self.pal_state()
        self.frame_view(n)
        self.load_art()
        old_live = self.live
        self.live = None
        if n == END_LEVEL:
            self.live = LiveSprites(self.L, self.pal_words)
            self.sprites = self.live.img
        self.grid = [bytearray(r) for r in L.GRID]
        for i, (name, lvl, count) in enumerate(PORTED):
            if lvl == n:
                self.pick_level.value = i
        self.pick_var.value = v

        self.cells = {}
        for x, y, k in L.FLAGS:
            self.cells[(x, y)] = ("script", k)
        for x, y, tx, ty in L.TELEPORTS:
            self.cells[(x, y)] = ("teleport", tx, ty)
        for k, (x, y) in enumerate(L.EXIT_CELLS):
            if n:                          # the hub's are reached by script
                self.cells[(x, y)] = ("exit", k)
        if n == 0:
            self.cells[FACTORY_CELL] = ("factory",)
        self.factory_gate.hidden = n != 0

        self.items = {}
        for x, y in L.KEYS:
            self.items[(x, y)] = KEY
        for x, y in L.LOCKS:
            self.items[(x, y)] = LOCK
        for x, y in L.TREASURES:
            self.items[(x, y)] = TREASURE + (self.rng() & 3)
        for x, y, code in L.OVERLAYS:
            self.items[(x, y)] = code

        for s in self.patch_pool + self.item_pool + self.gate_pool:
            s.hidden = True
        self.patches = {}            # cell -> sprite, the ones in view
        self.changed = set()         # every cell a set_tile rewrote
        self.patch_free = list(self.patch_pool)
        for s in self.patch_pool:
            s.set_image(self.tiles)
        self.dots = 0                # $24722, cleared by every level load
        self.power = 0               # $2473a, in VBLs (3 a tick)
        self.combo = 0               # $2473c
        self.gates = []
        # gates are kinds 24..41; a smaller kind placed by the level is a
        # passing thing, not a picture (MAJOR HAZARD's 24 kind 9s at 24,1:
        # the loader gives each a 12-tick counter, $29670, and Hatari has
        # none left a few seconds in)
        still = [a for a in L.ACTORS if GATE_KIND <= a[2] < MONSTER_KIND]
        self.gate_frames = still[:len(self.gate_pool)]
        for i, (x, y, kind, frame) in enumerate(still[:len(self.gate_pool)]):
            s = self.gate_pool[i]
            s.set_image(self.sprites)
            s.set_src(*src(frame))
            s.hidden = False
            self.gates.append((s, x * 4, y * 4))

        for s in self.actor_pool + self.shot_pool + [self.bandit]:
            s.set_image(self.sprites)
        for s in self.actor_pool + self.shot_pool:
            s.hidden = True
        if old_live:
            old_live.img.destroy()      # nothing draws from it now
        self.actors = []
        # handed out bottom first, so an actor spawned later draws over
        # one spawned earlier: THE END's horizon (kind 132) is spawned
        # after the sun it hides as it sets
        self.free = list(reversed(self.actor_pool))
        # every actor the LEVEL places is never despawned: the loader
        # sets bit 5 of $2f on it ($2963c) whatever its type says. Hatari,
        # UNDERWORLD ARENA 1A: all sixteen kind-102s (type flags 0) still
        # there with $32 at 250 -- the port was dropping them at 225
        for x, y, kind, (wait, d, step) in L.MOVERS:
            m = self.make_actor(kind, x, y, d & 3)
            if m:
                m.step, m.wait = step or 1, wait
                m.flags |= F_STAYS
        own_art = getattr(L, "ACTOR_ART", None)   # a factory map's lands
        for i, (x, y, kind, frame) in enumerate(L.ACTORS):
            if kind >= MONSTER_KIND:        # a monster placed, not a gate
                m = self.make_actor(kind, x, y, self.rng() & 3)
                if m:
                    m.flags |= F_STAYS
                    if own_art:
                        m.sprite.set_image(own_art[i])
            elif kind < GATE_KIND:
                self.effect(kind, x * 4, y * 4, 12)
        # what the level setup ($28b7a, $28c24) leaves in the variables:
        # 3 and 4 zero so the level's tick script runs its setup once
        v = self.vars
        v[3] = v[4] = v[253] = 0
        v[254], v[255] = 1, 2
        v[1] = self.hub_leaves if n == 0 else self.variant
        v[0] = 1
        self.trig_cool = 0
        self.trail = []
        self.shots = [[s, 0, 0, 0, 0, 0] for s in self.shot_pool]
        self.cooldown = 0
        self.tick_n = 0
        self.spawn_i = 0
        self.alt = 0

        self.ux, self.uy = self.fx(cx) * 4, self.fy(cy) * 4
        # arriving ON a teleport follows it: MAJOR HAZARD's hub record
        # enters at 0,0, a teleport to 57,49, and Hatari lands there
        what = self.cells.get((self.ux // 4, self.uy // 4))
        if what and what[0] == "teleport":
            self.ux, self.uy = what[1] * 4, what[2] * 4
        self.back = (self.ux, self.uy)
        # $28f2c: every level starts his cell ring over -- 32 slots of
        # cell 0 at 16 ticks, the index on the last, then his first
        # update ($27cfa) takes the next slot for where he stands.
        # Measured from tb_welkin.sav: slot 0 his cell, the rest 0/16
        self.hist = [0] * 32
        self.hcnt = [16] * 32
        self.hidx = 31
        self.remember()
        self.dir = 2
        self.moving = False
        self.step = 0
        self.camx = self.camy = 0
        self.over_at = 0
        if n == END_LEVEL:
            self.frozen = END_FROZEN
        self.follow(force=True)
        self.item_imgs = getattr(L, "ITEM_ART", {})
        self.edit_btn.node.hidden = n != FACTORY_LEVEL
        self.show_items()
        self.hud()
        self.draw()

    def frame_view(self, n):
        """The view's size and place for level n: the usual square, or
        THE END's full screen, centred, with the panel hidden."""
        end = n == END_LEVEL
        self.vw, self.vh = END_VIEW if end else (VIEW, VIEW)
        if end:
            x = (W - self.vw * UNIT) // 2
            y = (H - self.vh * UNIT) // 2
        else:
            x, y = self.home
        self.vx, self.vy = x, y
        for n_ in [self.map] + self.cyc_pool + [self.stage]:
            n_.x_pos, n_.y_pos = x, y
        self.stage.set_clip(self.vw * UNIT, self.vh * UNIT)
        for c in self.chrome:
            c.hidden = end
        if not end:
            self.panel.shown = None      # it was hidden: draw it again

    def pal_state(self):
        """The baked palette state closest to what the scripts have set."""
        best, score = "", -1
        for sfx, words in self.L.PAL_STATES:
            n = sum(1 for a, b in zip(words, self.pal_words) if a == b)
            if n > score:
                best, score = sfx, n
        return best

    def load_art(self):
        key = (self.L.PALETTE, self.pal_sfx)
        self.sprites = art.image("sprites_p%d%s_x%d.png" % (key + (S,)))
        self.tiles = art.image("tiles_p%d%s_x%d.png" % (key + (S,)))
        self.item_art = art.image("items_p%d%s_x%d.png" % (key + (S,)))
        # the map is BUILT, not shipped: 16 palette words and the grid
        # are all a level is ($28e78 draws it the same way, tile by tile)
        words = dict(self.L.PAL_STATES).get(self.pal_sfx,
                                            self.L.PALETTE_WORDS)
        old = getattr(self, "map_img", None)
        if getattr(self.L, "MAP", None):
            # a factory map brings its own picture, each tile in its own
            # land's colours; taken once, and freed like any other
            self.map_img, self.L.MAP = self.L.MAP, None
        elif getattr(self.L, "FACTORY", False):
            self.map_img = old
        else:
            self.map_img = self.build_level(
                [bytes((c & 0xFF, c >> 8)) for c in (st_rgb(v)
                                                     for v in words)], 2)
        self.map.set_image(self.map_img)
        self.map.scale = S
        if old and old is not self.map_img:
            old.destroy()            # the sprite is off it: safe to free
        self.load_cycle()

    def build_level(self, px, size, fmt=None):
        """The level's grid drawn from tiles.bin, one row of pixels at a
        time: px[index] is a pixel's bytes (size of them) for each of the
        16 palette indices -- colours for the map, 0/255 for a mask."""
        L, TI = self.L, tile_indices()
        w = L.W * 16
        img = (surfer.image_new(w, L.H * 16, fmt) if fmt is not None
               else surfer.image_new(w, L.H * 16))
        mv, st = memoryview(img), img.stride
        rows = {}
        o = 0
        for grow in self.L.GRID:
            tiles = []
            for t in grow:
                r = rows.get(t)
                if r is None:
                    b = t * 256
                    r = rows[t] = [b"".join(px[c] for c in TI[b + y * 16:
                                                                b + y * 16 + 16])
                                   for y in range(16)]
                tiles.append(r)
            for y in range(16):
                mv[o:o + w * size] = b"".join(tr[y] for tr in tiles)
                o += st
        img.flush()
        return img

    def load_cycle(self):
        """Masks for the entries of this state's palette that cycle. The
        old masks are let go first: sprites off them, THEN the images
        destroyed -- a sprite left on a destroyed image draws freed
        memory."""
        for m, img, row in self.cyc:
            m.set_image(self.blank_a8)
            m.hidden = True
            img.destroy()
        self.cyc = []
        words = (() if getattr(self.L, "FACTORY", False) else
                 dict(self.L.PAL_STATES).get(self.pal_sfx, ()))
        pool = list(self.cyc_pool)
        for i, v in enumerate(words):
            if not (v & 0x8000) or not pool:
                continue
            # built like the map: opaque where the level has index i
            img = self.build_level([b"\xff" if c == i else b"\x00"
                                    for c in range(16)], 1, surfer.A8)
            m = pool.pop(0)
            m.set_image(img)
            m.scale = S
            m.hidden = False
            self.cyc.append((m, img, (0x10000 - v) % len(T.CYCLE)))
        self.retint()

    def retint(self):
        """Each cycling mask to its row's colour at this phase; a colour
        that did not change costs nothing."""
        for m, img, row in self.cyc:
            v = T.CYCLE[row][self.cyc_phase]
            c = surfer.rgb(((v >> 8) & 7) * 255 // 7, ((v >> 4) & 7) * 255 // 7,
                           (v & 7) * 255 // 7)
            if img.tint != c:
                img.tint = c
                m.damage()

    def repaint(self):
        """After op $11: if the palette now matches another baked state,
        swap every picture over to it."""
        if self.live:
            # THE END steps through a palette a VBL at a time: the map is
            # built again and its sprites repainted, in place
            old = self.map_img
            self.map_img = self.build_level(
                [bytes((c & 0xFF, c >> 8)) for c in
                 (st_rgb(v) for v in self.pal_words)], 2)
            self.map.set_image(self.map_img)
            old.destroy()
            self.live.paint(self.pal_words)
            for s in self.actor_pool + self.shot_pool + [self.bandit]:
                s.damage()
            return
        sfx = self.pal_state()
        if sfx == self.pal_sfx:
            return
        self.pal_sfx = sfx
        self.load_art()
        for s in self.actor_pool + self.shot_pool + [self.bandit]:
            s.set_image(self.sprites)
        for s, gx, gy in self.gates:
            s.set_image(self.sprites)
        for s in self.patch_pool:
            s.set_image(self.tiles)
        for (x, y), s in self.patches.items():
            s.set_src(*src(self.grid[y][x]))
        for s in self.item_pool:
            s.set_image(self.item_art)
        for cell, s in self.item_sprites.items():
            s.set_src(*src(self.items[cell]))
        for i, (x, y, kind, frame) in enumerate(self.gate_frames):
            self.gates[i][0].set_src(*src(frame))
        self.draw()

    def show_items(self):
        """Items are drawn by the VIEW, not by the level: a pool sprite
        is lent to each item inside the window and taken back when it
        scrolls off. A level has more items than the pool (the Guardian
        has 71) and MicroPython's dict is not ordered, so lending by
        level order drew a hash-chosen 32 -- the lock by its exit among
        the ones left out."""
        for s in self.item_pool:
            s.hidden = True
            s.set_image(self.item_art)
        self.item_sprites = {}
        self.item_free = list(self.item_pool)

    def take_item(self, cell):
        self.items.pop(cell, None)
        s = self.item_sprites.pop(cell, None)
        if s:
            s.hidden = True
            self.item_free.append(s)

    def set_tile(self, t, x, y):
        if not (0 <= x < self.L.W and 0 <= y < self.L.H):
            return
        self.grid[y][x] = t
        self.take_item((x, y))       # the cell's word is replaced whole
        # drawn by lend_patches, the view's rule: SHADOWLAND eats 181
        # cells and the pool is for what is on screen
        self.changed.add((x, y))
        s = self.patches.get((x, y))
        if s is not None:
            s.set_src(*src(t))

    def hud(self):
        self.panel.palette(self.pal_words)
        self.panel.draw((self.L.NAME.encode(),
                         self.L.LABEL.encode() if self.level else b"",
                         self.score * 10, self.lives, self.rank, self.keys,
                         self.vars[6]))

    # --- the rank ($2a716): how brave he is, and what a kill is worth ------

    def remember(self):
        """$27d28, every tick he stands centred in a cell: a ring of the
        last 32 cells he has stood in and how long in each -- 15 on
        arriving, one more a tick, to 30000."""
        if self.ux % 4 or self.uy % 4:
            return
        cell = (self.ux // 4) << 8 | (self.uy // 4)
        i = self.hidx
        if self.hist[i] != cell:
            i = self.hidx = (i + 1) & 31
            self.hist[i] = cell
            self.hcnt[i] = 15
        self.hcnt[i] = min(self.hcnt[i] + 1, 30000)

    def lingering(self):
        """$2a810: time spent near here lately. Every remembered cell
        within 12 (Manhattan) counts its ticks x a weight by distance;
        further ones count their ticks bare -- the ST skips only the
        multiply. Each is divided by its age (1 for the newest, 6 for
        the oldest) and the lot capped at 30000."""
        H = T.HUD
        x, y = self.ux // 4, self.uy // 4
        total, i = 0, self.hidx
        for age in range(31, -1, -1):
            c, n = self.hist[i], self.hcnt[i]
            d = abs((c >> 8) - x) + abs((c & 0xFF) - y)
            if d < 12:
                n = min(n * H["dist_w"][d], 65000)
            total += n // H["age"][age]
            i = (i - 1) & 31
        return min(total, 30000)

    def rate(self):
        """$2a756, a tick in any land but the hub, SHADOWLAND and 17: the
        lingering picks a step (0 for 3100 and over, up to 8 for 600;
        under 600 the ST's walk finds the 0 after its table and answers
        9, which it turns into 4), the rank adds its drift, and the
        rating (0..1000) picks the rank. A kill is worth the rank's
        multiplier ($2a15e)."""
        H = T.HUD
        d0, d1 = self.lingering(), 0
        for w in H["steps"]:
            if d0 >= w:
                break
            d1 += 1
        if d1 == 9:
            d1 = 4
        r = self.rating + d1 + H["ranks"][self.rank][3]
        self.rating = max(0, min(r, 1000))
        for k, (name, at, mult, drift) in enumerate(H["ranks"]):
            if self.rating >= at:
                self.rank, self.mult = k, mult
                break

    def say(self, text):
        self.msg.set_text(wrap(text))
        self.ui.after(6000, lambda: self.msg.set_text(""))

    def exit_to(self, k, done=False):
        """Exit record k: the level, and where to stand in it. Leaving a
        level moves it on to its next variant ($27c0e). DONE is the way
        out that counts as completing it ($27bc4: an exit cell, op $1a,
        the last Shadowland dot), which the journal shows as that land's
        variant ($20874); op $29 is the way out that does not."""
        lvl, x, y = self.L.EXITS[k][:3]
        # $27c0e bumps the land being LEFT before $25434 loads the next
        # one, so a way out into the same land (KING'S CROWN's Zardoz
        # scroll sets 3C and exits into itself) arrives a stage on: 3D
        bumped = dict(self.visits)
        if self.level:
            bumped[self.level] = min(15, self.visits.get(self.level,
                                                     self.variant) + 1)
        v = bumped.get(lvl, 0)
        try:
            __import__("level%d_v%d" % (lvl, v))
        except ImportError:
            names = self.L.LEVEL_NAMES
            self.say("GATE TO %s\n(not ported yet)" % (
                names[lvl] if lvl < len(names) else lvl))
            self.ux, self.uy = self.back
            self.moving = False
            return
        if done:                     # $27c08: the COUNTER, before the bump
            self.completed[self.level] = self.visits.get(self.level,
                                                         self.variant)
        self.visits = bumped
        if not self.level:
            self.hub_leaves += 1
        self.load_level(lvl, v, x, y)

    # --- the script VM ($26f36) ------------------------------------------

    def run_script(self, k):
        """A script cell, as $27908 runs it: var 0 the player, 25/26 where
        he stands, unflipped."""
        if k < len(self.L.SCRIPT_OFFS):
            v = self.vars
            v[0] = 1
            v[25], v[26] = self.fx(self.ux // 4), self.fy(self.uy // 4)
            self.script = self.run_at(self.L.SCRIPT_OFFS[k])
            self.waiting = None
            self.resume(None)

    def tick_script(self):
        """The level's own script from its first byte, every tick
        ($2799c, in the main loop)."""
        self.vars[0] = 1
        self.script = self.run_at(0)
        self.waiting = None
        self.resume(None)

    def resume(self, answer):
        """Run the script on until it waits for the keyboard or ends."""
        try:
            self.waiting = self.script.send(answer)
        except StopIteration:
            self.end_script()
        except (IndexError, KeyError, ValueError):
            self.end_script()           # off the end of what we export
        except Restart as r:
            self.end_script()
            self.restore(r.args[0])
        if self.pal_dirty:
            self.pal_dirty = False
            self.repaint()

    pal_dirty = False

    def end_script(self):
        self.script = None
        self.waiting = None
        if self.text.shown:
            self.text.show(False)
            self.text.reset()
            self.next_tick = 0.0     # the game was paused under the text

    def text_on(self):
        if not self.text.shown:
            self.text.show(True)

    # --- the TIMEGATES JOURNAL (hub script 0) ----------------------------

    def journal_page(self):
        """Op $28 ($25754): which lands are done and in which variant,
        the artifacts in hand, a gate picture per land. The ST saves and
        puts back the pen around each print ($2b312); so does this."""
        J, t = T.JOURNAL, self.text
        keep = (t.font, t.color, t.margin, t.x, t.y, t.line)
        for col, y in J["rules"]:
            t.at(col, y)
            t.write(J["rule"])
        art = self.vars[6]
        if art:
            x, y = J["artifact_at"]
            for bit in range(16):
                if art & (1 << bit):
                    t.picture(J["artifacts"][bit], x, y)
                    x += 16
        else:
            t.write(J["none"])
        for x, y, frame in J["icons"]:
            t.picture(J["art"][frame], x, y)
        for n, (ctrl, name) in enumerate(J["lands"]):
            t.write(ctrl)
            d = self.completed.get(n + 1)
            t.color = J["label_color"]
            t.write(b"   " if d is None else
                    bytes((0x31 + ((d >> 2) & 3), 0x41 + (d & 3), 0x20)))
            t.color = J["name_color"]
            t.write(name)
        t.font, t.color, t.margin, t.x, t.y, t.line = keep

    def slot(self, item):
        """A buffer number typed as an item: '1'..'6' ($26fda)."""
        s = self.item_strs.get(item, b"") or b"1"
        return ((s[0] & 7) - 1) % 6

    def snapshot(self):
        x, y = self.fx(self.ux // 4), self.fy(self.uy // 4)
        return {"level": self.level, "variant": self.variant, "at": (x, y),
                "vars": list(self.vars), "visits": dict(self.visits),
                "completed": dict(self.completed),
                "hub_leaves": self.hub_leaves,
                "pal_mods": {k: list(w) for k, w in self.pal_mods.items()},
                "score": self.score, "lives": self.lives, "keys": self.keys,
                "rating": self.rating, "rank": self.rank,
                "treasure_bonus": self.treasure_bonus}

    def journal_save(self, n):
        """Op $2c: the game into buffer n. The ST's six buffers are on
        the disk ($2088c + n*$6d0); these are the app's own saved data."""
        d = self.ui.load_data({})
        slots = d.get("journal") or {}
        slots[n] = self.snapshot()
        d["journal"] = slots
        self.ui.save_data(d)

    def journal_load(self, n):
        """Op $2d: buffer n, or None when it is empty."""
        return (self.ui.load_data({}).get("journal") or {}).get(n)

    def restore(self, st):
        self.vars = list(st["vars"])
        self.visits = dict(st["visits"])
        self.completed = dict(st["completed"])
        self.hub_leaves = st["hub_leaves"]
        self.pal_mods = {k: list(w) for k, w in st["pal_mods"].items()}
        self.score, self.lives = st["score"], st["lives"]
        self.keys, self.treasure_bonus = st["keys"], st["treasure_bonus"]
        self.rating = st.get("rating", T.HUD["start_rating"])
        self.rank = st.get("rank", T.HUD["start_rank"])
        self.mult = T.HUD["ranks"][self.rank][2]
        self.item_strs = {}
        x, y = st["at"]
        self.load_level(st["level"], st["variant"], x, y)
        self.hud()

    def run_at(self, pc):
        code, v = self.L.SCRIPTS, self.vars
        for _ in range(4000):
            op = code[pc]
            pc += 1
            a = code[pc:pc + 4]
            n = T.OP_LEN[op] if op < len(T.OP_LEN) else -1
            if n < 0:
                return
            pc += n
            if op in (0x08, 0x09):
                if op == 0x08:
                    d1, d2, c = v[a[0]], v[a[2]], a[1]
                    d1, d2 = signed16(d1), signed16(d2)
                    ok = (d1 == d2, d1 != d2, d1 < d2, d1 > d2,
                          (d1 & d2) != 0)[c] if c < 5 else True
                else:
                    same = (self.item_strs.get(a[0], b"") ==
                            self.item_strs.get(a[2], b""))
                    ok = same if a[1] == 0 else not same
                if not ok:
                    pc = self.skip(pc)
            elif op == 0x03:
                self.text_on()
                pc = self.text.write(code, pc)
            elif op in (0x00, 0x01):
                # the banner is printed off to the side ($2730e): the
                # script's cursor ($24744/6) is never written back and the
                # colour ($246d4) is saved and restored, so a prompt after
                # it echoes where the question left off, in its colour
                self.text_on()
                t = self.text
                keep = (t.x, t.y, t.color)
                t.write(PRESS_ESC)
                t.x, t.y, t.color = keep
            elif op == 0x02:
                self.text.color = a[0]
            elif op == 0x04:
                self.text_on()
                self.text.write(self.item_strs.get(a[0], b"") + b"\0")
            elif op == 0x05:
                self.text_on()
                self.text.write(bytes([0x30 | (v[a[0]] & 15), 0]))
            elif op in (0x06, 0x07):
                # typed input: a[0] letters into item a[1]. Esc ends the
                # script ($275d4) -- except for 7, where it is Return
                self.text_on()
                line = yield ("input", a[0], op == 0x07)
                if line is None:
                    return
                self.item_strs[a[1]] = line
            elif op == 0x0C:
                end = code.index(b"\0", pc)
                self.item_strs[a[0]] = bytes(code[pc:end])
                pc = end + 1
            elif op == 0x0D:
                v[a[0]] = signed(a[1]) & 0xFFFF
            elif op == 0x0E:
                v[a[0]] = (a[1] << 8) | a[2]
            elif op == 0x0F:
                self.item_strs[a[0]] = self.item_strs.get(a[1], b"")
            elif op == 0x10:
                v[a[0]] = v[a[1]]
            elif op == 0x12:
                self.visits[a[0]] = a[1] & 15
            elif op == 0x1E:
                v[a[0]] = (v[a[0]] + v[a[1]]) & 0xFFFF
            elif op == 0x1F:
                v[a[0]] = (v[a[0]] - v[a[1]]) & 0xFFFF
            elif op == 0x15:
                pc = self.L.SCRIPT_OFFS[a[0]]
            elif op == 0x16:
                yield from self.run_at(self.L.SCRIPT_OFFS[a[0]])
            elif op == 0x17:
                return
            elif op in (0x0B, 0x1B, 0x2B):
                if op == 0x2B and not self.over_at:
                    # $26f4a: both players done -- the game ends a moment
                    # later ($27e3c counts 20 ticks)
                    self.over_at = self.tick_n + GAME_OVER_WAIT
                return
            elif op in (0x1A, 0x29):
                self.end_script()
                self.exit_to(a[0], done=op == 0x1A)
                return
            elif op == 0x28:
                self.text_on()
                self.journal_page()
            elif op == 0x2C:
                self.journal_save(self.slot(a[0]))
            elif op == 0x2D:
                st = self.journal_load(self.slot(a[0]))
                if st:
                    raise Restart(st)
                self.item_strs[a[1]] = b"B"     # $4200: an empty buffer
            elif op == 0x21:
                self.set_tile(a[0], self.fx(a[1]), self.fy(a[2]))
            elif op == 0x1D:
                self.score += a[0]
                self.hud()
            elif op == 0x11:
                # a word of the level's palette ($273d6): the lights
                if a[0] < 16:
                    self.pal_words[a[0]] = pal_word((a[1] << 8) | a[2])
                    self.pal_dirty = True
            elif op == 0x1C:
                # item a, byte by byte, += random % item b's byte ($277f2)
                dst = bytearray(pad20(self.item_strs.get(a[0], b"")))
                for i, c in enumerate(self.item_strs.get(a[1], b"")[:20]):
                    if c:
                        dst[i] = (dst[i] + (self.rng() & 0x7FFF) % c) & 0xFF
                self.item_strs[a[0]] = bytes(dst).rstrip(b"\0")
            elif op == 0x26:
                self.invuln += a[0]             # $48, not lives
            elif op == 0x13:
                # $2a4b0, n + 1 times, on the CURRENT player ($24780): a
                # script hurts both players by swapping (op $14) between
                # two of these, and in a one-player game player 2 is not
                # there to hurt -- CHEOPS' second warning is 4 lives, not 8
                if not self.invincible and v[0] == 1:
                    self.lives -= a[0] + 1
                    self.hud()
                    if self.lives < 0:
                        self.game_over()
                        return
            elif op == 0x14:
                v[0] ^= 3                       # the other player
            elif op == 0x27:
                self.trig_cool = 0
            elif op == 0x20:
                old = bytearray(pad20(self.item_strs.get(a[0], b"")))
                if a[1] < 20:
                    old[a[1]] = a[2]
                self.item_strs[a[0]] = bytes(old).rstrip(b"\0")
            elif op in (0x22, 0x23, 0x24, 0x25):
                # spawn: kind, x, y (and a direction for $25, remapped by
                # the flips); $23/$24 fade it in first ($27158)
                if op == 0x25:
                    d = DIR_REMAP[(self.variant & 3) * 4 + (a[3] & 3)]
                else:
                    d = self.rng() & 3
                m = self.make_actor(a[0], self.fx(a[1]), self.fy(a[2]), d)
                if m and op in (0x23, 0x24):
                    m.wait = 21
            elif op == 0x18:
                self.teleport(self.fx(a[0]), self.fy(a[1]))
            elif op == 0x19:
                dx, dy = signed(a[0]), signed(a[1])
                if self.L.MIRROR_X:
                    dx = -dx
                if self.L.MIRROR_Y:
                    dy = -dy
                self.teleport(self.ux // 4 + dx, self.uy // 4 + dy)

    def skip(self, pc):
        """A false IF skips to its $0a, nested IFs whole ($276b4)."""
        code = self.L.SCRIPTS
        while True:
            op = code[pc]
            pc += 1 + max(0, T.OP_LEN[op] if op < len(T.OP_LEN) else 0)
            if op == 0x0A:
                return pc
            if op == 0x03:
                pc = self.skip_text(pc)
            elif op == 0x0C:
                pc = code.index(b"\0", pc) + 1
            elif op in (0x08, 0x09):
                pc = self.skip(pc)

    def skip_text(self, pc):
        code = self.L.SCRIPTS
        while True:
            c = code[pc]
            pc += 1
            if c == 0:
                return pc
            if c in (2, 7):
                pc += 1
            elif c == 3:
                pc += 2

    def typing(self):
        """Feed the keyboard to a script waiting on input ($274b4)."""
        _, maxlen, esc_is_return = self.waiting
        for k in surfer.keys():
            kind, text = k[0], k[1]
            if kind == surfer.KEY_ESC:
                if esc_is_return:
                    self.finish_line()
                else:
                    self.typed = None
                    self.resume(None)
                return
            if kind == surfer.KEY_ENTER:
                if maxlen:
                    self.finish_line()
                    return
            elif kind == surfer.KEY_BACKSPACE:
                self.typed = self.typed[:-1]
                self.echo()
            elif (kind == surfer.KEY_TEXT and text
                    and len(self.typed) < maxlen):
                c = text.upper()[:1]
                if " " <= c <= "Z":
                    self.typed += c
                    self.echo()

    def echo(self):
        t = self.text
        t.x, t.y = self.type_at
        t.write(self.typed.encode() + b" \0")

    def finish_line(self):
        line = self.typed.encode()
        self.typed = None
        self.resume(line)

    # --- the bandit -------------------------------------------------------

    def tile(self, cx, cy):
        if 0 <= cx < self.L.W and 0 <= cy < self.L.H:
            return self.grid[cy][cx]
        return 0

    def blocked(self, cx, cy, d):
        t = self.tile(cx, cy)
        if t < SOLID_BELOW or t == RUBBLE:
            return True
        return ARROWS <= t < ARROWS + 4 and t - ARROWS == d

    def enter(self, cx, cy, d):
        """The target check before a step into a new cell ($26c48):
        walls stop him, a lock wants a key, pickups are taken."""
        if self.ghost:
            # a testing aid, not the game: only the map's edge stops him.
            # Keys and treasure are still picked up on the way through.
            if not (0 <= cx < self.L.W and 0 <= cy < self.L.H):
                return False
            item = self.items.get((cx, cy))
            if item == KEY and not self.keys:
                self.keys = 1
                self.score += 15
            elif item is not None and TREASURE <= item < TREASURE + 4:
                self.treasure_bonus += 10
                self.score += self.treasure_bonus
            else:
                return True
            self.take_item((cx, cy))
            self.hud()
            return True
        if self.tile(cx, cy) == RUBBLE:
            # $26d66: walking into $eb shows it -- the cell becomes one of
            # the walls $8f..$91 at random, for a cubit's worth (score +1),
            # and stays that way. DARKSIDE DARE's maze is 519 of these,
            # black on black until he finds them
            r = self.rng() & 3
            while not r:
                r = self.rng() & 3
            self.set_tile(0x8E + r, cx, cy)
            self.score += 1
            self.hud()
            return False
        if self.blocked(cx, cy, d):
            return False
        item = self.items.get((cx, cy))
        if item is None:
            return True
        if ARROWS <= item < ARROWS + 4:
            return item - ARROWS != d
        if item == LOCK:
            if not self.keys:
                return False
            self.keys -= 1
            self.score += 25
        elif item == KEY:
            if self.keys:
                return False                # one key at a time
            self.keys = 1
            self.score += 15
        elif TREASURE <= item < TREASURE + 4:
            self.treasure_bonus += 10
            self.score += self.treasure_bonus
        else:
            return True
        self.take_item((cx, cy))
        self.hud()
        return True

    def want(self):
        p = surfer.pad(0)
        if p.up:
            return 0
        if p.right:
            return 1
        if p.down:
            return 2
        if p.left:
            return 3
        return None

    def walk(self):
        if self.frozen:
            self.frozen -= 1
            return
        w = self.want()
        # fire held turns him WITHOUT walking only from a standstill:
        # $26914 keeps the step when last tick's speed (+$14) was not
        # zero, so a bandit already moving walks on and fires as he goes
        if w is not None and surfer.pad(0).a and not self.moving:
            if not (self.ux % 4 or self.uy % 4):
                self.dir = w                # aiming: turn, do not walk
                self.moving = False
                self.step = 0
                return
            w = None
        mid = self.ux % 4 or self.uy % 4
        d = None
        if w is not None:
            if (w in (0, 2) and self.ux % 4) or (w in (1, 3) and self.uy % 4):
                d = self.dir if self.moving else None
            else:
                d = w
            if d is None or not self.moving:
                self.dir = w
        elif mid:
            d = self.dir                     # let go: finish into the cell
        if d is not None and (self.ux % 4 == 0 if d in (1, 3)
                              else self.uy % 4 == 0):
            if not self.enter(self.ux // 4 + DX[d], self.uy // 4 + DY[d], d):
                d = None
        self.moving = d is not None
        if not self.moving:
            self.step = 0
            return
        self.dir = d
        self.ux += DX[d]
        self.uy += DY[d]
        self.step += 1
        if self.ux % 4 == 0 and self.uy % 4 == 0:
            self.arrived(self.ux // 4, self.uy // 4)

    def arrived(self, cx, cy):
        if not self.trail or self.trail[-1] != (cx, cy):
            self.trail.append((cx, cy))
            del self.trail[:-TRAIL]
        t = self.tile(cx, cy)
        if t == DOT or t == PILL:
            self.eat(cx, cy, t)
            if self.script:
                return
        elif t in TRAPS:
            self.spring(cx, cy)
            if self.lives < 0:
                return
        what = self.cells.get((cx, cy))
        if what is None:
            self.back = (self.ux, self.uy)
            return
        if what[0] == "teleport":
            self.teleport(what[1], what[2])
        elif what[0] == "exit":
            self.exit_to(what[1], done=True)
        elif what[0] == "factory":
            self.open_factory()

    # --- THE FACTORY ------------------------------------------------------

    def open_factory(self):
        import factory
        self.moving = False
        self.factory = factory.Factory(self, sys.modules[__name__])

    def play_factory(self):
        """PLAY: the editor's map as a level, the bandit in the middle of
        the view it was showing."""
        L = self.factory.level()
        self.factory.destroy()
        self.factory = None
        self.next_tick = 0.0
        self.load_level(FACTORY_LEVEL, 0, L.START[0], L.START[1], L)

    def edit_factory(self):
        """Back from playing a factory map to the editor."""
        if self.level == FACTORY_LEVEL and not self.factory:
            self.end_script()
            self.open_factory()

    def close_factory(self):
        self.factory.destroy()
        self.factory = None
        if self.level != 0:          # SAVE & EXIT after playing it
            self.load_level(0, 0, 5, 5)
        x, y = FACTORY_CELL
        self.ux, self.uy = x * 4, (y + 1) * 4
        self.back = (self.ux, self.uy)
        self.dir, self.moving, self.step = 2, False, 0
        self.next_tick = 0.0
        self.follow(force=True)
        self.draw()

    def closing(self):
        if self.factory:
            self.factory.save()     # a quit while building keeps the work

    def eat(self, cx, cy, t):
        """$27ab2/$27adc: a dot is a point, a pellet five and a spell of
        power (130 - 6 x the variant VBLs); the 181st of either runs the
        level's script 0 -- SHADOWLAND's 2500 cubits."""
        self.set_tile(FLOOR, cx, cy)
        if t == DOT:
            self.score += 1
        else:
            self.score += 5
            self.power = max(0, 130 - 6 * self.variant)
        self.hud()
        self.dots += 1
        if self.dots == ALL_DOTS:
            # $27ac8: exit record 0, COMPLETED -- measured in Hatari
            # (probe_dots.py): the 181st dot puts the bandit in the hub at
            # 11,10 with $20874[5] set. It does not run script 0 (the
            # 2500-cubit prize), which this port used to
            self.exit_to(0, done=True)

    def spring(self, cx, cy):
        """$27b26: a trap under a living bandit (player word 0 is the
        SHADOW flag, and a shadow crosses them free) becomes ground, $9d,
        and takes a life through $2a4b0 -- with no safety check, unlike a
        monster. The port has no shadow; INVINCIBLE keeps the life but
        the trap still springs."""
        self.set_tile(SPRUNG, cx, cy)
        if self.invincible:
            return
        self.lives -= 1
        self.hud()
        if self.lives < 0:
            self.game_over()

    def power_tick(self):
        """$285d2, in the VBL: colour 15 blue while the power lasts, and
        flashing on bit 2 of the count for its last 25."""
        if self.power:
            self.power = max(0, self.power - 3)
        blue = self.power > 25 or bool(self.power & 4)
        want = 0x007 if blue else self.L.PALETTE_WORDS[15]
        if self.power == 0:
            self.combo = 0
        if self.pal_words[15] != want and any(
                sfx == "_pw" for sfx, w in self.L.PAL_STATES):
            self.pal_words[15] = want
            self.repaint()

    def teleport(self, cx, cy):
        """$27b58: every jump -- a hole, a ladder, a script's teleport or
        push -- leaves him 30 ticks of safety and 3 of no steering."""
        self.ux, self.uy = cx * 4, cy * 4
        self.back = (self.ux, self.uy)
        self.moving = False
        self.invuln = max(self.invuln, 30)
        self.frozen = 3
        self.follow(force=True)

    # --- the gun ------------------------------------------------------------

    def gun(self):
        self.cooldown -= 1
        if self.cooldown < 0:
            self.cooldown = 0
            if surfer.pad(0).a:
                self.cooldown = RELOAD
        if self.cooldown == RELOAD:
            for sh in self.shots:
                if sh[4] == 0:
                    sh[1:] = [self.ux & ~1, self.uy & ~1, self.dir,
                              SHOT_LIFE, 0]
                    break
        for sh in self.shots:
            if sh[4]:
                self.fly(sh)

    def fly(self, sh):
        _, ux, uy, d, life, step = sh
        if (ux % 4 == 0 if d in (1, 3) else uy % 4 == 0):
            cx, cy = ux // 4 + DX[d], uy // 4 + DY[d]
            if self.tile(cx, cy) == BREAKABLE:
                self.set_tile(RUBBLE_FLOOR, cx, cy)
                sh[4] = 0
                return
            if self.blocked(cx, cy, d) or self.items.get((cx, cy)) == LOCK:
                sh[4] = 0
                return
        sh[1] = ux + DX[d] * SHOT_SPEED
        sh[2] = uy + DY[d] * SHOT_SPEED
        sh[4] = life - 1
        sh[5] = step + 1
        for m in self.actors:
            if (m.kind >= MONSTER_KIND and m.life < 0
                    and abs(m.ux - sh[1]) <= 2 and abs(m.uy - sh[2]) <= 2):
                self.shot_hits(sh, m)
                return

    def shot_hits(self, sh, m):
        """$2a05a: a pushable thing is turned to roll the shot's way, one
        with hit points loses one, anything else dies."""
        d = sh[3]
        if m.flags & F_PUSH:
            if (m.ux % 4 == 0) if d in (0, 2) else (m.uy % 4 == 0):
                m.dir = d
        elif m.flags & F_HP and m.hp > 0:
            m.hp -= 1
        else:
            if m.flags & (F_STRAIGHT | F_FOLLOW):
                self.vars[4] += 1            # $20660: a train's pieces
            if m.flags & F_SPLITS:
                # word 7: count << 8 | kind, heading away from the shot
                w = T.TYPES[m.kind][7]
                for i in range(w >> 8):
                    self.make_actor(w & 0xFF, 0, 0, (d ^ 2) + i,
                                    (m.ux, m.uy))
            if m.flags & F_SHRAPNEL:
                for i in range(3):
                    e = self.make_actor(2, 0, 0, (d ^ 2) + i, (m.ux, m.uy))
                    if e:
                        e.ttl = 10
            self.become(m, EXPLODE + self.alt, 8)
            self.alt ^= 1
            self.score += self.mult          # $2a15e: the rank's worth
            self.hud()
            sh[4] = 0
            return
        self.effect(BURST, sh[1], sh[2], 6)
        if m.flags & F_REFLECT:
            sh[3] ^= 2
        else:
            sh[4] = 0

    def effect(self, kind, ux, uy, life):
        if self.free:
            e = Actor(kind, ux, uy, self.free.pop())
            e.life = life
            self.actors.append(e)

    # --- monsters (spawn $29976, mover $29b08) -----------------------------

    def spawn(self):
        L = self.L
        if not L.SPAWNS or not L.MONSTERS or not self.free:
            return
        v = self.variant
        rate = 15 if v == 0 else (7 if v < 10 else 3)     # $27f80
        if self.tick_n & rate:
            return
        live = sum(1 for m in self.actors if m.kind >= MONSTER_KIND)
        if live >= len(L.SPAWNS) + 15 - len(self.gates):
            return
        x, y = L.SPAWNS[self.spawn_i % len(L.SPAWNS)]
        self.spawn_i += 1
        r = self.rng()
        m = self.make_actor(L.MONSTERS[r & 7], x, y, r & 3)
        if m:
            m.e = r & 7
            m.wait = 35 if v <= 3 else 20                  # $29994

    def make_actor(self, kind, cx, cy, d, units=None):
        """An actor of a type from $31588 at cell (cx, cy), or at exact
        units ($299fe)."""
        if not self.free or kind >= len(T.TYPES):
            return None
        t = T.TYPES[kind]
        ux, uy = units if units else (cx * 4, cy * 4)
        m = Actor(kind, ux, uy, self.free.pop())
        m.sprite.set_image(self.sprites)    # a factory map lends others
        m.dir = d & 3
        m.step = t[3]           # 0 stands still: THE END's stars ($29c8c)
        m.flags = t[4]
        m.hp = t[7] if t[4] & F_HP else 0
        if t[4] & F_FOLLOW and self.actors:
            m.leader = self.actors[-1]      # the slot before it
        mask = (t[5] << 16) | t[6]
        if (self.level and self.variant == 0 and kind >= MONSTER_KIND
                and self.tick_n <= 1800):
            mask &= 0x55555555               # the first minutes are slower
            if self.tick_n <= 500:
                mask &= 0x11111111
        m.mask = rol32(mask, self.tick_n)
        self.actors.append(m)
        return m

    def become(self, m, kind, life):
        m.kind, m.life, m.e, m.wait = kind, life, 0, 0

    def actor_blocked(self, m, cx, cy, d):
        t = self.tile(cx, cy)
        if t < SOLID_BELOW or t == 0xC9:
            return True
        if m.kind > 2 and 0xDD <= t <= 0xE6:
            return True
        item = self.items.get((cx, cy))
        return item == LOCK or (item is not None
                                and ARROWS <= item < ARROWS + 4
                                and item - ARROWS == d)

    def monsters(self):
        rotor = 1 << (self.tick_n & 31)
        for m in list(self.actors):
            if m.life >= 0:                  # an explosion: runs, then goes
                m.life -= 1
                m.e = (m.e + 1) & 7
                if m.life <= 0:
                    self.remove(m)
                continue
            if m.cool:
                m.cool -= 1
            inside = (self.camx - 4 <= m.ux < self.camx + self.vw
                      and self.camy - 4 <= m.uy < self.camy + self.vh)
            m.unseen = 0 if inside else m.unseen + 1
            if m.unseen >= UNSEEN_LIMIT and not m.flags & F_STAYS:
                self.remove(m)               # long off screen ($29b20)
                continue
            if m.ttl:
                m.ttl -= 1
                if not m.ttl:
                    self.remove(m)
                    continue
            if m.wait:
                m.wait -= 1
                m.e = (m.e + 1) & 7
                continue
            if not m.mask & rotor:
                continue
            if (m.kind >= MONSTER_KIND and m.ux % 4 == 0
                    and m.uy % 4 == 0):
                m.last = m.dir
                if m.flags & F_STRAIGHT:
                    pass
                elif m.flags & F_FOLLOW:
                    if m.leader in self.actors and m.leader.life < 0:
                        m.dir = m.leader.last
                elif m.flags & F_HUNT and self.hunt(m):
                    pass
                elif not self.rng() & 0x20:
                    if (self.tick_n >> 4) & 1:
                        # chase: along y unless on his row ($29c24)
                        dy = self.uy - m.uy
                        if dy:
                            m.dir = 2 if dy > 0 else 0
                        else:
                            m.dir = 1 if self.ux >= m.ux else 3
                        if m.flags & F_SHOOTS and m.unseen <= 3:
                            e = self.make_actor(5, 0, 0, m.dir,
                                                (m.ux, m.uy))
                            if e:
                                e.ttl = 10
                    else:
                        m.dir = self.rng() & 3
            d = m.dir
            if not m.step:
                m.e = (m.e + 1) & 7          # a speed of 0 moves not at all
                continue
            if (m.ux % 4 == 0 if d in (1, 3) else m.uy % 4 == 0):
                if self.actor_blocked(m, m.ux // 4 + DX[d],
                                      m.uy // 4 + DY[d], d):
                    if m.flags & F_BOUNCE:
                        m.dir ^= 2           # a fireball turns straight back
                        m.e = (m.e + 1) & 7
                        continue
                    elif m.flags & F_STRAIGHT:
                        # one way at random, then the other, then back
                        s1 = 1 if self.rng() & 0x20 else -1
                        cx, cy = m.ux // 4, m.uy // 4
                        for turn in (s1, -s1, 2):
                            nd = (m.last + turn) & 3
                            if not self.actor_blocked(m, cx + DX[nd],
                                                      cy + DY[nd], nd):
                                m.dir = d = nd   # and moves on this tick
                                break
                        else:
                            m.e = (m.e + 1) & 7
                            continue
                    elif m.kind < MONSTER_KIND:
                        self.remove(m)       # a missile ends at a wall
                        continue
                    else:
                        m.dir = self.rng() & 3
                        m.e = (m.e + 1) & 7
                        continue
            m.ux += DX[d] * m.step
            m.uy += DY[d] * m.step
            m.e = (m.e + 1) & 7
        # with a pellet's power on, a monster that touches him is EATEN
        # ($2a3d2): 10 x a combo of up to 4, and it turns into that
        # score's picture (kinds 15-18) for 30 ticks
        if self.power:
            for m in list(self.actors):
                if (m.kind >= MONSTER_KIND and not m.wait and m.life < 0
                        and abs(m.ux - self.ux) <= 2
                        and abs(m.uy - self.uy) <= 2):
                    self.combo = min(self.combo + 1, 4)
                    self.score += 10 * self.combo
                    self.become(m, 14 + self.combo, 30)
                    self.hud()
            return
        if self.invincible or self.invuln:
            return
        # touching the bandit ($2a326): a life, a burst, and the thing
        # loses a hit point -- gone below zero, else 15 ticks harmless.
        # Kinds under 10 (the fireballs) hurt from 1 unit, not 2.
        for m in list(self.actors):
            if m.wait or m.life >= 0 or m.cool:
                continue
            if m.kind >= MONSTER_KIND:
                reach = 2
            elif m.kind < 10:
                reach = 1 if m.kind in (2, 6, 7) else 2
            else:
                continue
            if abs(m.ux - self.ux) <= reach and abs(m.uy - self.uy) <= reach:
                # a train's piece COUNTS on contact as it does when shot
                # ($2a44a) -- UNDERWORLD ARENA's exit wants var 4 to be the
                # worm's exact length, so a piece run into and not counted
                # shut the way out for good
                if m.flags & (F_STRAIGHT | F_FOLLOW):
                    self.vars[4] += 1
                if m.flags & F_TOKEN:
                    self.vars[8] = 1         # $2a46a: no harm, just word 8
                    continue
                self.effect(BURST, m.ux, m.uy, 6)
                m.hp -= 1
                if m.hp < 0:
                    self.remove(m)
                else:
                    m.cool = 15
                self.lives -= 1
                self.hud()
                if self.lives < 0:
                    self.game_over()
                    return

    def new_game(self):
        """What the ST's title and '1' give after THE END: everything
        starts again ($25406), the lands open, the journal empty."""
        self.vars = [0] * 256
        self.visits, self.completed = {}, {}
        self.hub_leaves = 0
        self.pal_mods, self.item_strs = {}, {}
        self.invuln = self.frozen = self.treasure_bonus = 0
        self.rating = T.HUD["start_rating"]
        self.rank = T.HUD["start_rank"]
        self.mult = T.HUD["ranks"][self.rank][2]
        self.score, self.lives, self.keys = 0, LIVES, 0
        self.end_script()
        self.load_level(0, 0, 5, 5)

    def game_over(self):
        self.lives = LIVES
        self.score = 0
        self.keys = 0
        self.rating = T.HUD["start_rating"]     # $297d6, a new game
        self.rank = T.HUD["start_rank"]
        self.mult = T.HUD["ranks"][self.rank][2]
        self.say("YOU HAVE DIED...THIS ADVENTURE IS OVER.")
        self.end_script()
        if self.level == FACTORY_LEVEL:
            self.edit_factory()     # a test run ends back in the editor
            return
        self.load_level(0, 0, 5, 5)

    def hunt(self, m):
        """$29d86: standing on a cell of the bandit's trail, a hunter
        takes the next step of it; off the trail it is an ordinary
        monster."""
        cell = (m.ux // 4, m.uy // 4)
        t = self.trail
        for i in range(len(t) - 2, -1, -1):
            if t[i] == cell:
                nx, ny = t[i + 1]
                dx, dy = nx - cell[0], ny - cell[1]
                m.dir = 0 if dy < 0 else 2 if dy > 0 else 1 if dx > 0 else 3
                return True
        return False

    def remove(self, m):
        self.actors.remove(m)
        m.sprite.hidden = True
        self.free.append(m.sprite)

    def frame_of(self, m):
        t = T.TYPES[m.kind]
        row = T.ANIMS[t[2]][(m.dir & 3) * 8:(m.dir & 3) * 8 + 8]
        f = row[m.e & 7]
        if f == 255:
            f = row[0]
        return t[0] + f

    # --- drawing ------------------------------------------------------------

    def follow(self, force=False):
        if self.level == END_LEVEL:
            self.camx, self.camy = END_CAM
            return
        mx = self.L.W * 4 - self.vw
        my = self.L.H * 4 - self.vh
        cx, cy = self.camx, self.camy
        if force:
            cx = self.ux - VIEW // 2
            cy = self.uy - VIEW // 2
        if self.ux - cx < MARGIN:
            cx = self.ux - MARGIN
        if self.ux + 4 - cx > VIEW - MARGIN:
            cx = self.ux + 4 - VIEW + MARGIN
        if self.uy - cy < MARGIN:
            cy = self.uy - MARGIN
        if self.uy + 4 - cy > VIEW - MARGIN:
            cy = self.uy + 4 - VIEW + MARGIN
        self.camx = max(0, min(mx, cx))
        self.camy = max(0, min(my, cy))

    def place(self, s, ux, uy):
        x = (ux - self.camx) * UNIT
        y = (uy - self.camy) * UNIT
        if -CELL < x < self.vw * UNIT and -CELL < y < self.vh * UNIT:
            s.x_pos, s.y_pos = x, y
            return True
        return False

    def lend_patches(self):
        x0, y0 = self.camx // 4, self.camy // 4
        x1, y1 = (self.camx + self.vw) // 4, (self.camy + self.vh) // 4
        for cell in list(self.patches):
            x, y = cell
            if not (x0 <= x <= x1 and y0 <= y <= y1):
                s = self.patches.pop(cell)
                s.hidden = True
                self.patch_free.append(s)
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                if (x, y) not in self.changed:
                    continue
                s = self.patches.get((x, y))
                if s is None:
                    if not self.patch_free:
                        continue
                    s = self.patch_free.pop()
                    s.set_src(*src(self.grid[y][x]))
                    self.patches[(x, y)] = s
                s.hidden = not self.place(s, x * 4, y * 4)

    def lend_items(self):
        x0, y0 = self.camx // 4, self.camy // 4
        x1, y1 = (self.camx + self.vw) // 4, (self.camy + self.vh) // 4
        for cell in list(self.item_sprites):
            x, y = cell
            if not (x0 <= x <= x1 and y0 <= y <= y1):
                s = self.item_sprites.pop(cell)
                s.hidden = True
                self.item_free.append(s)
        for cell, code in self.items.items():
            x, y = cell
            if not (x0 <= x <= x1 and y0 <= y <= y1):
                continue
            s = self.item_sprites.get(cell)
            if s is None:
                if not self.item_free:
                    continue
                s = self.item_free.pop()
                s.set_image(self.item_imgs.get(cell, self.item_art))
                s.set_src(*src(code))
                self.item_sprites[cell] = s
            s.hidden = not self.place(s, x * 4, y * 4)

    def draw(self):
        vw, vh = self.vw * 4, self.vh * 4
        self.map.set_src(self.camx * 4, self.camy * 4, vw, vh)
        for m, img, row in self.cyc:
            m.set_src(self.camx * 4, self.camy * 4, vw, vh)
        self.lend_patches()
        self.lend_items()
        for s, gx, gy in self.gates:
            s.hidden = not self.place(s, gx, gy)
        if self.level == 0:
            x, y = FACTORY_CELL
            self.factory_gate.hidden = not self.place(self.factory_gate,
                                                      x * 4, y * 4)
        for m in self.actors:
            m.sprite.set_src(*src(self.frame_of(m)))
            m.sprite.hidden = not self.place(m.sprite, m.ux, m.uy)
        for s, ux, uy, d, life, step in self.shots:
            if life:
                s.set_src(*src(SHOT_FRAME + d * 2 + (step & 1)))
            s.hidden = not (life and self.place(s, ux, uy))
        pos = (self.ux // 4, self.uy // 4)
        if pos != self.shown_pos:
            self.shown_pos = pos
            self.pos_label.set_text("AT %d,%d" % pos)
        steps = WALK[self.dir]
        # WELKIN ISLAND is ice: $27d98 holds the walk frame at 0 on level
        # 14, so the bandit keeps his standing pose and GLIDES from cell to
        # cell -- the only thing the ST does differently there; his steps
        # and speed are every other land's
        k = 0 if self.level == 14 else self.step % len(steps)
        self.bandit.set_src(*src(steps[k]))
        self.place(self.bandit, self.ux, self.uy)

    def standing(self):
        """$26dc2, every tick: aligned on a script cell runs it, then not
        again for 45 ticks while he stays; moving or stepping off resets
        that."""
        if self.ux % 4 or self.uy % 4:
            self.trig_cool = 0
            return
        what = self.cells.get((self.ux // 4, self.uy // 4))
        if not what or what[0] != "script":
            self.trig_cool = 0
            return
        if self.trig_cool == 0:
            self.trig_cool = TRIGGER_WAIT
            self.run_script(what[1])

    def tick(self):
        self.tick_n += 1
        if self.over_at and self.tick_n >= self.over_at:
            if self.level == END_LEVEL:
                self.new_game()             # the ST goes to its title
            else:
                self.game_over()
            return
        if self.cyc:
            self.cyc_phase = (self.cyc_phase + 1) % 12   # $24c66, 2 a step
            self.retint()
        if self.trig_cool:
            self.trig_cool -= 1
        if self.invuln:
            self.invuln -= 1
        self.power_tick()
        level = self.level
        if self.L.SCRIPTS:
            self.tick_script()
        if self.script or self.level != level:
            return
        self.walk()
        if self.level != level:
            return                  # walked through an exit
        self.remember()
        if level not in (0, 5, 17):
            self.rate()
        self.hud()
        self.standing()
        if self.script or self.level != level:
            return                  # reading, or a script moved him on
        self.gun()
        self.spawn()
        self.monsters()

    def frame(self):
        if self.dbg_open:
            surfer.keys()
            return True
        if self.factory:
            if not self.factory.frame():
                if self.factory.done == "play":
                    self.play_factory()
                else:
                    self.close_factory()
            return True
        if self.script:
            # a script is running: the game is paused under its screen
            if self.waiting and self.waiting[0] == "input":
                if self.typed is None:
                    self.typed = ""
                    self.type_at = (self.text.x, self.text.y)
                    self.echo()
                self.typing()
            return True
        for k in surfer.keys():     # the game steers by the pad; drop these
            if k[0] == surfer.KEY_ESC and self.level == FACTORY_LEVEL:
                self.edit_factory()
                return True
        now = self.ui.now()
        if self.next_tick == 0.0:
            self.next_tick = now
        n = 0
        while (now >= self.next_tick and n < 4 and not self.script
               and not self.factory):
            self.tick()
            self.next_tick += TICK
            n += 1
        if now > self.next_tick + 0.5:
            self.next_tick = now             # a stall is not owed steps
        if n:
            self.follow()
            self.draw()
        return True

    typed = None
    type_at = (0, 0)


_SPRITES = []            # sprites.bin once: 316 frames x 256 indices


class LiveSprites:
    """THE END's sprite atlas, painted from sprites.bin in the palette of
    the moment. Its script steps the palette a few ticks apart through a
    sunset, and a baked atlas per step would be 3 MB each, so the frames
    this level can show -- the bandit's, his shots', and every kind its
    script spawns -- are painted into one atlas (the baked layout, 20
    frames a row at the art's scale) and painted again in place when the
    palette moves. ARGB bytes are probed off a pixel rather than assumed."""

    def __init__(self, L, words):
        if not _SPRITES:
            _SPRITES.append(art.load("sprites.bin"))
        self.data = _SPRITES[0]
        n = len(self.data) // 256
        self.img = surfer.image_new(20 * CELL, (n + 19) // 20 * CELL, True)
        self.mv = memoryview(self.img)
        frames = set(range(18)) | set(range(SHOT_FRAME, SHOT_FRAME + 8))
        for k in script_kinds(L):
            t = T.TYPES[k]
            frames.update(t[0] + f for f in T.ANIMS[t[2]] if f != 255)
        self.frames = sorted(f for f in frames if f < n)
        self.px = {}
        self.paint(words)

    def argb(self, c):
        b = self.px.get(c)
        if b is None:
            one = surfer.image_new(1, 1, True)
            one.fill(c, 0, 0, 1, 1)
            b = self.px[c] = bytes(memoryview(one)[:4]) * S
            one.destroy()
        return b

    def paint(self, words):
        pal = [self.argb(st_rgb(v)) for v in words] + [bytes(4 * S)] * 240
        clear = bytes(4 * S)
        st, d, mv = self.img.stride, self.data, self.mv
        for f in self.frames:
            x0 = (f % 20) * CELL * 4
            o = (f // 20) * CELL * st + x0
            b = f * 256
            for y in range(16):
                row = b"".join(clear if c == 255 else pal[c]
                               for c in d[b + y * 16:b + y * 16 + 16])
                for _ in range(S):
                    mv[o:o + CELL * 4] = row
                    o += st
        self.img.flush()


def script_kinds(L):
    """Every actor kind a level's scripts spawn (ops $22..$25)."""
    code, pc, out = L.SCRIPTS, 0, set()
    while pc < len(code):
        op = code[pc]
        n = T.OP_LEN[op] if op < len(T.OP_LEN) else -1
        if n < 0 or op in (0x00, 0x01, 0x03, 0x0C):
            break                    # text: THE END's script has none
        if 0x22 <= op <= 0x25 and code[pc + 1] < len(T.TYPES):
            out.add(code[pc + 1])
        pc += 1 + n
    return out


def pad20(b):
    """An item string's 20 bytes (MicroPython's bytes has no ljust)."""
    b = bytes(b[:20])
    return b + bytes(20 - len(b))


def level_module(n, v):
    """levelN_vV, with GRID and SCRIPTS read from the .bin beside it
    (export.level_bin): W*H grid bytes, then the scripts."""
    L = __import__("level%d_v%d" % (n, v))
    if not hasattr(L, "GRID"):
        data = art.load("level%d_v%d.bin" % (n, v))
        L.GRID = tuple(data[y * L.W:(y + 1) * L.W] for y in range(L.H))
        L.SCRIPTS = data[L.W * L.H:]
    return L


def pal_word(v):
    """A palette word as the VBL reads it ($2855a): negative is cycle row
    -n, kept whole; anything else is an ST colour. level.pal_word."""
    return v & 0xFFFF if v & 0x8000 else v & 0x777


def signed16(v):
    return v - 0x10000 if v & 0x8000 else v


if __name__ == "__main__":
    surfer.init(W, ui.H)
Timebandit().present()
if __name__ == "__main__":
    ui.run_standalone()
