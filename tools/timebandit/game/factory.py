"""BANDIT STUDIO -- a land of your own, built from Time Bandit's pieces.

(The code still calls it the factory: the module, the classes and the
saved data's `factory` key, which renaming would strand.)

Not part of the 1985 game: a gate the port adds to the Timegates. The
playfield takes the view's place and starts as empty space; the panel
on the right lists the tiles, enemies and items of whichever land is
chosen, in that land's own palette, and a piece is dragged from the
list onto the map.

On the map: a tap stamps the piece selected in the list (tap an entry
to select it, tap it again to let go); a tap on a placed tile turns it a
quarter turn clockwise (with nothing selected, or that same tile);
dragging a placed piece moves it,
and dragging it off the map removes it; dragging empty space, the
arrows or the d-pad scroll. SAVE & EXIT (or Esc) keeps it for the next
visit, in the app's own saved data beside the journal. PLAY saves too,
and hands the map to the game with the bandit in the middle of the view
(`level()`); the game's FACTORY button, or Esc, comes back here.

A tap ASKS and frame() acts: dropping, moving and removing make and
destroy nodes, and a touch handler runs inside the dispatch that is
walking them.
"""
import surfer
import ui
import art
import tbdata as T

MAP_W, MAP_H = 64, 64    # cells: the size of the game's biggest lands
PITCH = 56               # a list entry: a 52 px plate on this pitch
PLATE = 52
TAP = 6                  # px: less than surfer's 8, or a scroll is a tap
PAN_STEP = 4             # 1x pixels a frame under the d-pad

BG = surfer.rgb(0, 0, 0)
PAGE = surfer.rgb(32, 32, 52)
DIM = surfer.rgb(18, 18, 30)
CELL_BG = surfer.rgb(12, 12, 20)
SEL = surfer.rgb(255, 219, 0)
TEXT = surfer.rgb(146, 146, 182)
WHITE = surfer.rgb(219, 219, 219)
YELLOW = surfer.rgb(255, 219, 0)
CYAN = surfer.rgb(73, 219, 219)

TITLE = "BANDIT STUDIO"
TITLE_LAND = 4           # MAJOR HAZARD: the title is in its land's font
TITLE_INK = (surfer.rgb(255, 219, 0), surfer.rgb(219, 109, 0))  # layers

TABS = ("TILES", "ENEMIES", "ITEMS")
KINDS = ("t", "e", "i")      # what a tab's entries are

_LANDS = {}                  # level -> what the list shows of it
_STARS = []                  # the empty cells' patterns


def land(M, n):
    """Level n's pieces: every tile its map uses, the monster kinds it
    places or spawns, and its items -- keys, locks, treasure, then the
    overlays it carries. Read once a session, from variant 0."""
    info = _LANDS.get(n)
    if info is not None:
        return info
    L = M.level_module(n, 0)
    sfx, words = L.PAL_STATES[0]
    tiles = set()
    for row in L.GRID:
        tiles.update(row)
    kinds = []
    for k in (list(L.MONSTERS) + [m[2] for m in L.MOVERS]
              + [a[2] for a in L.ACTORS]):
        if M.MONSTER_KIND <= k < len(T.TYPES) and k not in kinds:
            kinds.append(k)
    items = [M.KEY, M.LOCK] + list(range(M.TREASURE, M.TREASURE + 4))
    for code in sorted(set(o[2] for o in L.OVERLAYS)):
        if code not in items:
            items.append(code)
    key = "_p%d%s_x%d.png" % (L.PALETTE, sfx, M.S)
    info = {"name": L.NAME, "words": words,
            "codes": (sorted(tiles), kinds, items),
            "art": ("tiles" + key, "sprites" + key, "items" + key),
            "px": None, "rows": {}}
    _LANDS[n] = info
    return info


def kind_frame(k):
    """A monster kind's first frame facing down (Timebandit.frame_of)."""
    t = T.TYPES[k]
    f = T.ANIMS[t[2]][16]
    return t[0] + (0 if f == 255 else f)


def stars():
    """Seventeen 16x16 cells of space, as 1x RGB565 rows: sixteen with a
    star or two in different places (fewer and the sky lines up in
    columns), the last empty. Drawn by the game's own generator, so the sky
    is the same every visit."""
    if _STARS:
        return _STARS
    cols = [surfer.rgb(*c) for c in ((219, 219, 219), (146, 146, 182),
                                     (109, 146, 219), (255, 219, 146))]
    x = 0x12B9B09F
    for v in range(17):
        cell = [bytearray(32) for _ in range(16)]
        for s in range(0 if v == 16 else 1 + (v % 3 == 0)):
            x = (x * 125) & 0xFFFFFFFF
            r = x >> 3
            px, py, c = r % 14 + 1, (r >> 4) % 14 + 1, cols[(r >> 8) & 3]
            dots = [(px, py)]
            if v % 7 == 0:               # the bright ones have arms
                dots += [(px - 1, py), (px + 1, py), (px, py - 1),
                         (px, py + 1)]
            for dx, dy in dots:
                cell[dy][dx * 2] = c & 0xFF
                cell[dy][dx * 2 + 1] = c >> 8
        _STARS.append([bytes(r) for r in cell])
    return _STARS


def title_image(text, k):
    """text in MAJOR HAZARD's font, at k screen pixels an ST pixel (the
    panel's HS, so it is the size of a level name there): an 8x10 glyph
    of two layers, the main one in TITLE_INK[0] and the second in
    TITLE_INK[1], on BG."""
    data = T.FONTS[T.LAND_FONTS.get(TITLE_LAND, 4)]
    img = surfer.image_new(8 * k * len(text), 10 * k)
    img.fill(BG, 0, 0, 8 * k * len(text), 10 * k)
    for n, ch in enumerate(text.encode()):
        i = (ch - 0x20) * 20
        if not 0 <= i < len(data):
            continue
        for row in range(10):
            a, b = data[i + 2 * row], data[i + 2 * row + 1]
            for col in range(8):
                bit = 0x80 >> col
                if a & bit or b & bit:
                    img.fill(TITLE_INK[0 if a & bit else 1],
                             (n * 8 + col) * k, row * k, k, k)
    return img


class Level:
    """A level module's shape, for level()."""


class Factory:
    last = None

    def __init__(self, game, M):
        Factory.last = self
        self.g, self.M = game, M
        self.S = M.S
        self.vx, self.vy, self.view = game.vx, game.vy, M.VIEW_PX
        self.vw = self.view // self.S      # the window, in 1x pixels
        d = game.ui.load_data({}).get("factory") or {}
        self.tiles = {}
        for rec in d.get("tiles", ()):   # [x, y, tile, land(, turns)]
            self.tiles[(rec[0], rec[1])] = (rec[2], rec[3],
                                            rec[4] if len(rec) > 4 else 0)
        self.land_n = d.get("land", 1)
        self.camx, self.camy = d.get("cam", ((MAP_W * 16 - self.vw) // 2,
                                             (MAP_H * 16 - self.vw) // 2))
        self.todo = []
        self.sel = None              # (kind, code, land) of the selected entry
        self.sel_plate = None
        self.pdown = None            # a touch that began on a list entry
        self.fdown = None            # ...or on the map
        self.mode = None             # 'drag' 'carry' 'pan'
        self.done = False
        self.pad_armed = False       # the d-pad that walked him in is
                                     # still held: it pans once let go

        W, H = M.W, M.H
        self.root = surfer.group(0, 0)
        self.root.set_clip(W, H)
        self.root.on_touch = lambda ph, x, y: None   # nothing reaches the game
        self.root.add(surfer.rect(0, 0, W, H, BG))

        # the playfield: the map (1x, scaled like the game's), then items,
        # then enemies, clipped to the view
        self.field = surfer.group(self.vx, self.vy)
        self.field.set_clip(self.view, self.view)
        self.field.on_touch = self.field_touch
        self.map_img = self.build_map()
        self.mv = memoryview(self.map_img)
        self.map = surfer.sprite(self.map_img, 0, 0)
        self.map.scale = self.S
        self.field.add(self.map)
        self.item_g = surfer.group(0, 0)
        self.enemy_g = surfer.group(0, 0)
        self.field.add(self.item_g)
        self.field.add(self.enemy_g)
        self.root.add(self.field)
        self.things = []             # [x, y, kind, code, land, sprite]
        for x, y, k, code, n in d.get("things", ()):
            self.add_thing(k, code, n, x, y)

        self.build_panel(game.px, W)
        self.ghost = surfer.sprite(art.image(land(M, self.land_n)["art"][0]),
                                   0, 0)
        self.ghost.hidden = True
        self.root.add(self.ghost)
        game.ui.add(self.root)
        self.scroll()

    # --- the panel -------------------------------------------------------

    def build_panel(self, px, W):
        pw = W - px - 16
        self.pw = pw
        y = self.vy
        self.title = title_image(TITLE, self.M.HS)
        self.root.add(surfer.sprite(self.title, px, y))
        y += max(44, self.title.h + 14)
        self.root.add(surfer.label("LAND", px, y + 8, TEXT, ui.FONT_SMALL))
        self.lands = [p[1] for p in self.M.PORTED]
        self.land_dd = surfer.dropdown(px + 56, y, pw - 56,
                                       [p[0] for p in self.M.PORTED])
        if self.land_n in self.lands:
            self.land_dd.value = self.lands.index(self.land_n)
        else:
            self.land_n = self.lands[0]
        self.shown_land = self.land_dd.value
        y += 48
        foot = self.vy + self.view - 40
        th = foot - 34 - y
        self.tabs = surfer.tabs(px, y, pw, th, TABS, 40, PAGE, DIM,
                                TEXT, WHITE)
        self.page_h = th - 40
        self.page_origin = (px, y + 40)
        self.svs = [None] * len(TABS)
        self.entries = [[] for _ in TABS]    # (what, x, y) on screen, for tests
        for i in range(len(TABS)):
            self.tabs.page(i).add(surfer.rect(0, 0, pw, self.page_h, PAGE))
        self.root.add(self.tabs)
        self.fill_lists()
        # after the tabs, so the dropdown's list opens over them
        self.root.add(self.land_dd)

        save = surfer.button(px, foot, 170, 40, "SAVE & EXIT")
        save.callback = lambda _v: self.todo.append(("exit",))
        self.root.add(save)
        play = surfer.button(px + 184, foot, 110, 40, "PLAY")
        play.callback = lambda _v: self.todo.append(("play",))
        self.root.add(play)
        self.hint = surfer.label("", px, foot - 26, TEXT, ui.FONT_SMALL)
        self.root.add(self.hint)
        self.hint_text = None
        self.say("drag a piece onto the map")

    def say(self, text):
        if text != self.hint_text:
            self.hint_text = text
            self.hint.set_text(text)

    def fill_lists(self):
        """The three lists for the chosen land. Called from frame(): the
        old lists' nodes are destroyed."""
        n = self.land_n
        info = land(self.M, n)
        cols = (self.pw - 8) // PITCH
        ox, oy = self.page_origin
        self.plates = {}
        for i, kind in enumerate(KINDS):
            if self.svs[i] is not None:
                self.svs[i].destroy()
            sv = surfer.scrollview(4, 4, self.pw - 8, self.page_h - 8)
            self.svs[i] = sv
            ents = self.entries[i] = []
            img = art.image(info["art"][i])
            for j, code in enumerate(info["codes"][i]):
                x, y = (j % cols) * PITCH, (j // cols) * PITCH
                what = (kind, code, n)
                g = surfer.group(x, y)
                g.set_clip(PLATE, PLATE)
                plate = surfer.rect(0, 0, PLATE, PLATE,
                                    SEL if what == self.sel else CELL_BG)
                g.add(plate)
                s = surfer.sprite(img, 2, 2)
                s.set_src(*self.M.src(kind_frame(code) if kind == "e"
                                      else code))
                g.add(s)
                g.on_touch = self.entry_touch(what, plate)
                sv.add(g)
                self.plates[what] = plate
                ents.append((what, ox + 4 + x + PLATE // 2,
                             oy + 4 + y + PLATE // 2))
            self.tabs.page(i).add(sv)
        self.sel_plate = self.plates.get(self.sel)

    def entry_touch(self, what, plate):
        def h(ph, x, y):
            if ph == surfer.TOUCH_DOWN:
                self.pdown = (x, y)
                self.mode = None
            elif self.pdown is None:
                return
            elif ph == surfer.TOUCH_MOVE:
                x0, y0 = self.pdown
                if self.mode is None and abs(x - x0) > 8:
                    self.mode = "drag"
                    self.show_ghost(what)
                if self.mode == "drag":
                    self.move_ghost(x, y)
            elif ph == surfer.TOUCH_UP:
                x0, y0 = self.pdown
                if self.mode == "drag":
                    self.ghost.hidden = True
                    self.todo.append(("put", what, x, y))
                elif (x - x0) ** 2 + (y - y0) ** 2 < TAP * TAP:
                    self.select(None if what == self.sel else what, plate)
                self.pdown = self.mode = None
        return h

    def select(self, what, plate):
        if self.sel_plate is not None:
            self.sel_plate.set_color(CELL_BG)
        self.sel, self.sel_plate = what, plate
        if plate is not None:
            plate.set_color(SEL)
        self.say("tap the map to place it" if what else
                 "drag a piece onto the map")

    # --- art -------------------------------------------------------------

    def art_of(self, kind, code, n):
        """(image, src) of a piece, from its land's atlas."""
        info = land(self.M, n)
        img = art.image(info["art"][KINDS.index(kind)])
        return img, self.M.src(kind_frame(code) if kind == "e" else code)

    def show_ghost(self, what, turns=0):
        img, src = self.art_of(*what)
        self.ghost.set_image(img)
        self.ghost.set_src(*src)
        self.ghost.rot = 90 * turns
        self.ghost.hidden = False

    def move_ghost(self, x, y):
        c = 8 * self.S
        self.ghost.x_pos, self.ghost.y_pos = x - c, y - c

    # --- the map ---------------------------------------------------------

    def tile_rows(self, t, n, turns=0):
        """Tile t in land n's palette: 16 rows of 1x RGB565 bytes, built
        from tiles.bin the way the game builds its maps, turned `turns`
        quarter turns clockwise."""
        info = land(self.M, n)
        if turns:
            key = (t, turns)
            rows = info["rows"].get(key)
            if rows is None:
                rows = self.tile_rows(t, n, turns - 1)
                # clockwise: new (x, y) is old (y, 15 - x)
                rows = info["rows"][key] = [
                    b"".join(rows[15 - x][y * 2:y * 2 + 2]
                             for x in range(16)) for y in range(16)]
            return rows
        rows = info["rows"].get(t)
        if rows is None:
            px = info["px"]
            if px is None:
                px = info["px"] = [bytes((c & 0xFF, c >> 8)) for c in
                                   (self.M.st_rgb(v) for v in info["words"])]
            TI = self.M.tile_indices()
            b = t * 256
            rows = info["rows"][t] = [b"".join(px[c] for c in
                                               TI[b + y * 16:b + y * 16 + 16])
                                      for y in range(16)]
        return rows

    def cell_rows(self, cx, cy):
        placed = self.tiles.get((cx, cy))
        if placed is not None:
            return self.tile_rows(*placed)
        h = (cx * 374761393 + cy * 668265263) & 0xFFFFFFFF
        h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
        h ^= h >> 16
        return stars()[h % 16 if (h & 0x300) == 0x300 else 16]

    def build_map(self):
        w = MAP_W * 16
        img = surfer.image_new(w, MAP_H * 16)
        mv, st = memoryview(img), img.stride
        o = 0
        for cy in range(MAP_H):
            cells = [self.cell_rows(cx, cy) for cx in range(MAP_W)]
            for r in range(16):
                mv[o:o + w * 2] = b"".join(c[r] for c in cells)
                o += st
        img.flush()
        return img

    def paint(self, cx, cy):
        rows, st = self.cell_rows(cx, cy), self.map_img.stride
        o = cy * 16 * st + cx * 32
        for r in rows:
            self.mv[o:o + 32] = r
            o += st
        self.map_img.flush()
        self.map.damage()

    def add_thing(self, kind, code, n, x, y):
        if kind == "i":              # one item a cell, as the game has it
            for t in self.things:
                if t[2] == "i" and t[0] == x and t[1] == y:
                    self.remove_thing(t)
                    break
        img, src = self.art_of(kind, code, n)
        s = surfer.sprite(img, 0, 0)
        s.set_src(*src)
        (self.enemy_g if kind == "e" else self.item_g).add(s)
        t = [x, y, kind, code, n, s]
        self.things.append(t)
        self.place(t)
        return t

    def remove_thing(self, t):
        self.things.remove(t)
        t[5].destroy()

    def place(self, t):
        s, c = t[5], 16 * self.S
        x = (t[0] * 16 - self.camx) * self.S
        y = (t[1] * 16 - self.camy) * self.S
        vis = -c < x < self.view and -c < y < self.view
        if vis:
            s.x_pos, s.y_pos = x, y
        s.hidden = not vis

    def scroll(self):
        self.camx = max(0, min(MAP_W * 16 - self.vw, self.camx))
        self.camy = max(0, min(MAP_H * 16 - self.vw, self.camy))
        self.map.set_src(self.camx, self.camy, self.vw, self.vw)
        for t in self.things:
            self.place(t)

    def cell_at(self, x, y):
        """The map cell under screen (x, y), or None off the playfield."""
        fx, fy = x - self.vx, y - self.vy
        if not (0 <= fx < self.view and 0 <= fy < self.view):
            return None
        return ((fx // self.S + self.camx) // 16,
                (fy // self.S + self.camy) // 16)

    def at(self, cell):
        """What a touch on this cell picks up: the top enemy, else the
        item, else the tile."""
        for kind in ("e", "i"):
            for t in reversed(self.things):
                if t[2] == kind and (t[0], t[1]) == cell:
                    return ("thing", t)
        if cell in self.tiles:
            return ("tile", cell)
        return None

    def field_touch(self, ph, x, y):
        if ph == surfer.TOUCH_DOWN:
            cell = self.cell_at(x, y)
            self.fdown = (x, y, cell, cell and self.at(cell),
                          self.camx, self.camy)
            self.mode = None
            return
        if self.fdown is None:
            return
        x0, y0, cell, grab, cx0, cy0 = self.fdown
        if ph == surfer.TOUCH_MOVE:
            if self.mode is None and (x - x0) ** 2 + (y - y0) ** 2 > TAP * TAP:
                if grab:
                    self.mode = "carry"
                    if grab[0] == "thing":
                        t = grab[1]
                        what = (t[2], t[3], t[4])
                        t[5].hidden = True
                        self.show_ghost(what)
                    else:
                        t, n, r = self.tiles[grab[1]]
                        self.show_ghost(("t", t, n), r)
                else:
                    self.mode = "pan"
            if self.mode == "carry":
                self.move_ghost(x, y)
            elif self.mode == "pan":
                self.camx = cx0 - (x - x0) // self.S
                self.camy = cy0 - (y - y0) // self.S
                self.scroll()
        elif ph == surfer.TOUCH_UP:
            if self.mode == "carry":
                self.ghost.hidden = True
                self.todo.append(("move", grab, x, y))
            elif self.mode is None and cell:
                placed = self.tiles.get(cell)
                if placed and (not self.sel or self.sel == ("t",) + placed[:2]):
                    self.todo.append(("turn", cell))
                elif self.sel:
                    self.todo.append(("stamp", self.sel, cell))
            self.fdown = self.mode = None

    def put(self, what, cell):
        kind, code, n = what
        x, y = cell
        if kind == "t":
            placed = self.tiles.get(cell)
            if placed is None or placed[:2] != (code, n):
                self.tiles[cell] = (code, n, 0)
                self.paint(x, y)
        else:
            self.add_thing(kind, code, n, x, y)

    def act(self, job):
        op = job[0]
        if op in ("exit", "play"):
            self.save()
            self.done = op
        elif op == "put":
            cell = self.cell_at(job[2], job[3])
            if cell:
                self.put(job[1], cell)
        elif op == "stamp":
            self.put(job[1], job[2])
        elif op == "turn":
            placed = self.tiles.get(job[1])
            if placed is not None:
                t, n, r = placed
                self.tiles[job[1]] = (t, n, (r + 1) % 4)
                self.paint(*job[1])
        elif op == "move":
            (what, ref), cell = job[1], self.cell_at(job[2], job[3])
            if what == "thing":
                if ref not in self.things:
                    return
                if cell is None:
                    self.remove_thing(ref)
                elif ref[2] == "i":
                    self.remove_thing(ref)
                    self.add_thing("i", ref[3], ref[4], cell[0], cell[1])
                else:
                    ref[0], ref[1] = cell
                    self.place(ref)
            elif ref in self.tiles:
                placed = self.tiles.pop(ref)
                self.paint(*ref)
                if cell is not None:
                    self.tiles[cell] = placed
                    self.paint(*cell)

    # --- the host's calls --------------------------------------------------

    def frame(self):
        """Once a frame while the factory is up; False when it is done."""
        for k in surfer.keys():
            if k[0] == surfer.KEY_ESC:
                self.todo.append(("exit",))
        jobs, self.todo = self.todo, []
        for job in jobs:
            self.act(job)
        if self.done:
            return False
        if self.land_dd.value != self.shown_land:
            self.shown_land = self.land_dd.value
            self.land_n = self.lands[self.shown_land]
            self.select(None, None)
            self.fill_lists()
        p = surfer.pad(0)
        dx = (PAN_STEP if p.right else 0) - (PAN_STEP if p.left else 0)
        dy = (PAN_STEP if p.down else 0) - (PAN_STEP if p.up else 0)
        if not self.pad_armed:
            self.pad_armed = not (dx or dy)
            return True
        if (dx or dy) and self.mode != "pan":
            self.camx += dx
            self.camy += dy
            self.scroll()
        return True

    def level(self):
        """This map as a level the game's load_level takes: the fields
        it reads off a level module, with nothing scripted, nowhere to
        exit to and nothing spawning. Empty space is floor -- the stars
        are walked on. The map picture is this one's, drawn fresh (the
        game owns and frees it), so every tile keeps its own land's
        colours; enemies and items carry their land's atlas the same way
        (ACTOR_ART, ITEM_ART). The bandit, his shots and anything a shot
        changes are drawn in the chosen land's palette. START is the
        cell in the middle of the view."""
        M, src = self.M, self.M.level_module(self.land_n, 0)
        L = Level()
        L.NAME, L.LABEL, L.W, L.H = TITLE, "", MAP_W, MAP_H
        L.FACTORY, L.MIRROR_X, L.MIRROR_Y = True, False, False
        L.PALETTE, L.PALETTE_WORDS = src.PALETTE, list(src.PALETTE_WORDS)
        L.PAL_STATES = src.PAL_STATES[:1]
        grid = [bytearray(bytes((M.FLOOR,)) * MAP_W) for _ in range(MAP_H)]
        for (x, y), (t, n, r) in self.tiles.items():
            grid[y][x] = t
        L.GRID = tuple(bytes(r) for r in grid)
        L.ACTORS, L.ACTOR_ART, L.OVERLAYS, L.ITEM_ART = [], [], [], {}
        for x, y, kind, code, n, s in self.things:
            img = art.image(land(M, n)["art"][KINDS.index(kind)])
            if kind == "e":
                L.ACTORS.append((x, y, code, 0))
                L.ACTOR_ART.append(img)
            else:
                L.OVERLAYS.append((x, y, code))
                L.ITEM_ART[(x, y)] = img
        for name in ("FLAGS", "TELEPORTS", "EXIT_CELLS", "EXITS", "KEYS",
                     "LOCKS", "TREASURES", "MOVERS", "SPAWNS", "MONSTERS",
                     "SCRIPT_OFFS", "LEVEL_NAMES"):
            setattr(L, name, [])
        L.SCRIPTS = b""
        L.MAP = self.build_map()
        c = self.vw // 2
        L.START = ((self.camx + c) // 16, (self.camy + c) // 16)
        return L

    def save(self):
        d = self.g.ui.load_data({})
        d["factory"] = {
            "land": self.land_n, "cam": [self.camx, self.camy],
            "tiles": [[x, y, t, n, r]
                      for (x, y), (t, n, r) in self.tiles.items()],
            "things": [t[:5] for t in self.things]}
        self.g.ui.save_data(d)

    def destroy(self):
        """Sprites first, then the image they drew: a sprite left on a
        destroyed image draws freed memory."""
        self.root.destroy()
        self.mv = None
        self.map_img.destroy()
        self.title.destroy()
        if Factory.last is self:
            Factory.last = None
