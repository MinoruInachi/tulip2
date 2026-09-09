"""Solitaire's stock and waste, driven headlessly: the packet, the pass,
and the undo. `make test-solitaire`.

EXEC'd at the tulip prompt like tools/test_rally_ui.py, because the moves
close over the sprites and the check that matters here is read off the
FRAMEBUFFER — this bug was a screen that drew a plausible table and lied
about it, and nothing short of the pixels catches that.

The report: "I have played fifty games and won two", from somebody who
could not say what was wrong, and then "when the remaining cards are not
a multiple of three you should end up with just two cards before you
cycle through the deck again". The deal DID hand out two. The waste fanned
`col[-3:]` whatever had happened, so a two-card packet drew as three with
a card of the previous packet fanned beside it, playing the top of a fan
spread the two under it out with a third, and draw-1 fanned three too. A
draw-3 player counts where the packets fall; a screen that hides the
boundaries takes the game away with nothing looking broken.

What is checked, in klondike at draw 3 on a stock the test sets up
itself (23 cards, so the last packet is short):

  * a deal turns the top three as a PACKET — the third card down is the
    one you play — and fans exactly three, on screen.
  * the eighth deal turns the two that are left and fans TWO: the third
    fan slot is felt, not a card.
  * recycling puts the stock back in its original order, so the second
    pass surfaces the same cards in the same order. That is the rule,
    and the one draw-3 planning depends on.
  * playing from the waste shrinks the fan 3 -> 2 -> 1, and played out
    it shows the card underneath as a single.
  * UNDO of a deal restores the stock's ORDER — it used to put the packet
    back reversed, so redealing surfaced a different card — and undo of a
    recycle restores the waste, where it used to do nothing at all.
  * draw 1 fans one.

And the shuffle: every card lands in every position at the uniform rate
(a chi-square over 52x52 from the app's own new_game, under the
interpreter the app runs on), and no two deals repeat.
"""
import sys

import surfer

import ui

_t = sys.modules["tulip"]
_s = {"at": 0, "fails": []}


def fail(msg):
    _s["fails"].append(msg)
    sys.stdout.write("FAIL: %s\n" % msg)


def check(what, got, want):
    if got != want:
        fail("%s: got %r, wanted %r" % (what, got, want))


def sol():
    return sys.modules["solitaire"]


def px(x, y):
    b = surfer.fb_read(x, y, 1, 1)
    return (b[0], b[1], b[2])


def is_felt(x, y):
    """The felt is a flat green; a card face is white-ish paper with
    printing on it. Anything with red or blue near green is not felt."""
    r, g, b = px(x, y)
    return g > r + 30 and g > b + 30


def fan_slot_felt(k):
    """Is the k-th fan slot of the waste (0-based) showing FELT? A fanned
    card sits 20px right of the one under it, so the strip of the k-th
    slot that no earlier card covers is x in [wx + 20k + CARD_W - 20,
    wx + 20k + CARD_W). Sampled well inside that strip, mid-card."""
    m = sol()
    wx = m.pile_x(m.P_WASTE)
    x = wx + 20 * k + m.CARD_W - 8
    y = m.TOP + m.CARD_H // 2
    return is_felt(x, y)


def stock():
    return list(sol().piles[sol().P_STOCK])


def waste():
    return list(sol().piles[sol().P_WASTE])


def deal():
    sol()._view["deal"]()


# ------------------------------------------------------------------ steps
def s_setup():
    m = sol()
    check("klondike", m.stats["game"], "klondike")
    check("draw 3", m.stats["draw"], 3)
    check("24 in the stock after the deal", len(stock()), 24)
    # 23, so the last packet of a pass is two cards. do_move does not
    # check legality, which is what lets the test put the table where it
    # wants it.
    m._view["move"](m.P_STOCK, m.P_TAB, 1)
    check("23 in the stock", len(stock()), 23)
    _s["s"] = stock()
    return True


def s_first_packet():
    s = _s["s"]
    deal()
    check("three came off", len(stock()), 20)
    check("top of the waste is the THIRD card down", waste()[-1], s[-3])
    check("...over the second", waste()[-2], s[-2])
    check("...over the first", waste()[-3], s[-1])
    check("fan is 3", sol().waste_fan(), 3)
    return True


def s_first_packet_drawn():
    # a frame has composed since the deal
    check("slot 3 shows a card", fan_slot_felt(2), False)
    check("slot 2 shows a card", fan_slot_felt(1), False)
    return True


def s_short_packet():
    s = _s["s"]
    for _ in range(6):
        deal()
    check("two left", len(stock()), 2)
    check("the seventh packet's top is s[2]", waste()[-1], s[2])
    deal()
    check("stock empty", len(stock()), 0)
    check("top is the first card of the stock", waste()[-1], s[0])
    check("...over the second", waste()[-2], s[1])
    check("fan is TWO", sol().waste_fan(), 2)
    return True


def s_short_packet_drawn():
    check("slot 2 shows a card", fan_slot_felt(1), False)
    check("slot 3 is FELT", fan_slot_felt(2), True)
    return True


def s_recycle():
    m = sol()
    s = _s["s"]
    _s["w"] = waste()
    deal()                                   # empty stock: turn it over
    check("recycle counted a pass", m.stats["deals"], 1)
    check("waste empty", len(waste()), 0)
    check("fan is 0", m.waste_fan(), 0)
    check("THE STOCK IS BACK IN ITS ORIGINAL ORDER", stock(), s)
    return True


def s_undo_recycle():
    m = sol()
    m._view["undo"]()
    check("undo of a recycle: waste back", waste(), _s["w"])
    check("...stock empty again", len(stock()), 0)
    check("...fan back to 2", m.waste_fan(), 2)
    check("...pass uncounted", m.stats["deals"], 0)
    deal()                                   # and forward again
    check("recycled again", stock(), _s["s"])
    return True


def s_second_pass():
    s = _s["s"]
    deal()
    check("second pass surfaces the same card", waste()[-1], s[-3])
    return True


def s_undo_deal():
    m = sol()
    before_s, before_w = stock(), waste()
    deal()
    top1 = waste()[-1]
    m._view["undo"]()
    check("undo of a deal: stock ORDER restored", stock(), before_s)
    check("...waste restored", waste(), before_w)
    check("...fan restored", m.waste_fan(), 3)
    deal()
    check("redealing surfaces the SAME card", waste()[-1], top1)
    return True


def s_play_shrinks():
    m = sol()
    check("fan 3 to start", m.waste_fan(), 3)
    m._view["move"](m.P_WASTE, m.P_TAB + 1, 1)
    check("played one: fan 2", m.waste_fan(), 2)
    m._view["move"](m.P_WASTE, m.P_TAB + 1, 1)
    check("played two: fan 1", m.waste_fan(), 1)
    m._view["move"](m.P_WASTE, m.P_TAB + 1, 1)
    check("packet played out: the card under shows as a single",
          m.waste_fan(), 1)
    check("...and it is the previous packet's top", waste()[-1], _s["s"][-3])
    m._view["undo"]()
    check("undo puts the fan back", m.waste_fan(), 1)
    m._view["undo"]()
    check("...to 2", m.waste_fan(), 2)
    return True


def s_played_drawn():
    check("slot 2 shows a card", fan_slot_felt(1), False)
    check("slot 3 is FELT after a play", fan_slot_felt(2), True)
    return True


def s_draw_one():
    m = sol()
    m.stats["draw"] = 1
    deal()
    check("draw 1 turns one", len(stock()), len(_s["s"]) - 6 - 1)
    check("draw 1 fans ONE", m.waste_fan(), 1)
    return True


def s_draw_one_drawn():
    check("slot 1 shows a card", fan_slot_felt(0), False)
    check("slot 2 is FELT at draw 1", fan_slot_felt(1), True)
    return True


def s_shuffle():
    """The deal, N times, under the interpreter the app runs on."""
    m = sol()
    N, C = 800, m.N_CARDS
    counts = [[0] * C for _ in range(C)]
    seen = set()
    for _ in range(N):
        m._view["new_game"]()
        order = []
        for p in range(m.P_TAB + 7):
            order.extend(m.piles[p])
        seen.add(tuple(order))
        for pos, c in enumerate(order):
            counts[c][pos] += 1
    exp = N / C
    chi = 0.0
    for c in range(C):
        for pos in range(C):
            chi += (counts[c][pos] - exp) ** 2 / exp
    # 51*51 = 2601 degrees of freedom, sd ~72: 2900 is four sd out
    sys.stdout.write("shuffle: chi2 %.0f over 2601 dof, %d/%d deals distinct\n"
                     % (chi, len(seen), N))
    check("every card lands everywhere at the uniform rate",
          chi < 2900, True)
    check("no deal repeats", len(seen), N)
    return True


def s_done():
    # the verdict goes BEFORE the quit: the host ends a scripted run the
    # frame the app hands the screen back, so nothing after it runs
    sys.stdout.write("SOLITAIRE %s\n"
                     % ("OK" if not _s["fails"] else "FAIL"))
    sol()._view["app"].ui.quit()
    return True


STEPS = (s_setup, s_first_packet, s_first_packet_drawn, s_short_packet,
         s_short_packet_drawn, s_recycle, s_undo_recycle, s_second_pass,
         s_undo_deal, s_play_shrinks, s_played_drawn, s_draw_one,
         s_draw_one_drawn, s_shuffle, s_done)


def _run():
    if _s["at"] >= len(STEPS):
        return False
    try:
        if STEPS[_s["at"]]():
            _s["at"] += 1
    except Exception as e:
        fail("%s raised %r" % (STEPS[_s["at"]].__name__, e))
        _s["at"] = len(STEPS) - 1          # straight to the verdict
    return True


ui.start("solitaire")
_t.app_frame = _run
