"""vpad — an on-glass gamepad for a machine whose glass is the input.

A d-pad bottom-left and the four face buttons bottom-right, drawn by the
machine itself over whatever app is running, feeding `surfer.pad(0)`
exactly the way the web build's DOM pad does — the HARDWARE source, so
surfer's keyboard map still ORs in and nothing downstream can tell any
of the three pads apart. Toggled from the task bar's pad button, which
only exists where `surfer.screen_keyboard()` says the platform's input
IS the glass (iOS today).

Decisions, each carrying a scar from elsewhere in the tree:

- INPUT IS POLLED from `surfer.touches()`, never taken through node
  handlers. A d-pad is not four buttons: bits come from where the finger
  IS, so rolling from up to up-right must be a move rather than a
  release and a press — which is a per-frame question about contacts,
  pixie's gesture rule. The rects still swallow the taps that land on
  them, which is right: the pad is opaque chrome, and a tap on it is not
  also a tap on the game under it.
- IT DRAWS WITH RECTS AND LABELS, no baked art. The whole point of the
  overlay is to cost nothing when it is off and to be cheap to destroy;
  eleven rects and four labels out of the node pool beat images nobody
  frees. Pressed state is `set_color` on those rects — legal, they are
  rects (rally's rule).
- FEEDS CROSS INTO THE VM ONLY ON CHANGE — the web pad's rule. A finger
  resting on A costs nothing per frame.
- `ui._front_overlay` keeps it above apps that start after it was shown;
  quitting the overlay puts the pad's bits back to zero, because a pad
  stuck on is worse than no pad (the web build's release lesson).
"""

import surfer
import ui

SIZE = 148              # the d-pad square, the web pad's number
ARM = 48                # cross arm thickness
BTN = 56                # face button square: 8.4 mm on the panel
GAP = 10                # between face buttons
MARGIN = 14             # in from the app area's corners

# colours (RGB565): a dark plate that reads on anything, lit arms/keys
_PLATE = 0x2124         # near-black slate
_INK = 0x6B6D           # resting grey
_LIT = 0xDF3E           # pressed: pale blue-white

_g = [None]             # the overlay group, None while hidden
_sent = [0, 0]          # last dpad / button bits fed to the pad
_parts = [None]         # {bit: [rects]} for the pressed repaint, split
                        # dpad (keys "d1".."d8") and buttons ("b1".."b8")


def on():
    return _g[0] is not None


def toggle():
    hide() if on() else show()


def show():
    if on():
        return
    g = surfer.group(0, 0)
    parts = {}

    def rect(x, y, w, h, c):
        r = surfer.rect(int(x), int(y), int(w), int(h), c)
        g.add(r)
        return r

    # the d-pad: a cross of two plates with four arm marks on it
    dx = MARGIN
    dy = ui.APP_H - MARGIN - SIZE
    mid = (SIZE - ARM) // 2
    rect(dx + mid, dy, ARM, SIZE, _PLATE)
    rect(dx, dy + mid, SIZE, ARM, _PLATE)
    m = 12               # arm mark inset
    parts["d1"] = [rect(dx + mid + m, dy + m, ARM - 2 * m, ARM - 2 * m, _INK)]
    parts["d2"] = [rect(dx + mid + m, dy + SIZE - ARM + m,
                        ARM - 2 * m, ARM - 2 * m, _INK)]
    parts["d4"] = [rect(dx + m, dy + mid + m, ARM - 2 * m, ARM - 2 * m, _INK)]
    parts["d8"] = [rect(dx + SIZE - ARM + m, dy + mid + m,
                        ARM - 2 * m, ARM - 2 * m, _INK)]

    # the face buttons: SNES compass, X north Y west A east B south —
    # the vocabulary every app already reads (nes uses X/Y for
    # START/SELECT), so no fifth button is invented here either
    span = BTN * 3 + GAP * 2
    bx = ui.W - MARGIN - span
    by = ui.APP_H - MARGIN - span
    for key, cx, cy, name in (
            ("b4", 1, 0, "X"), ("b8", 0, 1, "Y"),
            ("b1", 2, 1, "A"), ("b2", 1, 2, "B")):
        x = bx + cx * (BTN + GAP)
        y = by + cy * (BTN + GAP)
        r = rect(x, y, BTN, BTN, _PLATE)
        lb = surfer.label(name, 0, int(y + (BTN - 22) // 2), _INK,
                          ui.FONT_MID)
        g.add(lb)
        lb.x_pos = int(x + (BTN - lb.w) // 2)   # centre by MEASURING
        parts[key] = [r]

    surfer.screen().add(g)
    _g[0] = g
    _parts[0] = parts
    _sent[0] = _sent[1] = 0
    ui._overlay[0] = g
    ui._overlay_tick[0] = tick


def hide():
    if not on():
        return
    ui._overlay[0] = None
    ui._overlay_tick[0] = None
    # the pad must not stay stuck on whatever was held at the moment the
    # chrome vanished
    if _sent[0]:
        surfer.pad(0).set_dpad(0)
    if _sent[1]:
        surfer.pad(0).set_buttons(0)
    _sent[0] = _sent[1] = 0
    _g[0].destroy()
    _g[0] = None
    _parts[0] = None


def tick():
    """Poll the glass, feed the pad. Runs from ui.tick() while shown."""
    d = 0
    b = 0
    dx = MARGIN
    dy = ui.APP_H - MARGIN - SIZE
    span = BTN * 3 + GAP * 2
    bx = ui.W - MARGIN - span
    by = ui.APP_H - MARGIN - span
    half = SIZE / 2
    for _id, x, y in surfer.touches():
        # the d-pad is ONE surface: bits from where the finger is, so a
        # roll is a move and a diagonal is two thresholds crossed at once
        nx = (x - (dx + half)) / half
        ny = (y - (dy + half)) / half
        if -1.2 <= nx <= 1.2 and -1.2 <= ny <= 1.2 \
                and nx * nx + ny * ny >= 0.09:
            if ny < -0.35:
                d |= 1
            if ny > 0.35:
                d |= 2
            if nx < -0.35:
                d |= 4
            if nx > 0.35:
                d |= 8
        # the buttons are four independent squares so two thumbs chord
        for bit, cx, cy in ((4, 1, 0), (8, 0, 1), (1, 2, 1), (2, 1, 2)):
            px = bx + cx * (BTN + GAP)
            py = by + cy * (BTN + GAP)
            if px <= x < px + BTN and py <= y < py + BTN:
                b |= bit
    if d != _sent[0]:
        _relight("d", _sent[0], d)
        _sent[0] = d
        surfer.pad(0).set_dpad(d)
    if b != _sent[1]:
        _relight("b", _sent[1], b)
        _sent[1] = b
        surfer.pad(0).set_buttons(b)


def _relight(kind, was, now):
    parts = _parts[0]
    if not parts:
        return
    # what "released" looks like differs: a d-pad arm rests as an INK
    # mark on its plate, a face button rests as the plate itself
    rest = _INK if kind == "d" else _PLATE
    for bit in (1, 2, 4, 8):
        if (was ^ now) & bit:
            for r in parts.get(kind + str(bit), ()):
                r.set_color(_LIT if now & bit else rest)
                r.damage()
