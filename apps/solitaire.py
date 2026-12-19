# Solitaire — Klondike, the one everyone means.
#
# Deal 28 cards into seven columns, build the four foundations up from
# the aces, build the columns down in alternating colours, and turn the
# stock over as often as you like.
#
# The 52 faces are Kenney's Boardgame Pack (CC0), baked by
# tools/gen_cards.py into ONE atlas: a card is a sprite whose src rect
# picks its cell, so the whole deck is a single image and a single
# decode, and moving a card is a node reparent rather than any drawing.
#
# Drag a card (or a run) where it should go, or just TAP it and it will
# fly to a foundation if it can. Tap the stock to deal, and again when it
# is empty to turn the waste back over.
import random

import surfer

import synth
import ui

from card_assets import ATLAS, CARD_W, CARD_H

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H
# a length from the 1024x546 layout, on this screen. The cards are one
# baked atlas and keep their size; the table spreads and centres instead
F = ui.fit

FONT_SMALL, FONT_MID, FONT_BIG = ui.FONT_SMALL, ui.FONT_MID, ui.FONT_BIG

_deals = [0]    # monotonic; the one seed term no stopped clock can freeze

FELT = surfer.rgb(24, 104, 62)         # the green table
FELT_D = surfer.rgb(18, 84, 50)
SLOT = surfer.rgb(16, 78, 47)          # an empty pile: a shade darker
SLOT_E = surfer.rgb(52, 140, 92)       # ...inside a lighter outline
INK = surfer.rgb(236, 240, 236)
DIM = surfer.rgb(150, 190, 165)
GOLD = surfer.rgb(255, 214, 120)

GAP = F(22)
STEP = CARD_W + GAP                    # column pitch
LEFT = (W - (7 * CARD_W + 6 * GAP)) // 2
TOP = F(44)                            # clear of tulip's chrome
TABLEAU_Y = TOP + CARD_H + F(20)
FAN_DOWN, FAN_UP = F(12), F(24)        # preferred fan; squeezed if needed
WASTE_STEP = F(20)                     # the waste's packet, fanned across
BOTTOM = F(566)                        # keep clear of the launcher button
TAP_SLOP = 8                           # px of wobble a tap is allowed

RED = (1, 2)                           # diamonds and hearts, by atlas row
N_CARDS = 52

# pile ids: the game is all "move n cards from pile a to pile b", so every
# pile has one number and the rules are lookups rather than special cases
P_STOCK, P_WASTE = 0, 1
P_FOUND = 2                            # 2..5
P_TAB = 6                              # 6..12


# The whole game, at module scope so `import solitaire; solitaire.piles`
# works from the REPL and a headless test can check the rules without
# going anywhere near a pixel.
piles = [[] for _ in range(13)]        # stock, waste, 4 foundations, 7 columns
down = [0] * 7                         # face-down count per tableau column
undo = []                              # (n_cards, src, dst, flipped, fan)
stats = {"moves": 0, "deals": 0, "draw": 3, "won": False, "game": "klondike",
         "fan": 0}

# THE WASTE FANS THE PACKET, NOT THE LAST THREE CARDS. `fan` is how many
# of the waste's top cards came off the stock in the most recent deal and
# are still there: a deal of three fans three, playing one of them fans
# two, and a two-card packet at the end of a pass fans TWO. It used to fan
# `col[-3:]` whatever had happened, which is a screen that lies about the
# one thing a draw-3 player is counting — where the packets fall. A short
# packet drew as three with a card from the previous packet fanned beside
# it, playing the top of a fan spread the two under it out with a third,
# and draw-1 fanned three as well. Reported as "I have played fifty games
# and won two" by somebody who could not say what was wrong, and then as
# "you should end up with just two cards before you cycle" — which the
# deal did, and the screen never showed. Windows Solitaire shows the
# current packet and collapses it as it is played, and so does this now.

# GOLF, the other game these same piles can play:
#
#   35 cards dealt face up into seven columns of five, the other 17 the
#   stock. One foundation, started by turning the top of the stock. Any
#   card at the FOOT of a column goes on the foundation if it is one rank
#   above or below what is showing — suit is irrelevant, which is what
#   makes it fast — and when nothing will go, you turn another stock card.
#   Clear all 35 to win; run out of stock first and you have lost.
#
#   No wrapping: an ace only plays on a two, a king only on a queen. (The
#   wrapping variant is a different game with a different name.) And no
#   draw-3 either — the stock turns one at a time — which is why that
#   button disappears in golf rather than sitting there doing nothing.
GOLF_COLS, GOLF_ROWS = 7, 5


def golf():
    return stats["game"] == "golf"


def waste_fan():
    """How many waste cards are fanned: the current packet, at least one
    card while there is one (the packet played out shows what is under it,
    as a single). In golf the waste is the foundation and only its top
    matters."""
    n = len(piles[P_WASTE])
    if not n:
        return 0
    if golf():
        return 1
    return max(1, min(stats["fan"], n))


# The screen is derived state: the piles above are the game, and one
# function rebuilds the table from them. main() fills this in, so the
# REPL (and a headless test) can poke a board into `piles` and then
# `solitaire.redraw()` to see it.
_view = {"relayout": None}


def redraw():
    if _view["relayout"]:
        _view["relayout"]()


def suit_of(c):
    return c // 13


def rank_of(c):
    return c % 13                      # 0 = ace, 12 = king


def is_red(c):
    return suit_of(c) in RED


# ---- geometry: where a pile lives and how its fan is spaced. Pure
# functions of the state above, which is what lets the whole rule set be
# tested without a screen.
def pile_x(p):
    if p == P_STOCK:
        return LEFT
    if p == P_WASTE:
        return LEFT + STEP
    if p < P_TAB:
        return LEFT + (p - P_FOUND + 3) * STEP
    return LEFT + (p - P_TAB) * STEP


def pile_y(p):
    return TOP if p < P_TAB else TABLEAU_Y


def fan(p):
    """Vertical offsets for a tableau column, squeezed to fit. A long
    column is the normal case late in a game, and a fan that runs off the
    bottom of the table is worse than a tight one."""
    n = len(piles[p])
    if n < 2:
        return [0]
    d = down[p - P_TAB]
    want = [0]
    for i in range(1, n):
        want.append(want[-1] + (FAN_DOWN if i <= d else FAN_UP))
    room = BOTTOM - TABLEAU_Y - CARD_H
    if want[-1] > room:
        k = room / float(want[-1])
        want = [int(v * k) for v in want]
    return want


# ---------------------------------------------------------------- rules
def can_stack(card, onto):
    """Tableau: down in rank, alternating colour."""
    return (rank_of(onto) == rank_of(card) + 1
            and is_red(onto) != is_red(card))


def accepts(p, card, run=1):
    """Will pile p take this card (as the head of a run of `run`)?"""
    if golf():
        # one foundation (the waste), one card at a time, one rank apart
        if p != P_WASTE or run != 1 or not piles[P_WASTE]:
            return False
        d = rank_of(piles[P_WASTE][-1]) - rank_of(card)
        return d == 1 or d == -1
    if P_FOUND <= p < P_TAB:
        if run != 1:
            return False               # foundations take one at a time
        top = piles[p]
        if not top:
            return rank_of(card) == 0
        return (suit_of(top[-1]) == suit_of(card)
                and rank_of(top[-1]) + 1 == rank_of(card))
    if p >= P_TAB:
        col = piles[p]
        if not col:
            return rank_of(card) == 12          # only a king starts a column
        return can_stack(card, col[-1])
    return False


def face_up_at(p, i):
    if p >= P_TAB:
        return i >= down[p - P_TAB]
    return p != P_STOCK


def movable_run(p, i):
    """Can the cards from index i up be picked up as one? Only from a
    tableau, and only if they are already a legal sequence — a freshly
    dealt column is not, and Klondike does not let you cheat that."""
    col = piles[p]
    if golf():
        # only the foot of a column, and only ever one card
        return p >= P_TAB and i == len(col) - 1
    if p < P_TAB:
        return i == len(col) - 1 and p != P_STOCK
    if i < down[p - P_TAB]:
        return False
    for k in range(i, len(col) - 1):
        if not can_stack(col[k + 1], col[k]):
            return False
    return True


class Solitaire(ui.App):
    def build(self):
        root = self.ui
        table = surfer.rect(0, 0, W, H, FELT)
        root.add(table)

        deck_img = surfer.image(ATLAS)


        # ---- one sprite per card, made once and never destroyed. Moving a
        # card is set_pos + a reparent for the z-order.
        sprites = []
        for c in range(N_CARDS):
            s = surfer.sprite(deck_img, 0, 0)
            s.set_src(rank_of(c) * CARD_W, suit_of(c) * CARD_H, CARD_W, CARD_H)
            s.hidden = True
            sprites.append(s)

        def face(c, up):
            if up:
                sprites[c].set_src(rank_of(c) * CARD_W, suit_of(c) * CARD_H,
                                   CARD_W, CARD_H)
            else:
                sprites[c].set_src(0, 4 * CARD_H, CARD_W, CARD_H)

        # empty-pile markers, and the hot rects that make an empty pile
        # tappable at all (a pile with no cards has nothing to hit)
        slots = []
        slot_edges = []
        for p in range(P_TAB + 7):
            x, y = pile_x(p), pile_y(p)
            edge = surfer.rect(x, y, CARD_W, CARD_H, SLOT_E)      # outline...
            root.add(edge)
            r = surfer.rect(x + 2, y + 2, CARD_W - 4, CARD_H - 4, SLOT)
            root.add(r)                                           # ...and well
            # BOTH, because a slot is two rects and hiding only the well
            # leaves its outline sitting there — which is what golf's four
            # unused foundations looked like
            slots.append(r)
            slot_edges.append(edge)
        for c in range(N_CARDS):
            root.add(sprites[c])

        # ---- chrome
        title = surfer.label("Solitaire", LEFT, F(12), INK, FONT_BIG)
        root.add(title)
        # THE STATUS GOES AFTER THE TITLE AS DRAWN, and the buttons end
        # where the last column of cards ends, so the header lines up with
        # the table under it. Both used to be fixed x's laid out for 1024
        # -- buttons at 450..856 -- while the table centres on whatever
        # width it is given, so on a 1280-wide screen (the Tab5) the
        # status slid under the buttons and could not be read.
        status = surfer.label("", LEFT + title.w + F(16), F(20), DIM,
                              FONT_MID)
        root.add(status)
        # Each button is as wide as its longest legend plus a margin,
        # measured in the chrome face, rather than a fixed width: fixed
        # widths left the row 406 px long, and golf's status line (220 px
        # in ui16) then ran under it at both 1024 and 1280.
        meas = surfer.label("", 0, 0, INK, FONT_SMALL)

        def bw(text):
            meas.set_text(text)
            return meas.w + F(24)
        x = LEFT + 7 * CARD_W + 6 * GAP
        made = []
        # each legend here is the longest its button shows ("game: golf"
        # and "draw 1" are no wider)
        for text in ("draw 3", "game: klondike", "undo", "new game"):
            w = bw(text)
            x -= w
            made.append(surfer.button(x, F(8), w, F(26), text))
            x -= F(8)
        meas.destroy()
        draw_b, game_b, undo_b, new_b = made
        for b in (new_b, undo_b, game_b, draw_b):
            root.add(b)
        found_lbl = surfer.label("foundation", LEFT + STEP,
                                 TOP + CARD_H + F(4),
                                 DIM, FONT_SMALL)
        found_lbl.hidden = True
        root.add(found_lbl)
        banner_bg = surfer.rect(W // 2 - F(180), H // 2 - F(54), F(360),
                                F(76), FELT_D)
        banner_bg.hidden = True
        root.add(banner_bg)
        banner = surfer.label("", 0, 0, GOLD, FONT_BIG)
        banner.hidden = True
        root.add(banner)
        wins_lbl = surfer.label("", 0, 0, GOLD, FONT_SMALL)
        wins_lbl.hidden = True
        root.add(wins_lbl)

        # TULIP WORLD's shared table: key "high_scores", name -> number,
        # the machine-wide schema. A card game has no score, so the
        # number here is WINS — golf cleared or the klondike cascade;
        # the golf "Stuck" ending is a loss and counts nothing.
        me = ui.world_user()
        world = {"scores": {}}

        def got_world(value, err):
            world["scores"] = value if isinstance(value, dict) else {}

        self.ui.kv_get("high_scores", done=got_world)

        def show_wins():
            b = sorted(world["scores"].items(), key=lambda kv: -kv[1])[:3]
            if not b:
                return
            wins_lbl.set_text("world wins:  " + "   ".join(
                "%s %d" % (n, c) for n, c in b))
            wins_lbl.x_pos = W // 2 - wins_lbl.w // 2
            wins_lbl.y_pos = H // 2 + F(2)
            wins_lbl.hidden = False

        def record_win():
            if me:
                world["scores"][me] = world["scores"].get(me, 0) + 1
                self.ui.kv_set("high_scores", world["scores"],
                               done=lambda err: None)
            show_wins()

        # ---- a click when a card lands. Not a music app: it makes noises,
        # so it stops when you switch away and hands the osc back on quit.
        amy = synth.amy
        snd = synth.Group("solitaire")
        click_osc = snd.Oscs(1)

        def click(pitch=70, vol=0.25):
            click_osc.send(0, wave=amy.NOISE, freq=pitch * 40, vel=vol,
                           filter_type=amy.FILTER_LPF, filter_freq=pitch * 90,
                           resonance=1.4, bp0="0,1,%d,0,10,0" % 45)

        # ----------------------------------------------------------- layout
        def relayout():
            """Position every card and put the piles in paint order. Cheap
            enough to do whole rather than track deltas: 52 sprites, and only
            when something actually moved."""
            for p in range(P_TAB + 7):
                gone = golf() and P_FOUND <= p < P_TAB   # golf uses one pile
                slots[p].hidden = gone or (bool(piles[p]) and p != P_STOCK)
                slot_edges[p].hidden = gone or (bool(piles[p]) and p != P_STOCK)
            found_lbl.hidden = not golf()
            order = []
            for p in range(P_TAB + 7):
                x, y = pile_x(p), pile_y(p)
                col = piles[p]
                if p == P_STOCK:
                    for i, c in enumerate(col):
                        sprites[c].x_pos, sprites[c].y_pos = x, y
                        face(c, False)
                        order.append(c)
                elif p == P_WASTE:
                    # the last three sit fanned, the way a real deal of three
                    # leaves them, so you can see what you turned over. In
                    # golf this pile IS the foundation: only its top matters.
                    vis = col[-waste_fan():] if col else []
                    for i, c in enumerate(col):
                        sprites[c].hidden = c not in vis
                        if c in vis:
                            sprites[c].x_pos = x + vis.index(c) * WASTE_STEP
                            sprites[c].y_pos = y
                            face(c, True)
                            order.append(c)
                    continue
                elif p < P_TAB:
                    for c in col:
                        sprites[c].x_pos, sprites[c].y_pos = x, y
                        face(c, True)
                        order.append(c)
                else:
                    offs = fan(p)
                    d = down[p - P_TAB]
                    for i, c in enumerate(col):
                        sprites[c].x_pos = x
                        sprites[c].y_pos = y + offs[i]
                        face(c, i >= d)
                        order.append(c)
            for c in range(N_CARDS):
                sprites[c].hidden = True
            for c in order:
                sprites[c].hidden = False
                sprites[c].detach()
                root.add(sprites[c])       # re-add == to the front
            # the draw mode is on its own button; repeating it here only
            # made this line long enough to run under that button. Golf has no
            # passes — it has a stock that runs out, which is the thing you
            # actually watch.
            if golf():
                status.set_text("%d moves   %d in stock   %d left"
                                % (stats["moves"], len(piles[P_STOCK]),
                                   sum(len(piles[P_TAB + i]) for i in range(7))))
            else:
                status.set_text("%d moves   %d passes"
                                % (stats["moves"], stats["deals"]))

        def any_golf_move():
            return any(piles[p] and accepts(P_WASTE, piles[p][-1])
                       for p in range(P_TAB, P_TAB + 7))

        def check_win():
            if golf():
                cleared = not any(piles[P_TAB + i] for i in range(7))
                if not cleared:
                    # golf is the one that can be LOST: no stock left and
                    # nothing that will go on the foundation
                    if not piles[P_STOCK] and not any_golf_move():
                        stats["won"] = True     # over, either way: freeze it
                        banner.set_text("Stuck  -  %d left"
                                        % sum(len(piles[P_TAB + i])
                                              for i in range(7)))
                        banner.x_pos = W // 2 - F(110)
                        banner.y_pos = H // 2 - F(34)
                        banner_bg.hidden = False
                        banner.hidden = False
                        click(30, 0.3)
                    return
                stats["won"] = True
                record_win()
                banner.set_text("Round complete!  %d moves" % stats["moves"])
                banner.x_pos, banner.y_pos = W // 2 - F(160), H // 2 - F(34)
                banner_bg.hidden = False
                banner.hidden = False
                for i in range(4):
                    click(40 + i * 20, 0.4)
                return
            if all(len(piles[P_FOUND + i]) == 13 for i in range(4)):
                stats["won"] = True
                record_win()
                # ...and the cards come down off the foundations, which is
                # the only part of Windows Solitaire anybody remembers. The
                # banner waits until they have all gone (or until you tap).
                start_cascade()

        # --------------------------------------------------------- cascade
        #
        # Windows Solitaire's win: the foundations empty themselves down the
        # screen, a card at a time, each bouncing off the bottom and drifting
        # off one side. The original left a trail because it drew straight to
        # the screen and never repaired what it covered; a compositor repairs
        # by definition, so here the cards fly clean. That is the one thing
        # that cannot be reproduced without asking surfer to stop doing its
        # job, and it is not worth asking.
        #
        # A card is a SPRITE THAT ALREADY EXISTS: it comes off the pile and
        # gets moved, so there is nothing to build and nothing to free — the
        # deck is one atlas and these are the same 52 nodes as always.
        FLY_G = 1.15                   # gravity, px per frame per frame
        FLY_BOUNCE = 0.80              # what is left of the speed after a hit
        FLY_EVERY = 3                  # frames between launches
        FLY_VX = (-7, -5, -4, 4, 5, 7)

        def start_cascade():
            self.flying = True
            self.flyers = []
            self.fly_tick = 0
            self.fly_which = 0
            click(40, 0.4)

        def stop_cascade():
            """The banner, and everything still in the air put away. A tap
            does this, which is what the original does too."""
            self.flying = False
            for f in self.flyers:
                sprites[f[0]].hidden = True
            self.flyers = []
            banner.set_text("You win!  %d moves" % stats["moves"])
            banner.x_pos, banner.y_pos = W // 2 - F(120), H // 2 - F(34)
            banner_bg.hidden = False
            banner.hidden = False

        def launch():
            """Take the top card off the fullest foundation and throw it."""
            best, n = -1, 0
            for i in range(4):
                if len(piles[P_FOUND + i]) > n:
                    best, n = i, len(piles[P_FOUND + i])
            if best < 0:
                return False
            c = piles[P_FOUND + best].pop()
            x = pile_x(P_FOUND + best)
            # the deal's own seed stirs the clocks; this only needs variety,
            # and cycling the table is variety enough to look unplanned
            self.fly_which += 1
            vx = FLY_VX[self.fly_which % len(FLY_VX)]
            sp = sprites[c]
            sp.hidden = False
            sp.detach()
            root.add(sp)               # last added draws in front
            self.flyers.append([c, float(x), float(TOP), float(vx), -2.0])
            return True

        def cascade_frame():
            self.fly_tick += 1
            if self.fly_tick % FLY_EVERY == 0:
                launch()
            alive = []
            for f in self.flyers:
                c, x, y, vx, vy = f
                vy += FLY_G
                x += vx
                y += vy
                if y + CARD_H >= BOTTOM:
                    y = BOTTOM - CARD_H
                    vy = -vy * FLY_BOUNCE
                    if -vy < 2.0:
                        # a card that has bounced its energy away would sit
                        # on the floor for ever; one push keeps it hopping
                        # until its own sideways speed carries it off, which
                        # is how the cascade ENDS rather than piling up
                        vy = -6.0
                if x < -CARD_W or x > W:
                    sprites[c].hidden = True
                    continue
                sprites[c].x_pos = int(x)
                sprites[c].y_pos = int(y)
                f[1], f[2], f[3], f[4] = x, y, vx, vy
                alive.append(f)
            self.flyers = alive
            # done when the foundations are empty and the air is clear
            if not self.flyers and not any(piles[P_FOUND + i] for i in range(4)):
                stop_cascade()

        self.cascade_frame = cascade_frame

        # ------------------------------------------------------------ moves
        def do_move(src, dst, n=1, record=True):
            fan_was = stats["fan"]
            cards = piles[src][-n:]
            del piles[src][-n:]
            piles[dst].extend(cards)
            if src == P_WASTE and not golf():
                # the packet shrinks by the card played; played out, the
                # card under it shows as a single
                stats["fan"] = max(stats["fan"] - 1, 1)
            flipped = False
            if src >= P_TAB:
                d = down[src - P_TAB]
                if d and d == len(piles[src]):      # uncovered a face-down card
                    down[src - P_TAB] = d - 1
                    flipped = True
            if record:
                undo.append((n, src, dst, flipped, fan_was))
                stats["moves"] += 1
            relayout()
            click(64 if dst >= P_TAB else 90)
            check_win()

        def undo_move(_v=None):
            if not undo:
                return
            n, src, dst, flipped, fan_was = undo.pop()
            if flipped:
                down[src - P_TAB] += 1
            if src == P_STOCK and dst == P_WASTE:
                # A DEAL GOES BACK THE WAY IT CAME. The packet was reversed
                # on the way onto the waste, so it is reversed again on the
                # way back, or the stock's order is corrupted for the rest
                # of the game and redealing surfaces a DIFFERENT card. And
                # a recycle is the marker n == 0: the whole stock was the
                # waste, top for bottom — which the general case below
                # read as "move no cards" and undid nothing.
                if n == 0:
                    piles[P_WASTE].extend(reversed(piles[P_STOCK]))
                    del piles[P_STOCK][:]
                    stats["deals"] -= 1
                else:
                    cards = piles[P_WASTE][-n:]
                    del piles[P_WASTE][-n:]
                    piles[P_STOCK].extend(reversed(cards))
            else:
                cards = piles[dst][-n:]
                del piles[dst][-n:]
                piles[src].extend(cards)
            stats["fan"] = fan_was
            stats["moves"] += 1
            banner.hidden = banner_bg.hidden = True
            wins_lbl.hidden = True
            stats["won"] = False
            relayout()
            click(50)

        def deal(_v=None):
            if piles[P_STOCK]:
                # golf turns ONE, always: there is no draw-3 and no second
                # pass, so the stock is a countdown rather than a loop
                n = 1 if golf() else min(stats["draw"], len(piles[P_STOCK]))
                n = min(n, len(piles[P_STOCK]))
                cards = piles[P_STOCK][-n:]
                del piles[P_STOCK][-n:]
                cards.reverse()            # turned over as a packet
                piles[P_WASTE].extend(cards)
                undo.append((n, P_STOCK, P_WASTE, False, stats["fan"]))
                stats["fan"] = n           # this packet is what is fanned
                stats["moves"] += 1
                if golf():
                    relayout()
                    click(96, 0.2)
                    check_win()          # that may have been the last card
                    return
            elif piles[P_WASTE] and not golf():
                piles[P_STOCK].extend(reversed(piles[P_WASTE]))
                del piles[P_WASTE][:]
                # marker: a recycle. Undo reads n == 0 as "the whole pile"
                undo.append((0, P_STOCK, P_WASTE, False, stats["fan"]))
                stats["fan"] = 0
                stats["deals"] += 1
            relayout()
            click(96, 0.2)

        def to_foundation(p):
            """The tap shortcut: send this pile's top card home if it can go."""
            if not piles[p]:
                return False
            card = piles[p][-1]
            if golf():
                if p >= P_TAB and accepts(P_WASTE, card):
                    do_move(p, P_WASTE)
                    return True
                return False
            for f in range(P_FOUND, P_FOUND + 4):
                if accepts(f, card):
                    do_move(p, f)
                    return True
            return False

        # ---------------------------------------------------------- dealing
        def new_game(_v=None):
            # a deal during the win cascade: the flyers are cards this deck
            # is about to hand out again, so they stop being in the air
            # before anything is dealt into them
            self.flying = False
            del self.flyers[:]
            deck = list(range(N_CARDS))
            # MicroPython's random has no shuffle, so Fisher-Yates by hand.
            # The seed matters: a device with no clock boots at the same
            # moment every time, and dealing the same game twice would be a
            # memorable bug — so stir in AMY's running tick as well.
            #
            # Both clocks advance only as audio blocks render, so a deal
            # before the device makes sound reads 0 from each and is the
            # memorable bug. The deal counter is the term that always moves.
            _deals[0] += 1
            random.seed((synth.ticks_ms() ^ (synth.seq_tick() << 7) ^
                         (_deals[0] * 0x9E3779B1) ^ 0x5EED) & 0x7FFFFFFF)
            for i in range(N_CARDS - 1, 0, -1):
                j = random.randrange(i + 1)
                deck[i], deck[j] = deck[j], deck[i]
            for p in range(P_TAB + 7):
                del piles[p][:]
            if golf():
                # seven columns of five, ALL face up: nothing is hidden in
                # golf, which is why it plays in a couple of minutes
                for i in range(GOLF_COLS):
                    down[i] = 0
                    for _ in range(GOLF_ROWS):
                        piles[P_TAB + i].append(deck.pop())
                piles[P_STOCK].extend(deck)      # the other 17
                piles[P_WASTE].append(piles[P_STOCK].pop())   # start it off
            else:
                for i in range(7):
                    down[i] = i
                    for _ in range(i + 1):
                        piles[P_TAB + i].append(deck.pop())
                piles[P_STOCK].extend(deck)
            del undo[:]
            stats["moves"] = stats["deals"] = stats["fan"] = 0
            stats["won"] = False
            banner.hidden = banner_bg.hidden = True
            wins_lbl.hidden = True
            relayout()
            click(80, 0.3)

        def toggle_draw(_v=None):
            stats["draw"] = 1 if stats["draw"] == 3 else 3
            draw_b.label = "draw %d" % stats["draw"]
            relayout()

        def toggle_game(_v=None):
            stats["game"] = "golf" if stats["game"] == "klondike" else "klondike"
            game_b.label = "game: %s" % stats["game"]
            # golf turns one card at a time and has no second pass, so the
            # draw control is not "set to 1" — it does not exist
            draw_b.node.hidden = golf()
            new_game()
        game_b.callback = toggle_game

        new_b.callback = new_game
        undo_b.callback = undo_move
        draw_b.callback = toggle_draw

        # ------------------------------------------------------------ input
        # ONE handler, on the app's own GROUP, doing its own hit test.
        #
        # Two things forced this. A handler per card sprite — letting surfer's
        # dispatch be the hit test — cannot work, because picking a card up
        # has to raise it above the others, raising means detach + re-add, and
        # DETACHING THE CAPTURED NODE RELEASES THE CAPTURE: the drag died on
        # its first move. And the handler cannot go on the felt rect either,
        # because surfer hit-tests the TOPMOST node and then walks up its
        # ANCESTORS for a handler — a rect sitting behind the cards is a
        # sibling, not an ancestor, so it never hears a thing. The group is
        # the ancestor of every card, and the buttons keep their own handlers,
        # which are found first on the way up.
        drag = {"cards": [], "src": None, "dx": 0, "dy": 0, "ox": 0, "oy": 0,
                "moved": False}

        def pile_at(x, y):
            """Which pile is under this point? Tableau columns are generous —
            a long fan is taller than one card, and dropping onto the run you
            can see should work."""
            for p in range(P_TAB, P_TAB + 7):
                px = pile_x(p)
                if px <= x < px + CARD_W:
                    py = pile_y(p)
                    offs = fan(p)
                    bottom = py + (offs[-1] if piles[p] else 0) + CARD_H
                    if py <= y < max(bottom, py + CARD_H):
                        return p
            for p in (P_STOCK, P_WASTE, P_FOUND, P_FOUND + 1, P_FOUND + 2,
                      P_FOUND + 3):
                px, py = pile_x(p), pile_y(p)
                if px <= x < px + CARD_W and py <= y < py + CARD_H:
                    return p
            return None

        def card_at(x, y):
            """Topmost card under the point, as (pile, index).

            Split on the BAND first, not on x. The top row sits directly above
            the columns and shares their x: the waste is over column 1 and the
            four foundations are over columns 3..6. Testing columns first and
            giving up when their y missed meant the waste could only be
            grabbed by the sliver of the top card that overhangs into the gap,
            and a card could never be taken back off a foundation at all."""
            if y >= TABLEAU_Y:
                for p in range(P_TAB, P_TAB + 7):
                    px = pile_x(p)
                    if not (px <= x < px + CARD_W):
                        continue
                    offs, col = fan(p), piles[p]
                    for i in range(len(col) - 1, -1, -1):
                        cy = pile_y(p) + offs[i]
                        if cy <= y < cy + CARD_H:
                            return p, i
                return None, -1

            py = pile_y(P_WASTE)
            if not (py <= y < py + CARD_H):
                return None, -1
            waste = piles[P_WASTE]
            if waste:
                # anywhere on the fan takes the TOP card — the older two are
                # showing only to tell you what went by, and every solitaire
                # ever written lets you grab the pile rather than aim at it
                wx = pile_x(P_WASTE)
                span = (waste_fan() - 1) * WASTE_STEP + CARD_W
                if wx <= x < wx + span:
                    return P_WASTE, len(waste) - 1
            for p in (P_STOCK, P_FOUND, P_FOUND + 1, P_FOUND + 2, P_FOUND + 3):
                px = pile_x(p)
                if px <= x < px + CARD_W and piles[p]:
                    return p, len(piles[p]) - 1
            return None, -1

        def table_touch(phase, x, y):
            # a tap during the cascade ends it, which is what the original
            # does — you have seen it, and the banner is the point
            if self.flying and phase == surfer.TOUCH_DOWN:
                stop_cascade()
                return
            if stats["won"] and phase == surfer.TOUCH_DOWN:
                banner.hidden = banner_bg.hidden = True
                wins_lbl.hidden = True
                stats["won"] = False
                return
            if phase == surfer.TOUCH_DOWN:
                p, i = card_at(x, y)
                drag["cards"] = []
                drag["moved"] = False
                drag["src"] = p
                if p is None:
                    # an empty pile is still a place to drop, and the empty
                    # stock is the recycle button
                    # ...including the EMPTY stock, which is the recycle
                    # button. Resolved on UP like the full stock, or a tap
                    # would deal twice: once here and once there.
                    drag["src"] = pile_at(x, y)
                    return
                if p == P_STOCK:
                    return                     # resolved on UP, so a tap deals
                if not face_up_at(p, i) or not movable_run(p, i):
                    drag["src"] = None
                    return
                c = piles[p][i]
                drag["cards"] = piles[p][i:]
                drag["dx"] = x - sprites[c].x_pos
                drag["dy"] = y - sprites[c].y_pos
                drag["ox"], drag["oy"] = x, y
                for n in drag["cards"]:        # lift the run above the table
                    sprites[n].detach()
                    root.add(sprites[n])
            elif phase == surfer.TOUCH_MOVE:
                if not drag["cards"]:
                    return
                if not drag["moved"]:
                    # a finger is never still: without a slop a tap wobbles by
                    # a pixel, counts as a drag, and lands back where it
                    # started instead of flying to a foundation
                    dx, dy = x - drag["ox"], y - drag["oy"]
                    if dx * dx + dy * dy < TAP_SLOP * TAP_SLOP:
                        return
                    drag["moved"] = True
                for k, n in enumerate(drag["cards"]):
                    sprites[n].x_pos = x - drag["dx"]
                    sprites[n].y_pos = y - drag["dy"] + k * FAN_UP
            else:                              # UP
                if drag["src"] == P_STOCK and not drag["moved"]:
                    deal()
                elif drag["cards"]:
                    if not drag["moved"]:
                        # a tap: try to send it home, else just put it back
                        if not (len(drag["cards"]) == 1
                                and to_foundation(drag["src"])):
                            relayout()
                    else:
                        dst = pile_at(x - drag["dx"] + CARD_W // 2,
                                      y - drag["dy"] + CARD_H // 2)
                        if (dst is not None and dst != drag["src"]
                                and accepts(dst, drag["cards"][0],
                                            len(drag["cards"]))):
                            do_move(drag["src"], dst, len(drag["cards"]))
                        else:
                            relayout()         # illegal: snap back
                drag["cards"] = []
                drag["src"] = None

        root.group.on_touch = table_touch

        self.snd = snd
        self.flying, self.flyers = False, []
        self.fly_tick, self.fly_which = 0, 0
        _view["relayout"] = relayout
        _view["piles"] = piles
        _view["win"] = start_cascade
        _view["app"] = self
        # the moves, for a headless test: the rules are module-level but
        # these close over the sprites, so this is the only way at them
        _view["deal"] = deal
        _view["undo"] = undo_move
        _view["move"] = do_move
        _view["new_game"] = new_game
        new_game()

    def frame(self):
        if self.flying:
            self.cascade_frame()
        return True

    # ------------------------------------------------------------ hooks
    def deactivate(self):
        self.snd.mute()                    # noises, not music: they stop

    def activate(self):
        self.snd.unmute()

    def closing(self):
        self.snd.release()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Solitaire().present()
if __name__ == "__main__":
    ui.run_standalone()
