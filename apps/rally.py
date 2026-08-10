"""Rally 1000 — Mille Bornes, the way the Palm played it.

Race a computer opponent ("Pilot") to 700 km, or 1000 if someone calls the
extension. You draw a card and then play one: distance to move, a hazard
onto the other car, a remedy onto your own, or a safety that makes one
hazard impossible for the rest of the hand. Hands accumulate until someone
passes 5000.

Black on white and nothing else, which is the whole look of the 1-bit
originals — Dave Mayes' Rally 1000 for PalmOS, and the Mac 1000 Miles
before it. That decides more than the palette: with no colour to separate
a hazard from a remedy, every card has to read from its SHAPE, so the
faces are drawn as icons and the state of the road is a picture of the
road rather than a legend.

Nothing is baked and no art ships. The fourteen card faces are drawn with
surfer's shape API into ONE atlas image at load time (`build_atlas`), so a
card is a sprite whose src rect picks its cell — one image, one decode,
and a card face that costs a set_src rather than any drawing. The atlas is
built three times: big, small, and small INVERTED, because a safety won by
Coup Fourre is shown in inverse video the way the Palm showed it and
surfer has no colour setter for a label — a white-on-black card is its own
art, not a tint.

The rules engine below the UI is pure: `game` is a dict of lists, and
every rule is a function of it. That is what lets `make test-rally` play
several hundred whole games headlessly (tools/test_rally.py) and check
that the deck is conserved, the hands terminate and the scores add up —
none of which you can test by looking at a screenshot.
"""
import random

import surfer

import synth
import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H

FONT_SMALL, FONT_MID, FONT_BIG = ui.FONT_SMALL, ui.FONT_MID, ui.FONT_BIG

# The whole palette. GREY is a VALUE, not a colour: it is what "you cannot
# play this" looks like when there is no colour to say it with.
# The 1954 Dujardin palette: four flat spot colours on cream, no shading
# and no outline that is not doing work. Cards were printed, so the art is
# what a four-plate press could hold — which is also what a 4x4 atlas of
# unit-square shape calls can hold, and why the wireframe version was
# always one substitution away from this.
INK = surfer.rgb(26, 26, 26)
PAPER = surfer.rgb(250, 248, 242)      # cream, not white
GREY = surfer.rgb(176, 174, 168)
RED = surfer.rgb(227, 46, 36)          # hazards, and the borne's cap
BLUE = surfer.rgb(41, 155, 214)        # remedies, and the cool distances
LIME = surfer.rgb(190, 214, 47)        # go, grass, the safe end of things
GREEN = surfer.rgb(28, 122, 60)        # the safeties' diagonal

# What colour a card wears: its border, its caption, and the accent its
# icon is drawn in. Hazards are red and remedies are blue in the original
# and it is doing real work here too — the two are otherwise the same
# picture of the same misfortune, one broken and one mended.
def card_color(kind):
    if is_hazard(kind):
        return RED
    if is_remedy(kind):
        return BLUE
    if is_safety(kind):
        return GREEN
    return DIST_COLOR[kind] if is_dist(kind) else INK


# The distances alternate the way the printed deck does, so a fan of them
# reads as a run of colour rather than a column of numerals.
DIST_COLOR = (BLUE, RED, INK, BLUE, RED)

# ---------------------------------------------------------------- the deck
#
# Nineteen kinds, in four families, and the order matters: the family a
# card belongs to is a range check, which keeps the rules readable and
# costs nothing in MicroPython.
(D25, D50, D75, D100, D200,
 H_GAS, H_FLAT, H_CRASH, H_STOP, H_LIMIT,
 R_GAS, R_TIRE, R_REPAIR, R_GO, R_END,
 S_TANK, S_PUNCT, S_ACE, S_ROW) = range(19)

KM = (25, 50, 75, 100, 200)

# The Palm deck: 101 cards. (A modern Mille Bornes box has 106 — three of
# each of the first three hazards and five Stops. This follows the game
# being copied, whose help screen lists exactly these counts.)
COUNTS = (10, 10, 10, 12, 4,
          2, 2, 2, 4, 3,
          6, 6, 6, 14, 6,
          1, 1, 1, 1)

NAME = ("25", "50", "75", "100", "200",
        "Out of Gas", "Flat Tire", "Accident", "Stop", "Speed Limit",
        "Gas", "Spare Tire", "Repairs", "Go", "End of Limit",
        "Extra Tank", "Puncture Proof", "Driving Ace", "Right of Way")

# the Palm's own abbreviations, for the small cards
SHORT = ("25", "50", "75", "100", "200",
         "OG", "FT", "Acc", "Stp", "SL",
         "Gas", "ST", "Rep", "Go", "EL",
         "ET", "PP", "DA", "RW")

REMEDY = {H_GAS: R_GAS, H_FLAT: R_TIRE, H_CRASH: R_REPAIR,
          H_STOP: R_GO, H_LIMIT: R_END}
# Right of Way answers BOTH of the hazards that stop you without a
# specific fault — that is why it is the card everyone wants.
SAFETY = {H_GAS: S_TANK, H_FLAT: S_PUNCT, H_CRASH: S_ACE,
          H_STOP: S_ROW, H_LIMIT: S_ROW}

TARGET = 700
EXTENSION = 1000
GAME_OVER = 5000
MAX_200 = 2
HAND_SIZE = 6                      # 7 while it is your turn


def is_dist(c):
    return c < H_GAS


def is_hazard(c):
    return H_GAS <= c < R_GAS


def is_remedy(c):
    return R_GAS <= c < S_TANK


def is_safety(c):
    return c >= S_TANK


# The whole game, at module scope so `import rally; rally.game` works from
# the REPL and the headless test can play thousands of hands without going
# anywhere near a pixel.
game = {}
_view = {"refresh": None, "badges": {"card": None, "right": None,
                                     "left": False}}


def redraw():
    if _view["refresh"]:
        _view["refresh"]()


def _player():
    # `coupset` is the safeties won by a Coup Fourre, and it exists
    # because the screen shows those in inverse video: "the first
    # p['coups'] of them" is a guess that goes wrong the moment a safety
    # is played normally before one is slapped down.
    return {"battle": [], "speed": [], "safe": [], "hand": [],
            "dist": [0, 0, 0, 0, 0], "km": 0, "coups": 0, "coupset": []}


def top(pile):
    return pile[-1] if pile else None


def rolling(p):
    """Is this car moving? A hazard stops it; otherwise it needs a Go on
    the battle pile — unless it holds Right of Way, which IS a permanent
    Go and the reason that card is worth holding for the Coup Fourre."""
    t = top(p["battle"])
    if t is not None and is_hazard(t):
        return False
    return t == R_GO or S_ROW in p["safe"]


def limited(p):
    return top(p["speed"]) == H_LIMIT and S_ROW not in p["safe"]


def road_face(p):
    """What the road slot should SHOW: the top of the battle pile, or an
    implied Go when Right of Way is the thing doing the work. Returns
    (kind or None, implied).

    A card holder can see "I hold Right of Way, therefore I am rolling".
    A screen has to say it, and an empty road slot next to a car driving
    at 125 km reads as a contradiction — which is what it was reported as.
    `rolling` with anything but a Go on top can only mean Right of Way, so
    the substitution never needs a second look at the safeties."""
    t = top(p["battle"])
    if rolling(p) and t != R_GO:
        return R_GO, True
    return t, False


def legal(g, who, c):
    """Can player `who` play card `c` right now? Hazards go on the
    opponent, everything else on yourself, so the target never has to be
    passed in — which is also why a tap is enough to play a card."""
    me = g["p"][who]
    opp = g["p"][1 - who]
    if is_dist(c):
        if not rolling(me):
            return False
        v = KM[c]
        if limited(me) and v > 50:
            return False
        if c == D200 and me["dist"][D200] >= MAX_200:
            return False
        return me["km"] + v <= g["goal"]
    if is_hazard(c):
        if SAFETY[c] in opp["safe"]:
            return False
        if c == H_LIMIT:
            return not limited(opp)        # the speed pile is its own pile
        return rolling(opp)
    if is_remedy(c):
        t = top(me["battle"])
        if c == R_END:
            return limited(me)
        if c == R_GO:
            # Go is the ONE card that is both a remedy and the thing you
            # need after every other remedy, and forgetting the first half
            # is why a Stop used to be unanswerable: it starts you off an
            # empty pile, follows another remedy, and is Stop's own cure.
            # Only stacking it on a Go is throwing it away.
            if t is not None and is_hazard(t):
                return REMEDY[t] == R_GO
            return t != R_GO
        return t is not None and is_hazard(t) and REMEDY[t] == c
    return True                            # a safety is always playable


def any_legal(g, who):
    for c in g["p"][who]["hand"]:
        if legal(g, who, c):
            return True
    return False


def _cancel(g, p, safety):
    """A safety played onto its own hazard throws that hazard away. Right
    of Way clears the speed limit too — the limit is not on the battle
    pile, so it needs saying separately."""
    t = top(p["battle"])
    if t is not None and is_hazard(t) and SAFETY[t] == safety:
        g["discard"].append(p["battle"].pop())
    if safety == S_ROW and top(p["speed"]) == H_LIMIT:
        g["discard"].append(p["speed"].pop())


def draw_one(g, who):
    if g["deck"]:
        g["p"][who]["hand"].append(g["deck"].pop())
        return True
    return False


def play(g, who, c):
    """Play one card. Returns an event dict, or None if it was illegal.

    The event is what the UI narrates and what the test asserts on:
    `ends` is False for a safety, because a safety does not end your turn,
    and `coup_offer` is a safety the VICTIM may now slap down.

    A Coup Fourre is OFFERED here, never taken: the hazard lands, and the
    victim answers it or does not. It is the best move in the game and
    playing it for them takes the one moment the game is really theirs —
    and declining is a real option, since the safety stays in hand and
    still cancels the hazard on their own turn, for 300 points less."""
    if not legal(g, who, c):
        return None
    me = g["p"][who]
    opp = g["p"][1 - who]
    me["hand"].remove(c)
    ev = {"who": who, "card": c, "coup": None, "coup_offer": None,
          "victim": 1 - who, "ends": not is_safety(c), "trip": False}

    if is_dist(c):
        me["dist"][c] += 1
        me["km"] += KM[c]
        ev["trip"] = me["km"] >= g["goal"]
    elif is_hazard(c):
        if c == H_LIMIT:
            opp["speed"].append(c)
        else:
            opp["battle"].append(c)
        if SAFETY[c] in opp["hand"]:
            ev["coup_offer"] = SAFETY[c]
    elif is_remedy(c):
        if c == R_END:
            me["speed"].append(c)
        else:
            me["battle"].append(c)
    else:
        me["safe"].append(c)
        _cancel(g, me, c)
        draw_one(g, who)                   # a safety is a free play

    g["last"] = ev
    return ev


def take_coup(g, ev):
    """The victim answers the offer in `ev`: the safety goes down out of
    turn, cancelling the hazard that just landed, and they score 300, draw
    a replacement and TAKE the turn.

    `_cancel` is what throws the hazard away, so this is the same end
    state as the hazard never having landed — the difference is only that
    somebody chose it."""
    s = ev["coup_offer"]
    if s is None:
        return None
    v = ev["victim"]
    p = g["p"][v]
    p["hand"].remove(s)
    p["safe"].append(s)
    p["coupset"].append(s)
    p["coups"] += 1
    _cancel(g, p, s)
    draw_one(g, v)
    ev["coup"] = s
    ev["coup_offer"] = None
    ev["ends"] = True
    return s


def decline_coup(ev):
    """Keep the safety and wear the hazard. Legal, and occasionally what
    someone wants to do; the safety can still be played normally later."""
    ev["coup_offer"] = None


def discard(g, who, c):
    if c not in g["p"][who]["hand"]:
        return None
    g["p"][who]["hand"].remove(c)
    g["discard"].append(c)
    ev = {"who": who, "card": c, "coup": None, "coup_offer": None,
          "victim": 1 - who, "ends": True, "trip": False, "discarded": True}
    g["last"] = ev
    return ev


def advance(g, ev):
    """Hand the turn on after an event, and start the next one.

    An offer that has not been answered is a caller bug — the game
    cannot proceed past a decision nobody made — so say so rather than
    silently declining it.

    A Coup Fourre needs NO special case here, and it had one that bled
    cards: the slap and its replacement happen OUT OF TURN and cancel
    out (hand -1 safety, +1 draw), so the victim's own turn still owes
    its normal draw. Marking the replacement as the draw ("the
    replacement WAS the draw") cost the victim one card of resting
    hand per coup — reported from the table as "I got 3 Coup Fourres
    and my hand was 3 cards"."""
    if g["over"]:
        return
    if ev["coup_offer"] is not None:
        raise ValueError("a Coup Fourre offer was never answered")
    if ev["ends"]:
        g["turn"] = 1 - ev["who"]
        g["drawn"] = False
    start_turn(g)


def start_turn(g):
    """Draw for whoever is to move, and end the hand if they are stuck.

    Once the deck is empty the hand ends the moment the player to move has
    no legal play — a discard is not a play, so this always terminates."""
    if g["over"]:
        return
    if not g["drawn"]:
        draw_one(g, g["turn"])
        g["drawn"] = True
    if not g["deck"] and not any_legal(g, g["turn"]):
        finish(g, None)


def check_trip(g, who):
    """Someone hit the target. Either the hand is over or an extension is
    on the table — and the extension is a real decision, so it is asked
    rather than assumed."""
    if g["p"][who]["km"] < g["goal"]:
        return False
    if g["goal"] == TARGET and g["extended"] is None and g["deck"]:
        g["ask_extension"] = who
        return True
    finish(g, who)
    return True


def extend(g, who, yes):
    g["ask_extension"] = None
    if yes:
        g["goal"] = EXTENSION
        g["extended"] = who
        return False
    finish(g, who)
    return True


# ------------------------------------------------------------------ scoring
def score_hand(g, winner):
    """The Palm's score sheet, in its order. Returns
    [(label, you, pilot), ...] with the totals last."""
    rows = []
    you, pilot = g["p"][0], g["p"][1]

    def both(fn):
        return (fn(0), fn(1))

    def km(i):
        return g["p"][i]["km"]

    def safeties(i):
        return 100 * len(g["p"][i]["safe"])

    def allfour(i):
        return 300 if len(g["p"][i]["safe"]) == 4 else 0

    def coups(i):
        return 300 * g["p"][i]["coups"]

    def won(i):
        return 400 if winner == i else 0

    def delayed(i):
        return 300 if winner == i and g["delayed"] else 0

    def safe_trip(i):
        return 300 if winner == i and g["p"][i]["dist"][D200] == 0 else 0

    def extension(i):
        return 200 if winner == i and g["goal"] == EXTENSION else 0

    def shutout(i):
        return 500 if winner == i and g["p"][1 - i]["km"] == 0 else 0

    for label, fn in (("Milestones", km),
                      ("Safeties (100)", safeties),
                      ("All 4 Safeties (300)", allfour),
                      ("Coup Fourres (300)", coups),
                      ("Trip Complete (400)", won),
                      ("Delayed Action (300)", delayed),
                      ("Safe Trip (300)", safe_trip),
                      ("Extension (200)", extension),
                      ("Shutout (500)", shutout)):
        a, b = both(fn)
        rows.append((label, a, b))

    hand = [sum(r[1] for r in rows), sum(r[2] for r in rows)]
    rows.append(("Hand Total", hand[0], hand[1]))
    rows.append(("Grand Total", g["totals"][0] + hand[0],
                 g["totals"][1] + hand[1]))
    return rows


def finish(g, winner):
    if g["over"]:
        return
    g["over"] = True
    g["winner"] = winner
    g["delayed"] = not g["deck"]
    g["rows"] = score_hand(g, winner)
    g["totals"][0] = g["rows"][-1][1]
    g["totals"][1] = g["rows"][-1][2]
    g["hands"] += 1
    if max(g["totals"]) >= GAME_OVER:
        g["game_over"] = 0 if g["totals"][0] > g["totals"][1] else (
            1 if g["totals"][1] > g["totals"][0] else -1)


# ------------------------------------------------------------------ dealing
def new_game(level=1):
    """A fresh match: both totals to zero, then the first hand."""
    game.clear()
    game.update({"p": [_player(), _player()], "deck": [], "discard": [],
                 "turn": 0, "drawn": False, "goal": TARGET, "extended": None,
                 "over": False, "winner": None, "delayed": False,
                 "rows": None, "totals": [0, 0], "hands": 0,
                 "game_over": None, "ask_extension": None, "last": None,
                 "level": level})
    new_hand()


_deals = [0]    # monotonic; the one seed term no stopped clock can freeze


def new_hand():
    g = game
    deck = []
    for k in range(len(COUNTS)):
        for _ in range(COUNTS[k]):
            deck.append(k)
    # MicroPython's random has no shuffle. The seed matters as much as the
    # shuffle: a device with no clock boots at the same instant every
    # time, so AMY's running tick goes in too (the same trick solitaire
    # plays, for the same reason).
    #
    # But BOTH of those clocks can be stopped. They advance only as audio
    # blocks are rendered, so anything that deals before the device has
    # started producing sound — a headless run, the first moments of a
    # boot — reads 0 from both, every time, and deals the identical hand
    # for the whole session. A monotonic counter costs nothing and cannot
    # be stopped, so it goes in as the one term that always moves.
    _deals[0] += 1
    random.seed((synth.ticks_ms() ^ (synth.seq_tick() << 7) ^
                 (_deals[0] * 0x9E3779B1) ^ 0xEA51) & 0x7FFFFFFF)
    for i in range(len(deck) - 1, 0, -1):
        j = random.randrange(i + 1)
        deck[i], deck[j] = deck[j], deck[i]

    g["p"] = [_player(), _player()]
    g["deck"] = deck
    g["discard"] = []
    g["goal"] = TARGET
    g["extended"] = None
    g["over"] = False
    g["winner"] = None
    g["delayed"] = False
    g["rows"] = None
    g["ask_extension"] = None
    g["last"] = None
    for _ in range(HAND_SIZE):
        for w in (0, 1):
            draw_one(g, w)
    # the loser of the last hand leads the next one; hand 0 is yours
    g["turn"] = 0 if g["hands"] % 2 == 0 else 1
    g["drawn"] = False
    start_turn(g)


# ---------------------------------------------------------------- the Pilot
#
# Three levels, and only one of them is really an opponent. Easy plays a
# legal card at random, Medium follows the ladder below, and Brutal follows
# it while holding safeties back for the Coup Fourre and attacking whenever
# it legally can — which is how the game is actually played well.
HAZARD_ORDER = (H_CRASH, H_GAS, H_FLAT, H_STOP, H_LIMIT)


def _plays(g, who):
    return [c for c in g["p"][who]["hand"] if legal(g, who, c)]


def _best_distance(g, who):
    """The largest distance that fits. Fitting matters more than being
    large: you must land on the target exactly."""
    me = g["p"][who]
    best = None
    for c in me["hand"]:
        if not is_dist(c) or not legal(g, who, c):
            continue
        if best is None or KM[c] > KM[best]:
            best = c
    return best


def _junk(g, who, c):
    """How little this card is worth keeping. The discard is the lowest."""
    me = g["p"][who]
    opp = g["p"][1 - who]
    if is_safety(c):
        return 1000
    if is_hazard(c):
        return 10 if SAFETY[c] in opp["safe"] else 300
    if is_remedy(c):
        if c == R_GO:
            n = 0
            for k in me["hand"]:
                if k == R_GO:
                    n += 1
            if S_ROW in me["safe"]:
                return 5           # Right of Way makes every Go dead wood
            return 40 if n > 2 else 250
        haz = None
        for k in REMEDY:
            if REMEDY[k] == c:
                haz = k
        if haz is not None and SAFETY[haz] in me["safe"]:
            return 8               # we are immune: the remedy is dead wood
        return 200
    v = KM[c]
    if me["km"] + v > g["goal"]:
        return 20 + v // 25        # cannot ever be played this hand
    if c == D200 and me["dist"][D200] >= MAX_200:
        return 15
    return 100 + v // 5


def ai_move(g, who):
    """One decision: ('play', card) or ('discard', card)."""
    level = g["level"]
    me = g["p"][who]
    opp = g["p"][1 - who]
    hand = me["hand"]
    plays = _plays(g, who)

    if level == 0:
        if plays and random.randrange(4):
            return ("play", plays[random.randrange(len(plays))])
        return ("discard", hand[random.randrange(len(hand))]) if hand else None

    # 1. finish if you can
    for c in plays:
        if is_dist(c) and me["km"] + KM[c] == g["goal"]:
            return ("play", c)

    # 2. get moving again — a stopped car scores nothing
    if not rolling(me):
        t = top(me["battle"])
        if t is not None and is_hazard(t):
            r = REMEDY[t]
            if r in hand and legal(g, who, r):
                return ("play", r)
            s = SAFETY[t]
            if s in hand:
                return ("play", s)          # no remedy: spend the safety
        if R_GO in hand and legal(g, who, R_GO):
            return ("play", R_GO)
    if limited(me) and R_END in hand and legal(g, who, R_END):
        return ("play", R_END)

    # 3. attack. A hazard only sticks while the other car is rolling, so
    # the chance is now or not at all; Brutal always takes it, Medium
    # takes it when the race is close or its hand is clogged with hazards.
    haz = []
    for c in HAZARD_ORDER:
        if c in hand and legal(g, who, c):
            haz.append(c)
    if haz:
        pushy = (level >= 2 or opp["km"] + 75 >= me["km"] or len(haz) > 1
                 or opp["km"] >= g["goal"] - 200)
        if pushy:
            return ("play", haz[0])

    # 4. drive
    d = _best_distance(g, who)
    if d is not None:
        return ("play", d)

    # 5. a safety is a free play and 100 points, but spending one is
    # giving up 300 — Brutal holds them for the slap.
    for c in hand:
        if is_safety(c) and (level < 2 or not g["deck"]):
            return ("play", c)

    if haz:
        return ("play", haz[0])
    if plays:
        return ("play", plays[0])

    if not hand:
        return None
    worst, low = hand[0], _junk(g, who, hand[0])
    for c in hand[1:]:
        j = _junk(g, who, c)
        if j < low:
            worst, low = c, j
    return ("discard", worst)


def ai_extends(g, who):
    """Extend to 1000 only from a position that can actually finish it:
    cards left to draw, and either a safety in hand or the other car
    stopped a long way back."""
    me = g["p"][who]
    opp = g["p"][1 - who]
    if len(g["deck"]) < 20:
        return False
    if opp["km"] > 500:
        return False
    ammo = 0
    for c in me["hand"]:
        if is_dist(c) or is_safety(c):
            ammo += 1
    return ammo >= 3 or g["level"] >= 2


# -------------------------------------------------------------------- icons
#
# Fifteen cells in one 4x4 atlas, drawn with the shape API at LOAD time —
# surfer never rasterizes in the frame path and neither does this. Every
# icon is drawn in a unit square so the same code bakes the 56px face and
# the 28px safety chip, and each cell is inset a few pixels so a fat
# stroke cannot bleed into its neighbour.
(IC_ROAD, IC_LIGHT, IC_STOP, IC_RING, IC_GAUGE, IC_PUMP, IC_FLAT, IC_TIRE,
 IC_CRASH, IC_WRENCH, IC_CAN, IC_PROOF, IC_WHEEL, IC_VAN, IC_BACK,
 IC_RING_B) = range(16)

ATLAS_COLS = 4

ICON_OF = (IC_ROAD, IC_ROAD, IC_ROAD, IC_ROAD, IC_ROAD,
           IC_GAUGE, IC_FLAT, IC_CRASH, IC_STOP, IC_RING,
           IC_PUMP, IC_TIRE, IC_WRENCH, IC_LIGHT, IC_RING_B,
           IC_CAN, IC_PROOF, IC_WHEEL, IC_VAN)


class Pen:
    """Unit-square drawing into one atlas cell. `ink` and `paper` are
    swapped for the inverse-video atlas, which is what makes a Coup Fourre
    card the same fifteen drawing functions rather than new art."""

    def __init__(self, img, ox, oy, size, ink, paper, accents=None):
        self.img = img
        self.inset = 3
        self.ox = ox + self.inset
        self.oy = oy + self.inset
        self.s = size - 2 * self.inset
        self.ink = ink
        self.paper = paper
        # The accents fall back to INK when they are not given, which is
        # what makes the INVERSE atlas work: a Coup Fourre chip is a white
        # silhouette on black, and a four-colour picture at 28px would be
        # mud anyway. One palette argument, two very different sheets.
        a = accents or {}
        self.red = a.get("red", ink)
        self.blue = a.get("blue", ink)
        self.lime = a.get("lime", ink)
        self.green = a.get("green", ink)

    def x(self, u):
        return self.ox + u * self.s

    def y(self, v):
        return self.oy + v * self.s

    def wid(self, w):
        n = int(w * self.s)
        return n if n > 0 else 1

    def pts(self, seq):
        return [(self.x(a), self.y(b)) for a, b in seq]

    def poly(self, seq, c=None):
        self.img.poly(self.pts(seq), self.ink if c is None else c)

    def line(self, x0, y0, x1, y1, w, c=None):
        self.img.line(self.x(x0), self.y(y0), self.x(x1), self.y(y1),
                      self.ink if c is None else c, self.wid(w))

    def lines(self, seq, w, c=None):
        self.img.lines(self.pts(seq), self.ink if c is None else c,
                       self.wid(w))

    def circle(self, u, v, r, w=None, c=None):
        col = self.ink if c is None else c
        if w is None:
            self.img.circle(self.x(u), self.y(v), r * self.s, col)
        else:
            self.img.circle(self.x(u), self.y(v), r * self.s, col, self.wid(w))

    def ellipse(self, u, v, rx, ry, w=None, c=None):
        col = self.ink if c is None else c
        if w is None:
            self.img.ellipse(self.x(u), self.y(v), rx * self.s, ry * self.s,
                             col)
        else:
            self.img.ellipse(self.x(u), self.y(v), rx * self.s, ry * self.s,
                             col, self.wid(w))

    def bezier(self, seq, w, c=None):
        self.img.bezier(self.pts(seq), self.ink if c is None else c,
                        self.wid(w))

    def erase(self, x0, y0, x1, y1):
        """Paint back to the background. An opaque atlas is what makes
        this possible at all — a mask would have no way to un-draw, and
        half these icons are a shape with a bite taken out of it."""
        self.img.fill(self.paper, int(self.x(x0)), int(self.y(y0)),
                      int((x1 - x0) * self.s) + 1, int((y1 - y0) * self.s) + 1)


def _ring_pts(cx, cy, r, n, start=0.0):
    import math
    out = []
    for i in range(n):
        a = start + i * 2.0 * math.pi / n
        out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return out


def _ic_road(p):
    """The BORNE — the milestone the game is named after (mille bornes,
    a thousand milestones). It was a road with a dashed centre line, which
    is a picture of a road and not of the thing you are counting."""
    p.poly([(0.02, 0.78), (0.98, 0.78), (0.98, 1.0), (0.02, 1.0)], p.lime)
    p.poly([(0.26, 0.30), (0.74, 0.30), (0.74, 0.88), (0.26, 0.88)],
           p.paper)
    p.lines([(0.26, 0.30), (0.26, 0.88), (0.74, 0.88), (0.74, 0.30)], 0.045)
    # the red dome on top, which is the whole silhouette of a borne
    p.circle(0.5, 0.30, 0.24, None, p.red)
    p.poly([(0.26, 0.30), (0.74, 0.30), (0.74, 0.40), (0.26, 0.40)], p.red)
    p.line(0.26, 0.40, 0.74, 0.40, 0.035)


def _ic_light(p):
    p.poly([(0.28, 0.06), (0.72, 0.06), (0.72, 0.94), (0.28, 0.94)])
    p.circle(0.5, 0.24, 0.105, 0.03, p.paper)
    p.circle(0.5, 0.50, 0.105, 0.03, p.paper)
    p.circle(0.5, 0.76, 0.125, None, p.lime)    # the green one, lit


def _ic_stop(p):
    import math
    p.poly(_ring_pts(0.5, 0.5, 0.46, 8, math.pi / 8), p.red)
    p.poly(_ring_pts(0.5, 0.5, 0.34, 8, math.pi / 8), p.paper)
    p.poly([(0.20, 0.43), (0.80, 0.43), (0.80, 0.57), (0.20, 0.57)], p.red)


def _ic_ring(p):
    """The speed-limit disc: a red annulus with the 50 laid in by the card
    (see Slot.set), the way the printed sign carries its own number."""
    p.circle(0.5, 0.5, 0.44, 0.10, p.red)


def _ic_ring_b(p):
    """...and the same sign in blue, for END of limit. Two cells rather
    than one recoloured at draw time, because a sprite picks a CELL and
    nothing tints an opaque atlas — and the spare cell was already there
    in a 4x4 grid holding fifteen icons."""
    p.circle(0.5, 0.5, 0.44, 0.10, p.blue)


def _ic_gauge(p):
    p.circle(0.5, 0.70, 0.44, 0.06)
    p.erase(0.0, 0.72, 1.0, 1.0)
    p.line(0.06, 0.72, 0.94, 0.72, 0.05)
    p.line(0.5, 0.70, 0.17, 0.44, 0.06, p.red)  # the needle, hard on E
    p.circle(0.5, 0.70, 0.07)


def _ic_pump(p):
    p.poly([(0.16, 0.22), (0.56, 0.22), (0.56, 0.88), (0.16, 0.88)], p.blue)
    p.poly([(0.23, 0.30), (0.49, 0.30), (0.49, 0.48), (0.23, 0.48)], p.paper)
    p.poly([(0.08, 0.88), (0.64, 0.88), (0.64, 0.96), (0.08, 0.96)])
    p.bezier([(0.56, 0.42), (0.84, 0.46), (0.82, 0.70)], 0.05)
    p.poly([(0.70, 0.64), (0.94, 0.64), (0.94, 0.78), (0.70, 0.78)])


def _ic_flat(p):
    p.ellipse(0.5, 0.60, 0.44, 0.26, 0.13)
    p.line(0.02, 0.92, 0.98, 0.92, 0.055)      # sitting on the road
    p.line(0.20, 0.26, 0.10, 0.16, 0.045, p.blue)   # the air, leaving
    p.line(0.34, 0.20, 0.28, 0.06, 0.045, p.blue)


def _ic_tire(p):
    p.circle(0.5, 0.5, 0.42, 0.14, p.blue)
    p.circle(0.5, 0.5, 0.11)


def _ic_proof(p):
    p.circle(0.5, 0.5, 0.32, 0.11, p.blue)
    p.circle(0.5, 0.5, 0.08, None, p.red)
    for x, y in _ring_pts(0.5, 0.5, 1.0, 8):
        p.line(0.5 + (x - 0.5) * 0.40, 0.5 + (y - 0.5) * 0.40,
               0.5 + (x - 0.5) * 0.49, 0.5 + (y - 0.5) * 0.49, 0.05)


def _ic_crash(p):
    import math
    pts = []
    for i in range(14):
        a = i * math.pi / 7.0
        r = 0.48 if i % 2 == 0 else 0.19
        pts.append((0.5 + r * math.cos(a), 0.5 + r * math.sin(a)))
    p.poly(pts, p.red)


def _ic_wrench(p):
    p.line(0.26, 0.78, 0.74, 0.26, 0.15, p.blue)
    p.circle(0.76, 0.24, 0.19, 0.11, p.blue)
    p.poly([(0.76, 0.24), (1.0, 0.08), (1.0, 0.36)], p.paper)
    p.circle(0.24, 0.76, 0.19, 0.11, p.blue)
    p.poly([(0.24, 0.76), (0.0, 0.92), (0.0, 0.64)], p.paper)


def _ic_can(p):
    p.poly([(0.18, 0.26), (0.70, 0.26), (0.70, 0.94), (0.18, 0.94)], p.blue)
    p.poly([(0.28, 0.14), (0.60, 0.14), (0.60, 0.26), (0.28, 0.26)], p.blue)
    p.poly([(0.34, 0.19), (0.54, 0.19), (0.54, 0.26), (0.34, 0.26)], p.paper)
    p.poly([(0.70, 0.32), (0.94, 0.40), (0.94, 0.52), (0.70, 0.44)], p.blue)
    p.line(0.24, 0.34, 0.64, 0.86, 0.05, p.paper)
    p.line(0.64, 0.34, 0.24, 0.86, 0.05, p.paper)


def _ic_wheel(p):
    import math
    p.circle(0.5, 0.5, 0.44, 0.11, p.blue)
    p.circle(0.5, 0.5, 0.13, None, p.red)
    for i in range(3):
        a = math.pi / 2 + i * 2 * math.pi / 3
        p.line(0.5, 0.5, 0.5 + 0.38 * math.cos(a), 0.5 + 0.38 * math.sin(a),
               0.075)


def _ic_van(p):
    p.poly([(0.04, 0.44), (0.96, 0.44), (0.96, 0.74), (0.04, 0.74)], p.red)
    p.poly([(0.20, 0.22), (0.66, 0.22), (0.66, 0.44), (0.20, 0.44)], p.red)
    p.poly([(0.26, 0.27), (0.60, 0.27), (0.60, 0.41), (0.26, 0.41)], p.paper)
    p.poly([(0.44, 0.48), (0.56, 0.48), (0.56, 0.70), (0.44, 0.70)], p.paper)
    p.poly([(0.34, 0.53), (0.66, 0.53), (0.66, 0.65), (0.34, 0.65)], p.paper)
    p.circle(0.26, 0.78, 0.12)
    p.circle(0.74, 0.78, 0.12)


def _ic_back(p):
    p.lines([(0.08, 0.08), (0.92, 0.08), (0.92, 0.92), (0.08, 0.92),
             (0.08, 0.08)], 0.05)
    for r in range(4):
        for c in range(3):
            p.circle(0.28 + c * 0.22, 0.22 + r * 0.19, 0.045)


DRAW = (_ic_road, _ic_light, _ic_stop, _ic_ring, _ic_gauge, _ic_pump,
        _ic_flat, _ic_tire, _ic_crash, _ic_wrench, _ic_can, _ic_proof,
        _ic_wheel, _ic_van, _ic_back, _ic_ring_b)


ACCENTS = {"red": RED, "blue": BLUE, "lime": LIME, "green": GREEN}


def build_atlas(cell, ink=INK, paper=PAPER, accents=ACCENTS):
    """One opaque image, ATLAS_COLS cells wide. Opaque because these are
    black shapes on white paper and nothing else — no alpha to blend, the
    compositor's fast path, and `erase` above only works on paper."""
    rows = (len(DRAW) + ATLAS_COLS - 1) // ATLAS_COLS
    img = surfer.image_new(cell * ATLAS_COLS, cell * rows)
    img.fill(paper)
    for i, fn in enumerate(DRAW):
        fn(Pen(img, (i % ATLAS_COLS) * cell, (i // ATLAS_COLS) * cell,
               cell, ink, paper, accents))
    return img


def build_slash(cell, ink=INK):
    """The stroke through the 50 on End of Limit. It has to be a separate
    ALPHA image because it goes on top of a label, and a label is a node —
    there is no drawing into one."""
    m = surfer.image_new(cell, cell, surfer.A8)
    m.line(cell * 0.14, cell * 0.86, cell * 0.86, cell * 0.14,
           (0xffff, 255), max(2, cell // 12))
    m.tint = ink
    return m


def build_badge(size, tick, col):
    """The mark on a card you have picked up: a boxed check or cross.

    Baked WHOLE, box and glyph in one opaque image, so a badge is one
    sprite rather than a frame plus a face plus two strokes — the task
    bar's rule, and here it also means the thing you see and the thing
    you tap are the same node. Drawn with Pen for the same reason the
    card faces are: it is a unit square, so the two sizes and any later
    one are the same four lines."""
    img = surfer.image_new(size, size)
    img.fill(PAPER)
    p = Pen(img, 0, 0, size, col, PAPER)
    p.lines([(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)], 0.09)
    if tick:
        p.lines([(0.22, 0.54), (0.42, 0.74), (0.80, 0.28)], 0.13)
    else:
        p.line(0.26, 0.26, 0.74, 0.74, 0.13)
        p.line(0.74, 0.26, 0.26, 0.74, 0.13)
    return img


# ------------------------------------------------------------------ the card
ICON_BIG, ICON_SMALL = 56, 28
CW, CH = 88, 118                       # a card in hand or on a battle pile
SCW, SCH = 46, 62                      # a safety chip


class Slot:
    """A card-shaped place on the table. Made once and re-pointed, never
    rebuilt: `set` moves a src rect and two strings, which is why a whole
    table redraw is cheap enough to do unconditionally."""

    def __init__(self, parent, x, y, w, h, atlas, cell, small=False,
                 inv_atlas=None, slash=None):
        self.w, self.h, self.cell = w, h, cell
        self.small = small
        self.g = surfer.group(x, y)
        parent.add(self.g)
        self.border = surfer.rect(0, 0, w, h, INK)
        self.g.add(self.border)
        self.face = surfer.rect(2, 2, w - 4, h - 4, PAPER)
        self.g.add(self.face)
        self.inv_face = surfer.rect(2, 2, w - 4, h - 4, INK)
        self.inv_face.hidden = True
        self.g.add(self.inv_face)

        # the vertical budget of a card, and it is tight: icon, then
        # either a big number (distance) or a two-line name, never both
        ix = (w - cell) // 2
        iy = 4 if small else 6
        self.iy = iy
        self.icon = surfer.sprite(atlas, ix, iy)
        self.g.add(self.icon)
        self.inv_icon = None
        if inv_atlas is not None:
            self.inv_icon = surfer.sprite(inv_atlas, ix, iy)
            self.inv_icon.hidden = True
            self.g.add(self.inv_icon)

        self.num = surfer.label("", 0, 0, INK, FONT_BIG)
        self.g.add(self.num)
        self.ring_num = surfer.label("", 0, 0, INK, FONT_MID)
        self.g.add(self.ring_num)
        cap_y = h - (17 if small else 42)
        self.cap = surfer.label("", 4, cap_y, INK, FONT_SMALL)
        self.cap.set_wrap(w - 8)
        self.cap.set_align(surfer.ALIGN_CENTER)
        self.g.add(self.cap)
        self.inv_cap = surfer.label("", 4, cap_y, PAPER, FONT_SMALL)
        self.inv_cap.set_wrap(w - 8)
        self.inv_cap.set_align(surfer.ALIGN_CENTER)
        self.inv_cap.hidden = True
        self.g.add(self.inv_cap)

        # A card's colour has to live in RECTS. surf_rect_set_color guards
        # on the node type, so set_color on a label is a silent no-op —
        # a label bakes its colour when it is built, and a Slot is built
        # once and re-pointed forever. So the class reads from the border
        # and from this band rather than from coloured type, and the
        # lettering stays ink.
        self.band = surfer.rect(2, h - 15, w - 4, 11, INK)
        self.band.hidden = True
        self.g.add(self.band)

        self.slash = None
        if slash is not None:
            self.slash = surfer.sprite(slash, ix, iy)
            self.slash.hidden = True
            self.g.add(self.slash)

        self.kind = None
        self.clear()

    def _src(self, cellno):
        self.icon.set_src((cellno % ATLAS_COLS) * self.cell,
                          (cellno // ATLAS_COLS) * self.cell,
                          self.cell, self.cell)
        if self.inv_icon is not None:
            self.inv_icon.set_src((cellno % ATLAS_COLS) * self.cell,
                                  (cellno // ATLAS_COLS) * self.cell,
                                  self.cell, self.cell)

    def clear(self, placeholder=""):
        """An empty place still has to be a place — a grey outline, so the
        table keeps its shape when a pile is empty. The placeholder names
        the pile ("road", "limit") while it is empty and nothing else can;
        a face that IS there says what it is on its own."""
        self.kind = None
        self.g.hidden = False
        self.border.set_color(GREY)
        self.face.hidden = False
        self.inv_face.hidden = True
        self.icon.hidden = True
        if self.inv_icon is not None:
            self.inv_icon.hidden = True
        if self.slash is not None:
            self.slash.hidden = True
        self.band.hidden = True
        self.num.set_text("")
        self.ring_num.set_text("")
        self.cap.set_text(placeholder)
        self.cap.hidden = False
        self.inv_cap.set_text("")
        self.inv_cap.hidden = True

    def back(self, count=None):
        self.clear()
        self.border.set_color(INK)
        self.icon.hidden = False
        self._src(IC_BACK)
        if count is not None:
            self.num.set_text("%d" % count)
            self.num.x_pos = (self.w - self.num.w) // 2
            self.num.y_pos = self.h - 42

    def set(self, kind, dim=False, inverted=False, caption=None):
        if kind is None:
            self.clear()
            return
        self.clear()
        self.kind = kind
        # The border and the caption carry the card's CLASS, which is the
        # one thing you read a hand for: red is trouble, blue mends it,
        # green cannot be taken away. A dimmed card drops to grey rather
        # than to a duller version of its colour — unplayable is a
        # different axis from what kind of card it is.
        col = card_color(kind)
        self.border.set_color(GREY if dim else col)
        if not inverted:
            self.band.set_color(GREY if dim else col)
            self.band.hidden = False
        self.inv_face.hidden = not inverted
        icon = self.inv_icon if (inverted and self.inv_icon) else self.icon
        icon.hidden = False
        self._src(ICON_OF[kind])

        cap = self.cap if not inverted else self.inv_cap
        cap.hidden = False
        if caption is None:
            caption = SHORT[kind] if self.small else NAME[kind]
        cap.set_text(caption)
        if self.small:
            # a chip is too narrow for a name, and centring by measuring
            # is exact where guessing px-per-glyph drifts the moment the
            # house font changes underneath
            cap.set_wrap(0)
            cap.x_pos = (self.w - cap.w) // 2

        if is_dist(kind):
            # the number IS the name of a distance card, so it takes the
            # caption's room rather than sharing it
            cap.set_text("")
            self.num.set_text(NAME[kind])
            self.num.x_pos = (self.w - self.num.w) // 2
            self.num.y_pos = self.iy + self.cell + 6
        elif kind in (H_LIMIT, R_END):
            # the number lives INSIDE the ring the icon drew
            self.ring_num.set_text("50")
            self.ring_num.x_pos = (self.w - self.ring_num.w) // 2
            self.ring_num.y_pos = self.iy + self.cell // 2 - 10
            if kind == R_END and self.slash is not None:
                self.slash.hidden = False   # ...and the stroke on top of it


# -------------------------------------------------------------------- the UI
# Sized to ui.APP_H, which the task bar sets and has changed twice. The
# hand is the row that runs out of room first, so it is placed LAST and
# everything above is packed to leave it CH + a margin: HAND_Y + CH must
# stay under APP_H or the cards you are holding are behind the bar.
PILOT_Y, YOU_Y, MID_Y, HAND_Y = 36, 168, 300, 412
STRIP_BATTLE_X, STRIP_SPEED_X = 250, 348
STRIP_SAFE_X = 462
# The draw pile lives at the RIGHT end of the middle band, out of the way
# of the road and the message line rather than between them. There is no
# discard pile: you can neither play from it nor read anything off it,
# and what you threw away is what the narration line just said.
DRAW_X = 826
# The two marks on a card you have picked up. BADGE is what is drawn;
# HIT is what you have to hit, and it is bigger on purpose — 30px is
# 4.5 mm on the panel, under every thumb guideline there is, so the
# badge sits inside a 44px (6.6 mm) group that carries the handler. Two
# of them exactly span the card's width, which is the point: the top of
# a picked-up card is the two answers, and the rest of it is "again".
BADGE, HIT = 30, 44
BAR_W, BAR_BLOCKS = 210, 21
HAND_X, HAND_GAP = 20, 10
PILOT_PACE = 24                        # frames between the Pilot's moves


class Rally(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, PAPER))

        atlas_big = build_atlas(ICON_BIG)
        atlas_small = build_atlas(ICON_SMALL)
        # accents=None: the inverse sheet is a WHITE SILHOUETTE on black,
        # which is what a Coup Fourre chip is. Four spot colours at 28px
        # on a dark ground would be mud.
        atlas_small_inv = build_atlas(ICON_SMALL, PAPER, INK, None)
        # the same sheet at card size, for a Coup Fourre offered in your hand.
        # The atlas is OPAQUE, so an inverted card cannot just reuse the
        # normal icon: it would paste a cream square onto a black face.
        atlas_big_inv = build_atlas(ICON_BIG, PAPER, INK, None)
        slash = build_slash(ICON_BIG)

        # ---- sound: noises, not music, so they stop when you switch away and
        # the oscillators go back to the pool on quit (CLAUDE.md's divide).
        amy = synth.amy
        snd = synth.Group("rally")
        oscs = snd.Oscs(2)
        fanfare = []                       # [(frames_from_now, note, vel), ...]

        def click(pitch=70, vol=0.22):
            oscs.send(0, wave=amy.NOISE, freq=pitch * 40, vel=vol,
                      filter_type=amy.FILTER_LPF, filter_freq=pitch * 90,
                      resonance=1.3, bp0="0,1,45,0,10,0")

        def tone(note, vel=0.35, ms=180):
            oscs.send(1, wave=amy.SINE, note=note, vel=vel,
                      bp0="0,1,%d,0,10,0" % ms)

        def play_notes(notes, step=7, vel=0.4):
            del fanfare[:]
            for i, n in enumerate(notes):
                fanfare.append([i * step + 1, n, vel])   # 1: the NEXT frame

        # ---- chrome
        root.add(surfer.label("Rally 1000", 20, 6, INK, FONT_BIG))
        hand_lbl = surfer.label("", 210, 16, INK, FONT_SMALL)
        root.add(hand_lbl)

        # ---- one player strip: name, kilometres, the road so far, the two
        # piles that decide whether the car moves, and the safeties.
        def strip(y, title, tint):
            """One racer. `tint` is theirs for the whole strip — the name, the
            kilometres and the road they have covered — so the two cars are
            told apart by colour and not by which half of the screen they are
            on. A label bakes its colour when it is BUILT (surf_rect_set_color
            refuses anything that is not a rect), which is fine here: a
            racer's colour never changes, unlike a card's."""
            s = {}
            root.add(surfer.label(title, 20, y + 2, tint, FONT_MID))
            s["km"] = surfer.label("0", 20, y + 22, tint, FONT_BIG)
            root.add(s["km"])
            s["goal"] = surfer.label("of 700 km", 108, y + 32, INK, FONT_SMALL)
            root.add(s["goal"])
            # the road: 21 blocks, shown or hidden. A rect cannot be resized
            # (n.w is read-only), and a row of blocks is closer to the
            # milestone markers the game is named after anyway.
            blocks = []
            for i in range(BAR_BLOCKS):
                b = surfer.rect(20 + i * 10, y + 62, 8, 14, tint)
                b.hidden = True
                root.add(b)
                blocks.append(b)
            root.add(surfer.rect(20, y + 78, BAR_W - 2, 2, INK))
            s["blocks"] = blocks
            s["tally"] = surfer.label("", 20, y + 84, INK, FONT_SMALL)
            root.add(s["tally"])
            s["battle"] = Slot(root.group, STRIP_BATTLE_X, y, CW, CH,
                               atlas_big, ICON_BIG, slash=slash)
            s["speed"] = Slot(root.group, STRIP_SPEED_X, y, CW, CH,
                              atlas_big, ICON_BIG, slash=slash)
            root.add(surfer.label("safeties", STRIP_SAFE_X, y + 2, INK,
                                  FONT_SMALL))
            s["safe"] = [Slot(root.group, STRIP_SAFE_X + i * 52, y + 20,
                              SCW, SCH, atlas_small, ICON_SMALL, True,
                              atlas_small_inv) for i in range(4)]
            s["total"] = surfer.label("0", 700, y + 22, INK, FONT_BIG)
            root.add(s["total"])
            root.add(surfer.label("game total", 700, y + 4, INK, FONT_SMALL))
            return s

        pilot = strip(PILOT_Y, "PILOT", RED)
        root.add(surfer.rect(20, YOU_Y - 12, W - 40, 2, GREY))
        you = strip(YOU_Y, "YOU", BLUE)
        strips = (you, pilot)

        # ---- the middle: the pile you draw from
        root.add(surfer.label("draw", DRAW_X, MID_Y - 18, INK, FONT_SMALL))
        deck_slot = Slot(root.group, DRAW_X, MID_Y, CW, CH, atlas_big, ICON_BIG)

        # whose turn it is, in the one piece of table nothing else wanted.
        # It is the question the screen is asked most often and the message
        # line answers it only in passing.
        turn_lbl = surfer.label("", 20, MID_Y + 16, INK, FONT_BIG)
        root.add(turn_lbl)
        # The narration line only. The advice that used to sit under it
        # ("3 of your 6 cards can be played") and beside it ("Drive, or stop
        # the Pilot") is gone: the cards say both already. An unplayable card
        # is drawn grey and a playable one is not, which is the same fact in
        # the place you are already looking, and a line of prose that repeats
        # what the table shows is a line you stop reading.
        say1 = surfer.label("", 250, MID_Y + 8, INK, FONT_MID)
        say1.set_wrap(340)
        root.add(say1)

        new_b = surfer.button(610, MID_Y + 4, 116, 30, "new game")
        rules_b = surfer.button(610, MID_Y + 42, 116, 30, "rules")
        level_b = surfer.button(736, MID_Y + 4, 82, 30, "pilot")
        score_b = surfer.button(736, MID_Y + 42, 82, 30, "score")
        for b in (new_b, rules_b, level_b, score_b):
            root.add(b)

        # ---- your hand, and the bar that shows which card you have picked up
        hand_slots = []
        picks = []
        for i in range(HAND_SIZE + 1):
            x = HAND_X + i * (CW + HAND_GAP)
            hand_slots.append(Slot(root.group, x, HAND_Y, CW, CH, atlas_big,
                                   ICON_BIG, inv_atlas=atlas_big_inv,
                                   slash=slash))
            m = surfer.rect(x, HAND_Y + CH + 6, CW, 5, INK)
            m.hidden = True
            root.add(m)
            picks.append(m)

        sel = {"i": -1}

        # ---- the two answers, drawn on the card you have picked up
        #
        # ONE set of badges, moved to whichever card is up, rather than a set
        # per slot: only one card is ever picked up, and seven idle copies is
        # 21 nodes of a pool the whole machine shares.
        #
        # They are children of ROOT, not of the card — which is exactly what
        # makes the discard badge work. A hit walks UP from the topmost node,
        # so a badge parented to the card would find the card's handler on
        # the way and a badge beside it would not be found at all; parented
        # to root and added after the hand, a badge is on top, and its own
        # handler answers before anything else sees the tap.
        badge_ok_img = build_badge(BADGE, True, GREEN)
        badge_no_img = build_badge(BADGE, False, RED)

        def badge(img, cb):
            g = surfer.group(0, 0)
            g.set_clip(HIT, HIT)          # a group is not hittable without it
            g.add(surfer.sprite(img, (HIT - BADGE) // 2, (HIT - BADGE) // 2))
            g.hidden = True
            g.on_touch = (lambda phase, x, y:
                          phase == surfer.TOUCH_UP and cb())
            root.add(g)
            return g

        # the top RIGHT is what a second tap does, so tapping it IS a second
        # tap — a badge that showed the default and then swallowed the tap
        # would be a dead patch on the card it is advertising.
        ok_badge = badge(badge_ok_img, lambda: do_default())
        no_badge = badge(badge_no_img, lambda: do_default())
        # ...and the top LEFT is the other choice, which only a playable card
        # has. On an unplayable one the right-hand X already IS discard.
        bin_badge = badge(badge_no_img, lambda: do_discard())

        # ---- overlays: the score sheet, the rules, and the one question the
        # game ever asks you.
        def panel(x, y, w, h):
            g = surfer.group(0, 0)
            g.hidden = True
            g.add(surfer.rect(x, y, w, h, INK))
            g.add(surfer.rect(x + 3, y + 3, w - 6, h - 6, PAPER))
            root.add(g)
            return g

        score_g = panel(212, 40, 600, 500)
        score_title = surfer.label("", 236, 56, INK, FONT_BIG)
        score_g.add(score_title)
        score_g.add(surfer.label("You", 545, 90, INK, FONT_SMALL))
        score_g.add(surfer.label("Pilot", 665, 90, INK, FONT_SMALL))
        score_rows = []
        for i in range(11):
            yy = 110 + i * 31
            a = surfer.label("", 236, yy, INK, FONT_MID)
            b = surfer.label("", 540, yy, INK, FONT_MID)
            c = surfer.label("", 660, yy, INK, FONT_MID)
            for n in (a, b, c):
                score_g.add(n)
            score_rows.append((a, b, c))
        score_g.add(surfer.rect(236, 110 + 9 * 31 - 7, 540, 2, INK))
        next_b = surfer.button(236, 470, 140, 30, "next hand")
        close_score_b = surfer.button(640, 470, 140, 30, "close")
        score_g.add(next_b)
        score_g.add(close_score_b)

        # TULIP WORLD's shared table: key "high_scores", name -> best
        # grand total, the machine-wide schema. Written when the GAME
        # (not a hand) ends; the sheet's foot shows the standing best.
        world_me = ui.world_user()
        world = {"scores": {}}
        world_lbl = surfer.label("", 396, 478, INK, FONT_SMALL)
        score_g.add(world_lbl)

        def show_world():
            b = sorted(world["scores"].items(), key=lambda kv: -kv[1])[:1]
            if b:
                world_lbl.set_text("world best: %s %d" % (b[0][0], b[0][1]))

        def got_world(value, err):
            world["scores"] = value if isinstance(value, dict) else {}
            show_world()

        self.ui.kv_get("high_scores", done=got_world)

        rules_g = panel(112, 40, 800, 500)
        rules_g.add(surfer.label("How to play", 140, 56, INK, FONT_BIG))
        rules_sv = surfer.scrollview(140, 100, 720, 356)
        rules_g.add(rules_sv)
        RULES = (
            "Race the Pilot to 700 kilometres. Each turn you draw a card and "
            "then play one, or discard one if you cannot play.",
            "Before you can move you must play a Go (the green light) or hold "
            "a Right of Way. Then play distance cards until you reach exactly "
            "700 - you may not go over. Only two 200s per hand.",
            "The Pilot stops you with hazards: Out of Gas, Flat Tire, "
            "Accident, Stop, and Speed Limit (which leaves you only 25s and "
            "50s). You answer each with its remedy - Gas, Spare Tire, "
            "Repairs, Go, End of Limit - and then a Go, unless you hold Right "
            "of Way.",
            "The four safeties (Extra Tank, Puncture Proof, Driving Ace, "
            "Right of Way) make their hazard impossible for the rest of the "
            "hand, and playing one does not use up your turn. Right of Way "
            "answers both Stop and Speed Limit, and means you never need a Go "
            "again.",
            "If a hazard is played on you and you hold its safety, the "
            "game asks whether you want to slap it straight back down: a "
            "Coup Fourre, worth 300 and the turn. It is never played for "
            "you. Decline and the hazard stands, but you keep the safety "
            "and can still play it on your own turn for 100. So a safety "
            "is often worth holding rather than playing.",
            "Reach 700 and you may extend the hand to 1000 for another 200 "
            "points. You score a point a kilometre, 400 for completing the "
            "trip, 300 each for a Coup Fourre, all four safeties, a trip with "
            "no 200s, or one finished after the deck ran out, and 500 for "
            "shutting the Pilot out at zero. First past 5000 wins.",
            "Tap a card to pick it up and it shows you what it can do. A "
            "green check in the top right means tapping again plays it; a "
            "red X there means it cannot be played and tapping again throws "
            "it away. A playable card also gets a red X in the top LEFT - "
            "tap that to throw away a card you could have played. Cards you "
            "cannot play are outlined in grey.")
        ry = 0
        for para in RULES:
            n = surfer.label(para, 0, ry, INK, FONT_MID)
            n.set_wrap(700)
            rules_sv.add(n)
            ry += n.h + 16
        rules_bar = surfer.scrollbar(872, 100, 356)
        rules_g.add(rules_bar)
        rules_bar.callback = lambda pos: rules_sv.scroll_to(0, int(pos))
        rules_bar.set_range(ry, 356, 0)
        close_rules_b = surfer.button(140, 476, 140, 30, "close")
        rules_g.add(close_rules_b)

        ask_g = panel(332, 210, 360, 180)
        ask_g.add(surfer.label("You reached 700 km.", 360, 236, INK, FONT_MID))
        ask_g.add(surfer.label("Extend the hand to 1000?", 360, 268, INK,
                               FONT_MID))
        yes_b = surfer.button(360, 320, 120, 32, "extend")
        no_b = surfer.button(500, 320, 120, 32, "no, finish")
        ask_g.add(yes_b)
        ask_g.add(no_b)

        # The Coup Fourre is not ASKED any more. It used to stop the game
        # with a panel and two buttons, which is a modal interruption for a
        # move the player can simply make: while the offer stands, the safety
        # sits in your hand drawn in INVERSE VIDEO — the mark this game
        # already uses for a safety WON by Coup Fourre — and tapping it plays
        # it. Tapping anything else lets the hazard land.
        #
        # The engine is unchanged and still refuses to move the turn past an
        # unanswered offer (advance() raises); what changed is only who does
        # the answering and how they are asked. Nothing is asked.

        banner = surfer.label("", 700, MID_Y + 108, INK, FONT_BIG)
        banner.hidden = True
        root.add(banner)
        # `hidden` is write-only on a surfer node, so which panel is up has to
        # be REMEMBERED rather than read back off the tree — and one name is
        # the right model anyway: only one of these is ever open.
        self.pace = PILOT_PACE
        self.banner = 0
        self.panel = None      # `hidden` is write-only, so remember it

        def open_panel(which):
            self.panel = which
            score_g.hidden = which != "score"
            rules_g.hidden = which != "rules"
            ask_g.hidden = which != "ask"

        def close_panel(_v=None):
            open_panel(None)

        def say(a):
            say1.set_text(a)

        def flash(text, frames=110):
            banner.set_text(text)
            banner.hidden = False
            self.banner = frames

        # ------------------------------------------------------------- refresh
        def refresh():
            g = game
            hand_lbl.set_text("hand %d   %d cards left   target %d km"
                              % (g["hands"] + 1, len(g["deck"]), g["goal"]))
            for w in (0, 1):
                p = g["p"][w]
                s = strips[w]
                s["km"].set_text("%d" % p["km"])
                s["goal"].set_text("of %d km" % g["goal"])
                filled = 0
                if g["goal"]:
                    filled = (p["km"] * BAR_BLOCKS + g["goal"] - 1) // g["goal"]
                for i, b in enumerate(s["blocks"]):
                    b.hidden = i >= filled
                s["tally"].set_text("25x%d  50x%d  75x%d  100x%d  200x%d"
                                    % tuple(p["dist"]))
                s["total"].set_text("%d" % g["totals"][w])
                t, implied = road_face(p)
                if t is None:
                    s["battle"].clear("road")
                elif implied:
                    # dimmed, because no such card was played: it is Right of
                    # Way standing in for one, and "RW" is what the safety
                    # chip beside it is labelled
                    s["battle"].set(t, dim=True, caption="Go (RW)")
                else:
                    s["battle"].set(t)
                t = top(p["speed"])
                if t is None:
                    s["speed"].clear("limit")
                else:
                    s["speed"].set(t)
                # a safety won by Coup Fourre is shown in inverse video, which
                # is how the Palm marked it and how you count the 300s later
                for i, slot in enumerate(s["safe"]):
                    if i < len(p["safe"]):
                        slot.set(p["safe"][i],
                                 inverted=p["safe"][i] in p["coupset"])
                    else:
                        slot.clear()

            if g["deck"]:
                deck_slot.back(len(g["deck"]))
            else:
                deck_slot.clear()

            hand = game["p"][0]["hand"]
            my_turn = g["turn"] == 0 and not g["over"] and not g["ask_extension"]
            pend = pending_coup()
            if pend is not None:
                turn_lbl.set_text("your move")
            elif g["over"]:
                turn_lbl.set_text("hand over")
            elif my_turn:
                turn_lbl.set_text("your turn")
            else:
                turn_lbl.set_text("Pilot's turn")
            for i, slot in enumerate(hand_slots):
                if i < len(hand):
                    c = hand[i]
                    if pend is not None and c == pend["coup_offer"]:
                        # inverse video: the same mark this game puts on a
                        # safety already WON by Coup Fourre, so the card
                        # says what it would become
                        slot.set(c, inverted=True)
                    else:
                        playable = my_turn and legal(g, 0, c)
                        slot.set(c, dim=not playable)
                    slot.g.y_pos = HAND_Y - (14 if sel["i"] == i else 0)
                    picks[i].hidden = sel["i"] != i
                else:
                    slot.clear()
                    slot.g.hidden = True
                    picks[i].hidden = True
            place_badges(hand, my_turn, pend)

        def place_badges(hand, my_turn, pend):
            """The marks follow the card that is up, and only while there is
            a choice to make: not on the Pilot's turn, and not while a Coup
            Fourre is on the table — that question is answered by which CARD
            you touch, and a check mark offering to play one would be a
            second, contradicting way to answer it."""
            i = sel["i"]
            up = pend is None and my_turn and 0 <= i < len(hand)
            if not up:
                ok_badge.hidden = no_badge.hidden = bin_badge.hidden = True
                _view["badges"] = {"card": None, "right": None, "left": False}
                return
            playable = legal(game, 0, hand[i])
            x = HAND_X + i * (CW + HAND_GAP)
            y = HAND_Y - 14                 # the raise refresh() just applied
            # They STRADDLE the card's top edge rather than sitting inside
            # it. Two 30px marks in the corners of an 88px card cover both
            # sides of a 56px icon, and a picked-up card you can no longer
            # read is a poor trade for a mark saying what it does — while
            # the room above is free, and free precisely BECAUSE the card
            # you have picked up is the one that lifted out of the row.
            by = y - (BADGE // 2) - (HIT - BADGE) // 2
            right = ok_badge if playable else no_badge
            other = no_badge if playable else ok_badge
            right.x_pos, right.y_pos = x + CW - BADGE + 2 - (HIT - BADGE) // 2, by
            right.hidden = False
            other.hidden = True
            bin_badge.x_pos, bin_badge.y_pos = x - 2 - (HIT - BADGE) // 2, by
            bin_badge.hidden = not playable
            # `hidden` is write-only on a surfer node, so what the badges are
            # showing cannot be read back off the tree — the bar has the same
            # problem and answers it the same way, by saying what it drew.
            _view["badges"] = {"card": i, "right": "ok" if playable else "no",
                               "left": playable}

        _view["refresh"] = refresh

        # --------------------------------------------------------- narration
        def describe(ev):
            who = "You" if ev["who"] == 0 else "Pilot"
            c = ev["card"]
            if ev.get("discarded"):
                return "%s discarded %s." % (who, NAME[c])
            if ev["coup"] is not None:
                # the actor changes: the event is the hazard, but what just
                # happened on screen is the VICTIM answering it
                lead = ("Coup Fourre!" if ev["victim"] == 0
                        else "The Pilot slaps back:")
                return "%s %s answers %s." % (lead, NAME[ev["coup"]], NAME[c])
            if is_dist(c):
                return "%s drove %s km." % (who, NAME[c])
            if is_hazard(c):
                return "%s played %s." % (who, NAME[c])
            if is_safety(c):
                return "%s played %s." % (who, NAME[c])
            return "%s played %s." % (who, NAME[c])

        def coup_noise():
            play_notes((60, 64, 67, 72), 6, 0.5)
            flash("Coup Fourre!  +300")

        def after(ev):
            """Everything that follows one card being played, by either side:
            the noise, the narration, the trip check, and the turn.

            It stops dead at an unanswered Coup Fourre offer. The Pilot
            answers its own instantly; yours puts a panel up and the rest of
            this waits in `resume`, because the turn must not move while the
            question is on screen."""
            if ev is None:
                return
            # the hint is deliberately NOT set here: it describes whose turn it
            # is and what they can do, and the turn has not moved yet — set it
            # once at the bottom, or every line of advice is one move stale
            say(describe(ev))
            if is_hazard(ev["card"]) and not ev.get("discarded"):
                tone(38, 0.45, 260)
            elif is_safety(ev["card"]):
                tone(72, 0.3, 200)
            else:
                click(70 if is_dist(ev["card"]) else 58)

            if ev["coup_offer"] is not None:
                if ev["victim"] == 1:
                    take_coup(game, ev)        # the Pilot needs no asking
                    coup_noise()
                    say(describe(ev))
                else:
                    # Wait for the player, with no question on screen: the
                    # card is in their hand and it is lit.
                    refresh()
                    return
            resume(ev)

        def resume(ev):
            if ev["trip"] and check_trip(game, ev["who"]):
                if game["ask_extension"] == 0:
                    open_panel("ask")
                    refresh()
                    return
                if game["ask_extension"] == 1:
                    # the Pilot decides for itself, out loud
                    w = game["ask_extension"]
                    yes = ai_extends(game, w)
                    extend(game, w, yes)
                    if yes:
                        flash("Pilot extends to 1000")
                        say("Pilot reached 700 and extended to 1000 km.")
                if game["over"]:
                    hand_over()
                    return
            if game["over"]:
                hand_over()
                return
            advance(game, ev)
            if game["over"]:
                hand_over()
                return
            self.pace = PILOT_PACE
            refresh()

        # ---- the offer, and the two answers to it
        def pending_coup():
            """The unanswered offer, if it is YOURS. The Pilot answers its own
            the instant it is made, so this only ever describes the player."""
            ev = game["last"]
            if ev is not None and ev["coup_offer"] is not None and ev["victim"] == 0:
                return ev
            return None

        _view["pending_coup"] = pending_coup

        def resolve_coup(ev, take):
            if take:
                take_coup(game, ev)
                coup_noise()
                say(describe(ev))
            else:
                decline_coup(ev)
                say("%s stands." % NAME[ev["card"]])
            sel["i"] = -1
            resume(ev)

        # ------------------------------------------------------------ hand end
        def fill_score(rows, title):
            score_title.set_text(title)
            for i, (a, b, c) in enumerate(score_rows):
                if i < len(rows):
                    label, ya, pa = rows[i]
                    a.set_text(label)
                    b.set_text("%d" % ya)
                    c.set_text("%d" % pa)
                else:
                    a.set_text("")
                    b.set_text("")
                    c.set_text("")

        def show_score(_v=None):
            """The sheet mid-hand, which is the only way to see what your
            safeties and Coup Fourres are actually worth before the hand ends.
            Scored as if it stopped here — nobody has completed the trip, so
            the 400 and its friends are simply absent."""
            if game["over"] and game["rows"] is not None:
                # fill it again rather than trusting what hand_over left on the
                # labels: this is also the path a REPL poke arrives by
                fill_score(game["rows"], score_title_for(game))
                next_b.node.hidden = False
                close_score_b.node.hidden = game["game_over"] is None
                open_panel("score")
                return
            fill_score(score_hand(game, None), "Standing, hand %d"
                       % (game["hands"] + 1))
            next_b.node.hidden = True   # a widget has no .hidden of its own
            close_score_b.node.hidden = False
            open_panel("score")

        def score_title_for(g):
            if g["winner"] is None:
                return "Deck exhausted"
            return ("You completed the trip" if g["winner"] == 0
                    else "The Pilot completed the trip")

        def hand_over():
            g = game
            next_b.node.hidden = False
            # NO CLOSE between hands: the sheet's only way out is "next
            # hand", because closing it left a table nothing could
            # restart -- the hand is over, so no card is playable and
            # the one live control was behind the panel you just shut.
            # At the END OF THE GAME close comes back: "new game" is a
            # choice there, not the only move.
            close_score_b.node.hidden = g["game_over"] is None
            fill_score(g["rows"], score_title_for(g))
            if g["game_over"] is not None:
                if world_me:
                    best = max(g["totals"][0],
                               world["scores"].get(world_me, 0))
                    world["scores"][world_me] = best
                    self.ui.kv_set("high_scores", world["scores"],
                                   done=lambda err: None)
                    show_world()
                if g["game_over"] == 0:
                    score_title.set_text("You win the game!")
                    play_notes((60, 64, 67, 72, 76), 8, 0.5)
                elif g["game_over"] == 1:
                    score_title.set_text("Pilot wins the game!")
                    play_notes((67, 63, 60, 55), 9, 0.45)
                else:
                    score_title.set_text("Tie game!")
                next_b.label = "new game"
            else:
                next_b.label = "next hand"
                if g["winner"] == 0:
                    play_notes((60, 67, 72), 8, 0.45)
            open_panel("score")
            say("Hand %d over." % (g["hands"]))
            refresh()

        # --------------------------------------------------------------- input
        def tap_card(i):
            g = game
            hand = g["p"][0]["hand"]
            if i >= len(hand):
                return
            # An unanswered Coup Fourre comes FIRST, and it is answered by
            # which card you touch: the offered safety takes it, anything
            # else lets the hazard land. The turn is still the Pilot's at
            # this point, so this has to run before the turn guard below.
            ev = pending_coup()
            if ev is not None:
                resolve_coup(ev, hand[i] == ev["coup_offer"])
                return
            if g["over"] or g["ask_extension"] is not None or g["turn"] != 0:
                return
            if sel["i"] != i:
                sel["i"] = i
                c = hand[i]
                if legal(g, 0, c):
                    say("%s - tap again to play it, or tap the red X to throw "
                        "it away." % NAME[c])
                else:
                    say("%s cannot be played. Tap again to throw it away."
                        % NAME[c])
                click(96, 0.12)
                refresh()
                return
            do_default()

        def picked():
            """The card that is up, or None. Every action below starts here,
            because the badge you tapped and the card it belongs to can only
            disagree if something has gone wrong."""
            g = game
            if g["over"] or g["ask_extension"] is not None or g["turn"] != 0:
                return None
            hand = g["p"][0]["hand"]
            i = sel["i"]
            return hand[i] if 0 <= i < len(hand) else None

        def do_default():
            """The second tap, which is whatever the top-right badge shows:
            the play if there is one, and otherwise the bin. An unplayable
            card used to answer a second tap by repeating that it could not
            be played, which is a machine telling you what it will not do
            while the only thing you can do sits somewhere else."""
            c = picked()
            if c is None:
                return
            if not legal(game, 0, c):
                do_discard()
                return
            sel["i"] = -1
            ev = play(game, 0, c)
            if ev is None:
                # legal() said yes, so this is a bug rather than a move —
                # say so on the glass instead of dropping the tap.
                say("%s could not be played after all." % NAME[c])
                refresh()
                return
            after(ev)

        def do_discard():
            c = picked()
            if c is None:
                return
            sel["i"] = -1
            ev = discard(game, 0, c)
            click(50, 0.18)
            after(ev)

        for i, slot in enumerate(hand_slots):
            # the group is the ancestor of the card's rects, sprite and
            # labels, so one handler on it catches a tap anywhere on the card
            slot.g.on_touch = (lambda phase, x, y, n=i:
                               phase == surfer.TOUCH_UP and tap_card(n))

        def do_new_game(_v=None):
            new_game(game.get("level", 1))
            sel["i"] = -1
            close_panel()
            say("New game. Race the Pilot to 700 km.")
            self.pace = PILOT_PACE
            refresh()

        def do_next(_v=None):
            if game["game_over"] is not None:
                do_new_game()
                return
            new_hand()
            sel["i"] = -1
            close_panel()
            say("Hand %d." % (game["hands"] + 1))
            self.pace = PILOT_PACE
            refresh()

        LEVELS = ("easy", "medium", "brutal")

        def do_level(_v=None):
            game["level"] = (game["level"] + 1) % 3
            level_b.label = "pilot: %s" % LEVELS[game["level"]]

        new_b.callback = do_new_game
        next_b.callback = do_next
        close_score_b.callback = close_panel
        rules_b.callback = lambda _v: open_panel("rules")
        close_rules_b.callback = close_panel
        score_b.callback = show_score
        level_b.callback = do_level

        def do_extend(yes):
            close_panel()
            over = extend(game, 0, yes)
            if over or game["over"]:
                hand_over()
                return
            flash("Extended to 1000 km")
            advance(game, game["last"])
            self.pace = PILOT_PACE
            refresh()

        yes_b.callback = lambda _v: do_extend(True)
        no_b.callback = lambda _v: do_extend(False)

        # ---------------------------------------------------------- the frame
        def step():
            # the fanfare is a queue of notes counted down in frames, the same
            # trick parallax's death sigh uses — nothing here blocks
            for n in fanfare:
                n[0] -= 1
                if n[0] == 0:
                    tone(n[1], n[2], 220)
            while fanfare and fanfare[0][0] <= 0:
                fanfare.pop(0)

            if self.banner:
                self.banner -= 1
                if self.banner == 0:
                    banner.hidden = True

            if self.panel == "rules":
                # the bar and the flickable text are two views of one offset,
                # and either can move it, so it is polled rather than pushed
                rules_bar.set_range(ry, 356, rules_sv.scroll_offset()[1])

            g = game
            # An unanswered Coup Fourre STOPS THE PILOT'S CLOCK. Its turn has
            # not ended — `after` returns without advancing while the offer
            # stands — so without this the timer runs on and it plays again
            # 24 frames later, replacing `game["last"]` and taking the offer
            # with it: the safety lights up for four tenths of a second, and
            # then playing it is worth 100 as an ordinary safety instead of
            # 300 as the slap. This used to be covered by the panel guard
            # below, because the question used to BE a panel; the question is
            # now the lit card in your hand, and it needed to bring its half
            # of that guard with it.
            if (g["over"] or g["ask_extension"] is not None or g["turn"] != 1
                    or self.panel is not None
                    or pending_coup() is not None):
                return
            # the Pilot moves on a timer so you can see it happen
            self.pace -= 1
            if self.pace > 0:
                return
            self.pace = PILOT_PACE
            mv = ai_move(g, 1)
            if mv is None:
                finish(g, None)
                hand_over()
                return
            kind, c = mv
            ev = play(g, 1, c) if kind == "play" else discard(g, 1, c)
            if ev is None:                    # the AI proposed an illegal card
                ev = discard(g, 1, c)
            after(ev)

        self.step = step
        self.snd = snd
        new_game(1)
        say("Tap a card to pick it up, tap it again to play it.")
        refresh()

    # ------------------------------------------------------------- hooks
    def frame(self):
        return self.step()

    def activate(self):
        self.snd.unmute()

    def deactivate(self):
        self.snd.mute()

    def closing(self):
        self.snd.release()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Rally().present()
if __name__ == "__main__":
    ui.run_standalone()
