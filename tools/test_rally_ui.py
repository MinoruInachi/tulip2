"""Rally's hand, driven by taps: the two badges and the three ways out.

Run by `make test-rally-ui`. Like tools/test_crash.py this is EXEC'd at
the tulip prompt rather than run as a script — it drives the real app
through surfer's touch queue, so what is tested is what a finger does.
`make test-rally` is the other half and the more important one: it plays
whole games through the rules engine and never touches a pixel.

The hand is SET rather than dealt. What is under test is the interaction,
and a dealt hand does not reliably contain both a card you can play and
one you cannot — waiting for one that does would make a test that passes
for reasons it does not state.

What is checked, which is the whole of the interaction:

  * nothing is marked until you pick a card up.
  * an UNPLAYABLE card gets ONE mark, a red X on the right, and a second
    tap throws it away. It used to answer a second tap by repeating that
    it could not be played, with the only move available on the far side
    of the table.
  * a PLAYABLE card gets a green check on the right and a red X on the
    left, and a second tap plays it.
  * that left-hand X throws away a card you COULD have played — a real
    move in this game, and one with nowhere to live once the pile went.
  * the marks go when the card does, and are not up on the Pilot's turn.

And the Coup Fourre, which is the other thing that lives in your hand:

  * an unanswered offer STOPS THE PILOT'S CLOCK. It shipped not doing
    that. The Pilot's turn does not end while the offer stands, so its
    timer ran on and it played again 24 frames later — replacing
    `game["last"]` and taking the offer with it. The safety lit up for
    four tenths of a second and was then worth 100 as an ordinary
    safety instead of 300 as the slap. Waiting is what a player DOES
    with a question, so the test waits: two of the Pilot's turns.
  * tapping the lit safety takes it, and scores.

`hidden` is write-only on a surfer node, so none of this can be read back
off the tree: the app reports what it drew in `rally._view["badges"]`,
which is the answer taskbar.layout() gives to the same problem.
"""
import sys

import surfer

import ui

_t = sys.modules["tulip"]
HAND_X, HAND_GAP, CW, CH, HAND_Y = 20, 10, 88, 118, 412
BADGE, HIT = 30, 44
UNPLAYABLE, PLAYABLE = 0, 1        # the two indices the fixed hand puts up
_s = {"at": 0, "waited": 0, "fails": []}


def fail(msg):
    _s["fails"].append(msg)
    sys.stdout.write("FAIL: %s\n" % msg)


def check(what, got, want):
    if got != want:
        fail("%s: got %r, wanted %r" % (what, got, want))


def _tap(x, y):
    surfer._touch(x, y, surfer.TOUCH_DOWN)
    surfer._touch(x, y, surfer.TOUCH_UP)


def tap_card(i):
    """The BODY of the card, well below the badges — the top of a card
    that is up belongs to them, which is the point of them."""
    _tap(HAND_X + i * (CW + HAND_GAP) + CW // 2, HAND_Y + CH - 20)


def tap_left_badge(i):
    """Where place_badges puts it: straddling the card's top-left corner,
    which is why the y is ABOVE HAND_Y - 14 rather than inside the card."""
    _tap(HAND_X + i * (CW + HAND_GAP) - 2 + BADGE // 2, HAND_Y - 14)


def rally():
    return sys.modules["rally"]


def badges():
    return rally()._view["badges"]


def counts():
    g = rally().game
    return len(g["p"][0]["hand"]), len(g["discard"]), g["p"][0]["km"]


def my_turn():
    g = rally().game
    return g["turn"] == 0 and not g["over"] and not g["ask_extension"]


def deal_fixed():
    """A hand with a known playable card and a known unplayable one: no
    distance may be played before a Go, and a Go always may."""
    r = rally()
    hand = r.game["p"][0]["hand"]
    hand[:] = [r.D25, r.R_GO, r.D50, r.D25, r.R_GO, r.D75]
    ok = r.legal(r.game, 0, hand[PLAYABLE])
    no = r.legal(r.game, 0, hand[UNPLAYABLE])
    if not ok or no:
        fail("the fixed hand is not what the test assumes "
             "(playable=%s unplayable=%s)" % (ok, no))
    r.redraw()


# --------------------------------------------------------------- the steps
# Each returns True when it is done and the next one takes the following
# frame. A tap has to be followed by a frame either way: the app places
# the badges in its own refresh, which the tap runs.
def wait_turn():
    if my_turn():
        _s["waited"] = 0
        return True
    check("no marks on the Pilot's turn", badges()["card"], None)
    _s["waited"] += 1
    if _s["waited"] > 600:
        fail("the turn never came back")
        _s["at"] = len(STEPS)
    return False


def s_pick_unplayable():
    deal_fixed()
    check("nothing up before a tap", badges(),
          {"card": None, "right": None, "left": False})
    _s["was"] = counts()
    tap_card(UNPLAYABLE)
    return True


def s_unplayable_marks():
    check("an unplayable card is one X, on the right", badges(),
          {"card": UNPLAYABLE, "right": "no", "left": False})
    tap_card(UNPLAYABLE)              # ... and again is the bin
    return True


def s_unplayable_gone():
    held, disc, km = counts()
    check("a second tap discarded it", (held, disc),
          (_s["was"][0] - 1, _s["was"][1] + 1))
    check("...and drove nowhere", km, _s["was"][2])
    check("the marks went with the card", badges()["card"], None)
    if my_turn():
        fail("the turn did not pass after a discard")
    return True


def s_pick_playable():
    deal_fixed()
    _s["was"] = counts()
    _s["card"] = rally().game["p"][0]["hand"][PLAYABLE]
    tap_card(PLAYABLE)
    return True


def s_playable_marks():
    check("a playable card is a check and an X", badges(),
          {"card": PLAYABLE, "right": "ok", "left": True})
    tap_left_badge(PLAYABLE)          # the choice the pile used to be
    return True


def s_left_binned_it():
    held, disc, km = counts()
    check("the left X discarded it", (held, disc),
          (_s["was"][0] - 1, _s["was"][1] + 1))
    check("...rather than playing it", km, _s["was"][2])
    check("and it was the card that was up",
          rally().game["discard"][-1], _s["card"])
    check("the marks went", badges()["card"], None)
    return True


def s_play_it():
    deal_fixed()
    _s["was"] = counts()
    tap_card(PLAYABLE)
    tap_card(PLAYABLE)                # pick up and play, in one frame
    return True


def s_played():
    held, disc, _km = counts()
    check("a second tap played it", (held, disc),
          (_s["was"][0] - 1, _s["was"][1]))
    check("the marks went", badges()["card"], None)
    return True


# ------------------------------------------------------- the Coup Fourre
def s_offer():
    """Hold Right of Way, be rolling, and let the Pilot play a Stop."""
    r = rally()
    g = r.game
    if not r.rolling(g["p"][0]):
        g["p"][0]["battle"].append(r.R_GO)
    g["p"][0]["hand"][:] = [r.D25, r.S_ROW, r.D50, r.D75, r.D100, r.D200]
    g["p"][1]["hand"][:] = [r.H_STOP, r.D25, r.D50, r.D75, r.D100]
    g["turn"] = 1
    ev = r.play(g, 1, r.H_STOP)
    if ev is None or ev["coup_offer"] != r.S_ROW or ev["victim"] != 0:
        fail("the Pilot's Stop did not offer a Coup Fourre: %r" % (ev,))
        _s["at"] = len(STEPS)
    r.redraw()
    _s["waited"] = 0
    # stashed HERE rather than at the tap, so the step after this one
    # still has something to compare against when the offer went missing
    _s["coups"] = g["p"][0]["coups"]
    return True


def s_offer_waits():
    """The Pilot must not move while the question is unanswered. Two of
    its turns is long enough: it used to take exactly one."""
    r = rally()
    if r._view["pending_coup"]() is None:
        last = r.game["last"]
        fail("the offer vanished after %d frames — the Pilot played %s"
             % (_s["waited"], r.NAME[last["card"]]))
        return True
    check("no marks while the offer stands", badges()["card"], None)
    _s["waited"] += 1
    if _s["waited"] < 2 * r.PILOT_PACE + 10:
        return False
    tap_card(1)                       # the lit safety: take it
    return True


def s_coup_scored():
    r = rally()
    p = r.game["p"][0]
    check("the Coup Fourre was taken", p["coups"], _s["coups"] + 1)
    check("...and the safety is held", r.S_ROW in p["safe"], True)
    check("...marked as won by a slap", r.S_ROW in p["coupset"], True)
    coup_row = [row for row in r.score_hand(r.game, None)
                if row[0].startswith("Coup")]
    check("...and worth 300 on the sheet", coup_row[0][1],
          300 * p["coups"])
    return True


STEPS = (wait_turn, s_pick_unplayable, s_unplayable_marks,
         s_unplayable_gone,
         wait_turn, s_pick_playable, s_playable_marks, s_left_binned_it,
         wait_turn, s_play_it, s_played,
         wait_turn, s_offer, s_offer_waits, s_coup_scored)


def _run():
    if _s["at"] >= len(STEPS):
        sys.stdout.write("RALLY-UI %s\n"
                         % ("OK" if not _s["fails"] else "FAIL"))
        return False
    if STEPS[_s["at"]]():
        _s["at"] += 1
    return True


ui.start("rally")
_t.app_frame = _run
