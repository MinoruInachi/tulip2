"""Headless test of Rally 1000's rules engine: play whole games, fast.

Run by `make test-rally`. The UI is a view of `rally.game`, and every rule
is a function of that dict, so this drives the same code the screen drives
— no shadow implementation — and checks the things a screenshot cannot:

  * the 101 cards are CONSERVED. Every card is in exactly one place at
    every moment (deck, discard, a hand, a battle/speed pile, a safety
    area) or it has been double-played, which is the classic card-game
    bug and the one that is invisible until someone counts;
  * hands TERMINATE. Once the deck is empty a hand ends the moment the
    player to move has no legal play, and "no legal play" has to actually
    become true — an off-by-one in `legal` gives an infinite game, which
    on a screen just looks like a Pilot that stopped thinking;
  * no rule is broken in play: nobody drives past the target, past a
    speed limit, or plays a third 200; nobody moves without a Go; no
    hazard lands on a player holding its safety;
  * the score sheet ADDS UP, and each bonus only ever goes to a player
    who earned it.

Both sides are the app's own AI, so this exercises `ai_move` too — an AI
that proposes an illegal card would fail the legality assert rather than
being quietly swallowed by the UI's fallback.

Prints OK or FAIL and exits non-zero on failure.
"""
import sys

import surfer

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-46s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


# The app builds its scene at import, so there has to be a screen. Nothing
# here looks at it.
surfer.init(1024, 600)

import rally                              # noqa: E402  -- builds on import

R = rally
G = rally.game

TOTAL_CARDS = sum(R.COUNTS)


def census(g):
    """Every card in the game, wherever it is."""
    n = 0
    for pile in (g["deck"], g["discard"]):
        n += len(pile)
    for p in g["p"]:
        n += len(p["hand"]) + len(p["battle"]) + len(p["speed"]) \
            + len(p["safe"])
    return n


def dist_cards(p):
    return sum(p["dist"])


def full_census(g):
    """...including the distance cards, which leave the piles for a tally
    (the UI shows counts, not a fan) and so have to be counted separately
    or the conservation check would report a leak every time anyone moved."""
    return census(g) + dist_cards(g["p"][0]) + dist_cards(g["p"][1])


def play_hand(g, guard=4000):
    """Drive both sides with the app's AI until the hand ends. Returns the
    number of moves, or raises on a rule violation."""
    moves = 0
    while not g["over"]:
        moves += 1
        if moves > guard:
            raise AssertionError("hand did not end after %d moves" % guard)
        who = g["turn"]
        mv = R.ai_move(g, who)
        assert mv is not None, "AI had nothing to do with cards in hand"
        kind, c = mv
        if kind == "play":
            assert R.legal(g, who, c), \
                "AI proposed an illegal %s" % R.NAME[c]
            before = g["p"][who]["km"]
            ev = R.play(g, who, c)
            assert ev is not None
            # A Coup Fourre is offered, not taken — the app asks you. Both
            # sides take it here (it is always the better move), which is
            # also what checks that `advance` refuses to move past an
            # offer nobody answered.
            if ev["coup_offer"] is not None:
                assert R.is_hazard(c)
                R.take_coup(g, ev)
                assert ev["coup"] is not None
            me = g["p"][who]
            if R.is_dist(c):
                assert me["km"] <= g["goal"], "drove past the target"
                assert me["km"] == before + R.KM[c]
                assert me["dist"][R.D200] <= R.MAX_200, "a third 200"
            if R.is_hazard(c) and ev["coup"] is None:
                victim = g["p"][1 - who]
                assert R.SAFETY[c] not in victim["safe"], \
                    "hazard landed on a protected player"
        else:
            ev = R.discard(g, who, c)
            assert ev is not None

        assert full_census(g) == TOTAL_CARDS, \
            "cards leaked: %d of %d" % (full_census(g), TOTAL_CARDS)

        if ev["trip"] and R.check_trip(g, who):
            if g["ask_extension"] is not None:
                w = g["ask_extension"]
                R.extend(g, w, R.ai_extends(g, w))
        if not g["over"]:
            R.advance(g, ev)
    return moves


def check_scores(g):
    rows = g["rows"]
    hand = rows[-2]
    body = rows[:-2]
    for i in (1, 2):
        s = sum(r[i] for r in body)
        if s != hand[i]:
            return "hand total %d != %d" % (hand[i], s)
    w = g["winner"]
    for label, a, b in body:
        if label in ("Trip Complete (400)", "Delayed Action (300)",
                     "Safe Trip (300)", "Extension (200)", "Shutout (500)"):
            if w != 0 and a:
                return "%s scored by a non-winner" % label
            if w != 1 and b:
                return "%s scored by a non-winner" % label
    for i, p in enumerate(g["p"]):
        want = 100 * len(p["safe"]) + (300 if len(p["safe"]) == 4 else 0)
        got = body[1][1 + i] + body[2][1 + i]
        if want != got:
            return "safeties %d != %d" % (got, want)
    return None


# ---- one hand, inspected closely -----------------------------------------
R.new_game(2)
check("a fresh deal is 101 cards", full_census(G) == TOTAL_CARDS,
      "%d" % full_census(G))
check("six cards each, seven to the player to move",
      len(G["p"][G["turn"]]["hand"]) == 7
      and len(G["p"][1 - G["turn"]]["hand"]) == 6,
      "%d/%d" % (len(G["p"][0]["hand"]), len(G["p"][1]["hand"])))

err = None
try:
    play_hand(G)
except AssertionError as e:
    err = str(e)
check("one hand plays to the end", err is None, err or "")
check("the hand scored", G["rows"] is not None)
if G["rows"] is not None:
    check("the score sheet adds up", check_scores(G) is None,
          check_scores(G) or "")


# ---- the rules that are easiest to get wrong, set up by hand -------------
def board(level=1):
    R.new_game(level)
    g = R.game
    for p in g["p"]:
        del p["hand"][:]
    return g


g = board()
me = g["p"][0]
me["hand"].extend([R.D25, R.R_GO])
check("no distance before a Go", not R.legal(g, 0, R.D25))
R.play(g, 0, R.R_GO)
check("distance after a Go", R.legal(g, 0, R.D25))

g = board()
g["p"][0]["battle"].append(R.R_GO)
g["p"][0]["speed"].append(R.H_LIMIT)
g["p"][0]["hand"].extend([R.D25, R.D75, R.R_END])
check("a speed limit allows 25", R.legal(g, 0, R.D25))
check("a speed limit refuses 75", not R.legal(g, 0, R.D75))
R.play(g, 0, R.R_END)
check("end of limit frees 75", R.legal(g, 0, R.D75))

g = board()
g["p"][0]["battle"].append(R.R_GO)
g["p"][0]["km"] = 675
g["p"][0]["hand"].extend([R.D25, R.D50])
check("you may land on 700 exactly", R.legal(g, 0, R.D25))
check("you may not drive past it", not R.legal(g, 0, R.D50))

g = board()
g["p"][0]["battle"].append(R.R_GO)
g["p"][0]["dist"][R.D200] = 2
g["p"][0]["hand"].append(R.D200)
check("only two 200s a hand", not R.legal(g, 0, R.D200))

# EVERY hazard must be answerable by its own remedy, checked as a loop
# rather than one case at a time. Written after shipping a `legal` in which
# Go — which is BOTH the remedy for Stop and the card you need after every
# other remedy — was only ever treated as the second of those, so a Stop
# could not be cleared by either side at all. One case at a time is exactly
# how that survives: four of the five worked.
for haz in (R.H_GAS, R.H_FLAT, R.H_CRASH, R.H_STOP, R.H_LIMIT):
    rem = R.REMEDY[haz]
    g = board()
    p = g["p"][0]
    (p["speed"] if haz == R.H_LIMIT else p["battle"]).append(haz)
    p["hand"].append(rem)
    check("%s is answered by %s" % (R.NAME[haz], R.NAME[rem]),
          R.legal(g, 0, rem))
    R.play(g, 0, rem)
    # ...and Go is also the card that gets you moving again, so after IT
    # the car rolls; after any other remedy you still need one
    check("...and %s leaves you %s" % (R.NAME[rem],
                                       "rolling" if rem == R.R_GO
                                       else "needing a Go"),
          R.rolling(p) == (rem == R.R_GO))

# and a Go is still not worth stacking on a Go
g = board()
g["p"][0]["battle"].append(R.R_GO)
g["p"][0]["hand"].append(R.R_GO)
check("a Go on a Go is refused", not R.legal(g, 0, R.R_GO))

g = board()
g["p"][1]["battle"].append(R.R_GO)
g["p"][0]["hand"].append(R.H_CRASH)
check("a hazard needs a rolling victim", R.legal(g, 0, R.H_CRASH))
g["p"][1]["safe"].append(R.S_ACE)
check("...who is not already immune", not R.legal(g, 0, R.H_CRASH))

g = board()
g["p"][0]["safe"].append(R.S_ROW)
check("right of way IS a go", R.rolling(g["p"][0]))
g["p"][1]["hand"].extend([R.H_STOP, R.H_LIMIT])
check("right of way refuses a stop", not R.legal(g, 1, R.H_STOP))
check("right of way refuses a speed limit", not R.legal(g, 1, R.H_LIMIT))

# What the ROAD SLOT shows, which is a rule and not a drawing decision: a
# car driving at 125 km beside an empty road slot is the screen
# contradicting itself, and that is what it was reported as.
#
# Note every `board()` resets the one module-level `game` — the app has
# exactly one, on purpose — so a check that needs a board of its own has
# to take it BEFORE poking at the last one, not in the middle.
g = board()
g["p"][0]["safe"].append(R.S_ROW)
check("right of way puts an implied Go on the road",
      R.road_face(g["p"][0]) == (R.R_GO, True))
g["p"][0]["battle"].append(R.R_GAS)          # remedied, still rolling on RW
check("...still implied after a remedy",
      R.road_face(g["p"][0]) == (R.R_GO, True))
g["p"][0]["battle"].append(R.H_GAS)          # ...and a real hazard wins
check("...but a hazard is never hidden by it",
      R.road_face(g["p"][0]) == (R.H_GAS, False))

g = board()
check("a stopped car shows nothing", R.road_face(g["p"][0]) == (None, False))
g["p"][0]["battle"].append(R.R_GO)
check("a real Go is shown as itself",
      R.road_face(g["p"][0]) == (R.R_GO, False))

# The Coup Fourre has the most moving parts of any rule here, and it is
# OFFERED rather than taken: playing the game's best move for the player
# is exactly the thing they asked not to happen.
g = board()
g["p"][0]["battle"].append(R.R_GO)
g["p"][1]["hand"].append(R.H_CRASH)
g["p"][0]["hand"].append(R.S_ACE)
g["turn"] = 1
ev = R.play(g, 1, R.H_CRASH)
check("a coup fourre is OFFERED, not taken",
      ev is not None and ev["coup_offer"] == R.S_ACE and ev["coup"] is None)
check("...to the victim", ev["victim"] == 0)
check("...and until it is answered the hazard is real",
      R.top(g["p"][0]["battle"]) == R.H_CRASH and not R.rolling(g["p"][0]))
stuck = False
try:
    R.advance(g, ev)
except ValueError:
    stuck = True
check("...and the game will not move past the question", stuck)

R.take_coup(g, ev)
check("taking it is reported", ev["coup"] == R.S_ACE)
check("...the hazard is gone", R.top(g["p"][0]["battle"]) == R.R_GO)
check("...the safety is held", R.S_ACE in g["p"][0]["safe"])
check("...and scores 300", g["p"][0]["coups"] == 1)
check("...and it is marked as a slap, for the inverse video",
      g["p"][0]["coupset"] == [R.S_ACE])
R.advance(g, ev)
check("...and the turn is the victim's", g["turn"] == 0)

# declining: the hazard stands, the safety stays in hand, and it can still
# be played the ordinary way on your own turn for 100 instead of 300
g = board()
g["p"][0]["battle"].append(R.R_GO)
g["p"][1]["hand"].append(R.H_CRASH)
g["p"][0]["hand"].append(R.S_ACE)
g["turn"] = 1
ev = R.play(g, 1, R.H_CRASH)
R.decline_coup(ev)
check("declining leaves the hazard standing",
      R.top(g["p"][0]["battle"]) == R.H_CRASH)
check("...and the safety in hand", R.S_ACE in g["p"][0]["hand"])
check("...and scores nothing", g["p"][0]["coups"] == 0)
R.advance(g, ev)
check("...and the turn passes normally", g["turn"] == 0)
check("...and the safety still cancels it later",
      R.legal(g, 0, R.S_ACE) and R.play(g, 0, R.S_ACE) is not None
      and R.top(g["p"][0]["battle"]) == R.R_GO
      and g["p"][0]["coupset"] == [])

# a safety played onto its own hazard cancels it, and does not end the turn
g = board()
g["p"][0]["battle"].append(R.H_GAS)
g["p"][0]["hand"].append(R.S_TANK)
ev = R.play(g, 0, R.S_TANK)
check("a safety cancels the hazard it answers",
      R.top(g["p"][0]["battle"]) is None)
check("...and does not end the turn", ev["ends"] is False)

g = board()
g["p"][0]["speed"].append(R.H_LIMIT)
g["p"][0]["hand"].append(R.S_ROW)
R.play(g, 0, R.S_ROW)
check("right of way clears a standing speed limit",
      R.top(g["p"][0]["speed"]) is None)


# ---- and then a lot of games, because rare states are where rules die ----
GAMES = 40
worst = 0
hands = 0
wins = [0, 0, 0]
err = None
score_err = None
for n in range(GAMES):
    R.new_game(1 + (n % 2))            # medium and brutal alternating
    g = R.game
    try:
        while g["game_over"] is None:
            m = play_hand(g)
            worst = max(worst, m)
            hands += 1
            bad = check_scores(g)
            if bad and score_err is None:
                score_err = bad
            if full_census(g) != TOTAL_CARDS:
                raise AssertionError("cards leaked at hand end")
            if g["game_over"] is None:
                R.new_hand()
    except AssertionError as e:
        err = "game %d: %s" % (n, e)
        break
    w = g["game_over"]
    wins[w if w >= 0 else 2] += 1

check("%d games play to a winner" % GAMES, err is None, err or "")
check("...and every hand scored consistently", score_err is None,
      score_err or "")
check("...in a sane number of hands", 0 < hands < GAMES * 40,
      "%d hands, worst hand %d moves" % (hands, worst))
check("...with neither side always winning",
      wins[0] > 0 and wins[1] > 0,
      "you %d, pilot %d, tied %d" % (wins[0], wins[1], wins[2]))

print()
print("%d games, %d hands, longest hand %d moves" % (GAMES, hands, worst))
print("wins: you %d  pilot %d  tied %d" % (wins[0], wins[1], wins[2]))

if fails:
    print("\nFAIL: %d" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("\nOK")
