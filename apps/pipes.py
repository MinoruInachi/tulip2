# Pipes — Pipe Dream (Pipe Mania), the one where the water is coming.
#
# A queue of pipe pieces on the left, a board on the right, and a green
# source that starts pouring when the countdown runs out. DRAG the next
# piece from the queue onto a cell (or just tap the cell — the next
# piece is always the one that plays). Keep the water flowing: every
# piece it crosses scores, a cross used both ways scores extra, and the
# level is won if the flow went the distance before it spilled.
#
# The art is Kenney's Puzzle Pack 2 pipes (CC0), which is a Pipe Dream
# set down to having every shape in an EMPTY and a water-FILLED state —
# baked by tools/gen_pipes.py into ONE atlas (solitaire's rule: a piece
# is a sprite whose src rect picks its cell). The pack has no one-ended
# source piece, so the generator composes the four green stubs itself.
import random

import surfer

import synth
import ui

from pipes_assets import (ATLAS, CELL, PAD, SPR, SHAPE_COL, ROW_EMPTY,
                          ROW_FILL, ROW_START, START_COL, PART, PART2)

W, H = ui.W, ui.APP_H

FONT_SMALL, FONT_MID, FONT_BIG = ui.FONT_SMALL, ui.FONT_MID, ui.FONT_BIG

N, E, S, W_ = 1, 2, 4, 8
DIRS = (N, E, S, W_)
DX = {N: 0, E: 1, S: 0, W_: -1}
DY = {N: -1, E: 0, S: 1, W_: 0}
OPP = {N: S, S: N, E: W_, W_: E}
AX_H, AX_V = 1, 2                     # a cross's two channels


def axis(d):
    return AX_H if d in (E, W_) else AX_V


CROSS = N | E | S | W_
# what the queue deals: the four elbows, the two straights twice (a
# straight is half as useful as an elbow, being one orientation of two),
# and the cross once
BAG = (N | E, E | S, S | W_, N | W_, N | S, N | S, E | W_, E | W_, CROSS)

QUEUE_LEN = 5
BLOCK = "block"                       # a cell nothing can be built on

# colours: the house grey around a darker board, water blue for accents
BG = surfer.rgb(70, 96, 110)
PANEL = surfer.rgb(54, 76, 88)
BOARD = surfer.rgb(38, 54, 64)
GRID = surfer.rgb(58, 80, 94)
INK = surfer.rgb(230, 238, 242)
DIM = surfer.rgb(150, 176, 190)
GOLD = surfer.rgb(255, 214, 120)
WATER = surfer.rgb(41, 173, 255)
OKC = surfer.rgb(90, 200, 120)        # drop here: yes
BADC = surfer.rgb(220, 90, 80)        # drop here: no
BLOCK_C = surfer.rgb(28, 38, 46)
BLOCK_E = surfer.rgb(88, 108, 122)

# ---- layout, derived from the screen (a phone gets a narrower board,
# not a broken one). The queue column is on the left, the board takes
# the rest; sprites overhang their cell by PAD on every side, which is
# the couplings reaching into the neighbour — that is what makes two
# placed pieces read as joined.
TOPBAR = 46
SIDE_X = 10
SIDE_W = CELL + 22
BX0 = SIDE_X + SIDE_W + 10
COLS = max(3, min(10, (W - BX0 - 10) // CELL))
ROWS = max(3, min(7, (H - TOPBAR - 8) // CELL))
BW, BH = COLS * CELL, ROWS * CELL
BX = BX0 + (W - BX0 - 10 - BW) // 2
BY = TOPBAR + (H - TOPBAR - 8 - BH) // 2
Q_X = SIDE_X + (SIDE_W - CELL) // 2
Q_PITCH = CELL + 10
Q_Y0 = BY + BH - CELL                 # slot 0 = NEXT, at the bottom
TAP_SLOP = 8

METER_N = 16                          # countdown blocks over the board

MAX_LEVEL_BLOCKS = 6
RAZE_S = 1.8                          # how long replacing a pipe costs
CROSS_BONUS = 100                     # the water looping over itself

_games = [0]                          # monotonic seed term (rally's rule)

# The whole game at module scope, so the REPL can poke at it and a
# headless test can drive the rules without a finger.
game = {
    "grid": [],                       # ROWS x COLS of None | BLOCK | piece
    "queue": [],
    "score": 0, "level": 1, "dist": 0, "goal": 0,
    "phase": "over",                  # count | flow | over
    "won": False,
    "cur": None,                      # (r, c) the water is inside
    "enter": None,                    # which side it came in through
    "t_flow": 0.0, "t_seg": 0.0, "seg_s": 1.0, "fast": False,
    "start": None,                    # (r, c, emit dir)
    "raze": None,                     # a replace in progress: nothing
                                      # else may be placed until it lands
}

_view = {"app": None}


def piece(mask):
    return {"mask": mask, "fill": 0, "start": 0}


def exit_dir(cell, enter):
    """Where water leaving this cell goes, given the side it came in."""
    if cell["mask"] == CROSS:
        return OPP[enter]
    return cell["mask"] & ~enter


def accepts(cell, enter):
    """Can water flow INTO this cell through side `enter`?"""
    if cell is None or cell is BLOCK:
        return False
    if cell["start"]:
        return False                  # the source only emits
    if not (cell["mask"] & enter):
        return False
    if cell["mask"] == CROSS:
        return not (cell["fill"] & axis(enter))
    return cell["fill"] == 0


class Pipes(ui.App):
    def build(self):
        root = self.ui
        g = game
        root.add(surfer.rect(0, 0, W, H, BG))

        img = surfer.image(ATLAS)

        # ---- the board: one well, thin grid lines, the pieces on top
        root.add(surfer.rect(BX - 4, BY - 4, BW + 8, BH + 8, PANEL))
        root.add(surfer.rect(BX, BY, BW, BH, BOARD))
        for c in range(COLS + 1):
            root.add(surfer.rect(BX + c * CELL, BY, 1, BH, GRID))
        for r in range(ROWS + 1):
            root.add(surfer.rect(BX, BY + r * CELL, BW, 1, GRID))

        # blocked cells: a pool, positioned per level (a rect cannot be
        # resized, but it moves fine)
        blocks = []
        for _ in range(MAX_LEVEL_BLOCKS):
            e = surfer.rect(0, 0, CELL - 8, CELL - 8, BLOCK_E)
            f = surfer.rect(0, 0, CELL - 12, CELL - 12, BLOCK_C)
            e.hidden = f.hidden = True
            root.add(e)
            root.add(f)
            blocks.append((e, f))

        # where a dragged piece would land: a square under the pipes,
        # green for a legal drop and red for a refused one
        hover = surfer.rect(0, 0, CELL, CELL, OKC)
        hover.hidden = True
        root.add(hover)

        # ---- one sprite per cell, made lazily and reused; the src rect
        # is the whole state a piece has on screen
        sprites = {}

        def cell_sprite(r, c):
            s = sprites.get((r, c))
            if s is None:
                s = surfer.sprite(img, BX + c * CELL - PAD,
                                  BY + r * CELL - PAD)
                sprites[(r, c)] = s
                root.add(s)
            return s

        def sync_cell(r, c):
            cell = g["grid"][r][c]
            if cell is None or cell is BLOCK:
                s = sprites.get((r, c))
                if s:
                    s.hidden = True
                return
            s = cell_sprite(r, c)
            if cell["start"]:
                s.set_src(START_COL[cell["start"]] * SPR, ROW_START * SPR,
                          SPR, SPR)
            else:
                row = ROW_FILL if cell["fill"] else ROW_EMPTY
                s.set_src(SHAPE_COL[cell["mask"]] * SPR, row * SPR, SPR, SPR)
            s.hidden = False

        def sync_board():
            for r in range(ROWS):
                for c in range(COLS):
                    sync_cell(r, c)

        # ---- the queue: five slots up the left edge, NEXT at the
        # bottom in a gold frame — the piece a tap or a drag plays
        q_sprites = []
        for i in range(QUEUE_LEN):
            y = Q_Y0 - i * Q_PITCH
            frame_c = GOLD if i == 0 else PANEL
            root.add(surfer.rect(Q_X - 4, y - 4, CELL + 8, CELL + 8, frame_c))
            root.add(surfer.rect(Q_X - 1, y - 1, CELL + 2, CELL + 2, BOARD))
            s = surfer.sprite(img, Q_X - PAD, y - PAD)
            root.add(s)
            q_sprites.append(s)
        nxt = surfer.label("next", 0, Q_Y0 + CELL + 8, GOLD, FONT_SMALL)
        nxt.x_pos = Q_X + (CELL - nxt.w) // 2
        root.add(nxt)

        def sync_queue():
            for i, s in enumerate(q_sprites):
                s.set_src(SHAPE_COL[g["queue"][i]] * SPR, ROW_EMPTY * SPR,
                          SPR, SPR)

        # ---- chrome: title, the running numbers, the two buttons, and
        # a countdown meter along the board's top edge
        root.add(surfer.label("Pipes", 16, 10, INK, FONT_BIG))
        # a phone-width screen has no room for the mid face between the
        # title and the buttons; the small one fits everywhere it must
        narrow = W < 720
        status = surfer.label("", 108, 22 if narrow else 18, DIM,
                              FONT_SMALL if narrow else FONT_MID)
        root.add(status)
        fast_b = surfer.button(W - 200, 8, 78, 28, "fast >>")
        new_b = surfer.button(W - 112, 8, 96, 28, "new game")
        root.add(fast_b)
        root.add(new_b)

        meter = []
        mw = BW // METER_N - 2
        for i in range(METER_N):
            m = surfer.rect(BX + i * (BW // METER_N) + 1, BY - 4 - 6,
                            mw, 6, WATER)
            m.hidden = True
            root.add(m)
            meter.append(m)

        def show_status():
            status.set_text("score %d   level %d   pipe %d/%d"
                            % (g["score"], g["level"], g["dist"], g["goal"]))

        # ---- the water head: the pack's own blue particle, riding the
        # flow so you can see where the water is between fills
        head = surfer.sprite(img, 0, 0)
        head.set_src(PART[0], PART[1], PART[2], PART[3])
        head.hidden = True
        root.add(head)

        # ---- the burst a razed piece goes up in, grown by frame()
        expl = surfer.sprite(img, 0, 0)
        expl.set_src(PART2[0], PART2[1], PART2[2], PART2[3])
        expl.hidden = True
        root.add(expl)

        # ---- the drag ghost: the next piece, under the finger
        drag_spr = surfer.sprite(img, 0, 0)
        drag_spr.set_src(0, 0, SPR, SPR)
        drag_spr.hidden = True
        root.add(drag_spr)

        # ---- banner
        banner_bg = surfer.rect(W // 2 - 250, H // 2 - 56, 500, 96, PANEL)
        banner = surfer.label("", 0, H // 2 - 40, GOLD, FONT_BIG)
        banner2 = surfer.label("", 0, H // 2 + 2, DIM, FONT_SMALL)
        banner_bg.hidden = banner.hidden = banner2.hidden = True
        root.add(banner_bg)
        root.add(banner)
        root.add(banner2)

        # ---- TULIP WORLD's shared table: best score by name
        me = ui.world_user()
        world = {"scores": {}}

        def got_world(value, err):
            world["scores"] = value if isinstance(value, dict) else {}

        self.ui.kv_get("high_scores", done=got_world)

        def record_score():
            if me and g["score"] > world["scores"].get(me, 0):
                world["scores"][me] = g["score"]
                self.ui.kv_set("high_scores", world["scores"],
                               done=lambda err: None)

        def world_line():
            b = sorted(world["scores"].items(), key=lambda kv: -kv[1])[:3]
            if not b:
                return ""
            return "world best:  " + "   ".join("%s %d" % (n, s)
                                                for n, s in b)

        def show_banner(text, sub):
            banner.set_text(text)
            banner.x_pos = W // 2 - banner.w // 2
            banner2.set_text(sub)
            banner2.x_pos = W // 2 - banner2.w // 2
            for n in (banner_bg, banner, banner2):
                n.detach()             # over everything, whatever came later
                root.add(n)
                n.hidden = False

        def hide_banner():
            banner_bg.hidden = banner.hidden = banner2.hidden = True

        # ---- sounds. Noises, not music: they stop when you switch away
        # and the oscs go back on quit.
        amy = synth.amy
        snd = synth.Group("pipes")
        # oneshot: every send here is a strike, and a remembered strike
        # is one phantom blip on unmute
        sfx = snd.Oscs(2, oneshot=True)

        def clunk(freq=1400, vol=0.3, ms=50):
            sfx.send(0, wave=amy.NOISE, freq=freq, vel=vol,
                     filter_type=amy.FILTER_LPF, filter_freq=freq * 2,
                     resonance=1.6, bp0="0,1,%d,0,10,0" % ms)

        SCALE = (0, 2, 4, 7, 9)        # the fill blips walk a pentatonic

        def blip(step, vol=0.4):
            note = 57 + 12 * ((step // 5) % 2) + SCALE[step % 5]
            sfx.send(1, wave=amy.TRIANGLE, note=note, vel=vol,
                     bp0="0,1,160,0,10,0")

        def loop_snd():
            # the happy one: a quick major chime, nothing like the
            # pentatonic fill blips — the cross paying out both ways
            t = synth.soon()
            for i, nn in enumerate((79, 83, 86, 91)):
                sfx.send(1, wave=amy.SINE, note=nn, vel=0.5,
                         bp0="0,1,260,0,10,0",
                         ticks=t + synth.ms_ticks(i * 60))

        def boom():
            # the slow rumble of a piece being razed, as long as the wait
            sfx.send(0, wave=amy.NOISE, freq=180, vel=0.55,
                     filter_type=amy.FILTER_LPF, filter_freq=800,
                     resonance=2.0, bp0="0,1,%d,0,10,0" % int(RAZE_S * 900))

        def fanfare(won):
            t = synth.soon()
            notes = (69, 73, 76, 81) if won else (52, 45, 40)
            for i, nn in enumerate(notes):
                sfx.send(1, wave=amy.TRIANGLE, note=nn, vel=0.5,
                         bp0="0,1,220,0,10,0",
                         ticks=t + synth.ms_ticks(i * 110))

        # -------------------------------------------------------- rules
        def new_piece():
            return random.choice(BAG)

        def seg_time():
            return 0.1 if g["fast"] else max(1.1, 4.0 - 0.24 * (g["level"] - 1))

        def start_level():
            random.seed((synth.ticks_ms() ^ (synth.seq_tick() << 7)
                         ^ (_games[0] * 40503)) & 0x3FFFFFFF)
            g["grid"] = [[None] * COLS for _ in range(ROWS)]
            g["dist"] = 0
            g["goal"] = 10 + 2 * (g["level"] - 1)
            g["fast"] = False
            g["phase"] = "count"
            g["won"] = False
            g["raze"] = None
            expl.hidden = True
            hide_banner()

            # the source: anywhere it can emit into the board
            while True:
                r = random.randrange(ROWS)
                c = random.randrange(COLS)
                dirs = [d for d in DIRS
                        if 0 <= r + DY[d] < ROWS and 0 <= c + DX[d] < COLS]
                if dirs:
                    d = random.choice(dirs)
                    break
            g["start"] = (r, c, d)
            cell = piece(0)
            cell["start"] = d
            g["grid"][r][c] = cell
            g["cur"] = (r, c)
            g["enter"] = None
            # the head waits at the source's mouth through the countdown
            # (blinking, frame()'s job) — the cap says which end is
            # closed, this says which way the water will pour
            head.x_pos = (BX + c * CELL + CELL // 2
                          + DX[d] * CELL // 2 - PART[2] // 2)
            head.y_pos = (BY + r * CELL + CELL // 2
                          + DY[d] * CELL // 2 - PART[3] // 2)
            head.detach()
            root.add(head)
            head.hidden = False

            # blocked cells, from level 2 — never on the source or the
            # cell it pours straight into
            keep = {(r, c), (r + DY[d], c + DX[d])}
            want = min(MAX_LEVEL_BLOCKS, g["level"] - 1)
            placed = 0
            for e, f in blocks:
                e.hidden = f.hidden = True
            tries = 0
            while placed < want and tries < 200:
                tries += 1
                br = random.randrange(ROWS)
                bc = random.randrange(COLS)
                if (br, bc) in keep or g["grid"][br][bc] is not None:
                    continue
                g["grid"][br][bc] = BLOCK
                e, f = blocks[placed]
                e.x_pos, e.y_pos = BX + bc * CELL + 4, BY + br * CELL + 4
                f.x_pos, f.y_pos = BX + bc * CELL + 6, BY + br * CELL + 6
                e.hidden = f.hidden = False
                placed += 1

            g["queue"] = [new_piece() for _ in range(QUEUE_LEN)]
            g["count_s"] = max(9.0, 21.0 - 1.5 * g["level"])
            g["t_flow"] = self.ui.now() + g["count_s"]
            for m in meter:
                m.hidden = False
            sync_board()
            sync_queue()
            show_status()

        def new_game():
            _games[0] += 1
            g["score"] = 0
            g["level"] = 1
            start_level()

        def start_flow():
            g["phase"] = "flow"
            g["t_seg"] = self.ui.now() + seg_time()
            for m in meter:
                m.hidden = True
            head.detach()              # the head rides over every piece
            root.add(head)
            head.hidden = False
            clunk(500, 0.35, 180)      # the pump kicks on

        def spill():
            g["phase"] = "over"
            g["won"] = g["dist"] >= g["goal"]
            fanfare(g["won"])
            if g["won"]:
                show_banner("Level %d clear!  score %d" % (g["level"],
                                                           g["score"]),
                            "tap for level %d" % (g["level"] + 1))
            else:
                record_score()
                sub = world_line()
                show_banner("The water spilled!  score %d" % g["score"],
                            (sub + "   —   tap to play again") if sub
                            else "tap to play again")

        def complete_segment():
            r, c = g["cur"]
            cell = g["grid"][r][c]
            if cell["start"]:
                out = cell["start"]
            else:
                out = exit_dir(cell, g["enter"])
                looped = False
                if cell["mask"] == CROSS:
                    cell["fill"] |= axis(g["enter"])
                    if cell["fill"] == (AX_H | AX_V):
                        g["score"] += CROSS_BONUS   # looped over itself
                        looped = True
                else:
                    cell["fill"] = cell["mask"]
                g["dist"] += 1
                g["score"] += 75 if g["fast"] else 50
                if looped:
                    loop_snd()
                else:
                    blip(g["dist"])
                sync_cell(r, c)
            show_status()

            nr, nc = r + DY[out], c + DX[out]
            if (not (0 <= nr < ROWS and 0 <= nc < COLS)
                    or not accepts(g["grid"][nr][nc], OPP[out])):
                # park the head where the water pours out
                head.x_pos = (BX + c * CELL + CELL // 2
                              + DX[out] * CELL // 2 - PART[2] // 2)
                head.y_pos = (BY + r * CELL + CELL // 2
                              + DY[out] * CELL // 2 - PART[3] // 2)
                spill()
                return
            g["cur"] = (nr, nc)
            g["enter"] = OPP[out]
            g["t_seg"] += seg_time()

        def cell_at(x, y):
            if BX <= x < BX + BW and BY <= y < BY + BH:
                return (y - BY) // CELL, (x - BX) // CELL
            return None

        def can_place(rc):
            if rc is None or g["phase"] not in ("count", "flow"):
                return False
            if g["raze"]:
                return False           # the explosion holds the table
            r, c = rc
            cell = g["grid"][r][c]
            if cell is BLOCK:
                return False
            if cell is None:
                return True
            if cell["start"] or cell["fill"]:
                return False
            if g["phase"] == "flow" and (r, c) == g["cur"]:
                return False           # the water is already in it
            return True

        def place(rc):
            if not can_place(rc):
                clunk(300, 0.25, 120)  # a refusal you can hear
                return
            r, c = rc
            if g["grid"][r][c] is not None:
                # a standing pipe is RAZED first: it blows up slowly,
                # nothing can be placed while it burns, and mid-burn the
                # cell is no pipe at all — water arriving there spills,
                # which is the risk replacing was always meant to carry
                g["score"] = max(0, g["score"] - 50)
                g["raze"] = {"rc": rc, "t": self.ui.now() + RAZE_S,
                             "mask": g["queue"].pop(0)}
                g["queue"].append(new_piece())
                g["grid"][r][c] = None
                sync_cell(r, c)
                sync_queue()
                show_status()
                expl.x_pos = BX + c * CELL + (CELL - PART2[2]) // 2
                expl.y_pos = BY + r * CELL + (CELL - PART2[3]) // 2
                expl.scale = 0.5
                expl.detach()
                root.add(expl)
                expl.hidden = False
                boom()
                return
            g["grid"][r][c] = piece(g["queue"].pop(0))
            g["queue"].append(new_piece())
            sync_cell(r, c)
            sync_queue()
            show_status()
            head.detach()      # a fresh sprite must not cover the head
            root.add(head)
            clunk(2000, 0.3, 45)

        # ------------------------------------------------------ buttons
        def on_new(_v=None):
            new_game()
        new_b.callback = on_new

        def on_fast(_v=None):
            if g["phase"] == "count":
                g["t_flow"] = self.ui.now()
                g["fast"] = True
            elif g["phase"] == "flow" and not g["fast"]:
                g["fast"] = True
                g["t_seg"] = min(g["t_seg"], self.ui.now() + 0.1)
        fast_b.callback = on_fast

        # -------------------------------------------------------- input
        # ONE handler on the app's own group, solitaire's shape: the
        # group is the ancestor of every sprite, the buttons keep their
        # own handlers and are found first on the way up.
        drag = {"on": False, "moved": False, "cell": None, "ox": 0, "oy": 0}

        def in_next_slot(x, y):
            return (SIDE_X <= x < SIDE_X + SIDE_W
                    and Q_Y0 - 10 <= y < Q_Y0 + CELL + 24)

        def touch(phase, x, y):
            if phase == surfer.TOUCH_DOWN:
                if g["phase"] == "over":
                    if g["won"]:
                        g["level"] += 1
                        start_level()
                    else:
                        new_game()
                    return
                drag["on"] = drag["moved"] = False
                drag["cell"] = None
                drag["ox"], drag["oy"] = x, y
                if in_next_slot(x, y) and g["phase"] in ("count", "flow"):
                    drag["on"] = True
                    drag_spr.set_src(SHAPE_COL[g["queue"][0]] * SPR,
                                     ROW_EMPTY * SPR, SPR, SPR)
                    drag_spr.x_pos = x - SPR // 2
                    drag_spr.y_pos = y - SPR // 2
                    drag_spr.detach()
                    root.add(drag_spr)
                    drag_spr.hidden = False
                else:
                    drag["cell"] = cell_at(x, y)
            elif phase == surfer.TOUCH_MOVE:
                if not drag["on"]:
                    return
                if not drag["moved"]:
                    dx, dy = x - drag["ox"], y - drag["oy"]
                    if dx * dx + dy * dy < TAP_SLOP * TAP_SLOP:
                        return
                    drag["moved"] = True
                drag_spr.x_pos = x - SPR // 2
                drag_spr.y_pos = y - SPR // 2
                rc = cell_at(x, y)
                if rc is None:
                    hover.hidden = True
                else:
                    hover.set_color(OKC if can_place(rc) else BADC)
                    hover.x_pos = BX + rc[1] * CELL
                    hover.y_pos = BY + rc[0] * CELL
                    hover.hidden = False
            else:                      # UP
                if drag["on"]:
                    drag_spr.hidden = True
                    hover.hidden = True
                    if drag["moved"]:
                        rc = cell_at(x, y)
                        if rc is not None:
                            place(rc)
                elif drag["cell"] is not None:
                    # a tap on a cell plays the next piece there
                    if cell_at(x, y) == drag["cell"]:
                        place(drag["cell"])
                drag["on"] = False
                drag["cell"] = None

        root.group.on_touch = touch

        # kept on self for frame(); everything else lives in the closures
        self.snd = snd
        self.meter = meter
        self.head = head
        self.expl = expl
        self.sync_cell = sync_cell
        self.clunk = clunk
        self.start_flow = start_flow
        self.complete_segment = complete_segment
        self.seg_time = seg_time
        _view["app"] = self
        _view["place"] = place
        _view["start_level"] = start_level
        new_game()

    def frame(self):
        g = game
        now = self.ui.now()
        if g["raze"] and g["phase"] in ("count", "flow"):
            rz = g["raze"]
            r, c = rz["rc"]
            if now >= rz["t"]:         # the smoke clears: the piece lands
                g["grid"][r][c] = piece(rz["mask"])
                g["raze"] = None
                self.expl.hidden = True
                self.sync_cell(r, c)
                self.clunk(2000, 0.3, 45)
            else:
                q = 1.0 - (rz["t"] - now) / RAZE_S
                sc = 0.5 + q * 1.3 + (0.12 if int(now * 12) % 2 else 0.0)
                self.expl.scale = sc
                self.expl.x_pos = (BX + c * CELL + CELL // 2
                                   - int(PART2[2] * sc) // 2)
                self.expl.y_pos = (BY + r * CELL + CELL // 2
                                   - int(PART2[3] * sc) // 2)
        if g["phase"] == "count":
            left = g["t_flow"] - now
            lit = 0 if left <= 0 else min(
                METER_N, int(left * METER_N / g["count_s"]) + 1)
            for i, m in enumerate(self.meter):
                m.hidden = i >= lit
            self.head.hidden = int(now * 3) % 2 == 0   # waiting: blink
            if left <= 0:
                self.start_flow()
        if g["phase"] == "flow":
            # a stalled frame owes at most a few segments, never a burst
            burst = 0
            while g["phase"] == "flow" and now >= g["t_seg"] and burst < 4:
                self.complete_segment()
                burst += 1
            if g["phase"] == "flow":
                self._move_head(now)
        return True

    def _move_head(self, now):
        g = game
        r, c = g["cur"]
        seg = self.seg_time()
        p = 1.0 - (g["t_seg"] - now) / seg
        p = 0.0 if p < 0 else (1.0 if p > 1 else p)
        cx = BX + c * CELL + CELL // 2
        cy = BY + r * CELL + CELL // 2
        cell = g["grid"][r][c]
        if cell["start"] or g["enter"] is None:
            ax, ay = cx, cy
            out = cell["start"]
        else:
            ax = cx + DX[g["enter"]] * CELL // 2
            ay = cy + DY[g["enter"]] * CELL // 2
            out = exit_dir(cell, g["enter"])
        bx = cx + DX[out] * CELL // 2
        by = cy + DY[out] * CELL // 2
        if p < 0.5:
            t = p * 2
            hx, hy = ax + (cx - ax) * t, ay + (cy - ay) * t
        else:
            t = (p - 0.5) * 2
            hx, hy = cx + (bx - cx) * t, cy + (by - cy) * t
        self.head.x_pos = int(hx) - PART[2] // 2
        self.head.y_pos = int(hy) - PART[3] // 2

    # ------------------------------------------------------------ hooks
    def deactivate(self):
        self.snd.mute()                # noises, not music: they stop

    def activate(self):
        self.snd.unmute()

    def closing(self):
        self.snd.release()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Pipes().present()
if __name__ == "__main__":
    ui.run_standalone()
