# Fontshow — every font this Tulip 5 build can draw, one line each.
# `import fontshow` at the REPL; arrows or the on-screen buttons page.
#
# The list comes from surfer.fonts(), which names every face baked into
# the library — the UI faces, the Kenney pixel fonts, the Adobe X11 BDFs.
# tulip5 bakes no fonts of its own, so a face added to surfer's TTF_NAMES
# shows up here with no edit.
#
# Every number on screen is measured: cell size comes from the Font
# object, row height from the label node, and the sample string steps
# down a ladder until it actually fits the column — which is why
# kpixel64 and helvR08 can share a layout.
#
# The mono/proportional split is load-bearing, not decoration: a textgrid
# sizes its cell from 'M', so surfer now refuses a proportional face
# outright. The console-geometry column tells you what each mono face
# would give you as a terminal at this resolution.
import sys

import surfer

import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H
TOP = 46
PAD = 12
GAP = 6
NAME_X, META_X, SAMP_X = 0, 104, 272
SAMP_W = W - 2 * PAD - SAMP_X
UI = "helvR08"                # tulip5's small face; the list is set in it
UI_H = 12

# ---- the house purple (same family as gamma9001 / voices) ----
C_BG = surfer.rgb(26, 18, 38)
C_TOP = surfer.rgb(68, 52, 101)
C_PANEL = surfer.rgb(45, 33, 74)
C_TEXT = surfer.rgb(232, 224, 244)
C_DIM = surfer.rgb(202, 191, 228)
C_TITLE = surfer.rgb(255, 177, 77)
C_MONO = surfer.rgb(150, 214, 255)

# Longest first: each font takes the first line that fits its column, so
# a 6 px BDF shows a pangram and kpixel64 shows what it can. ASCII only —
# the baked atlases carry cp 32..127 and a stray dash would print a hole.
SAMPLES = (
    "The quick brown fox jumps over the lazy dog 0123456789 -+!?#@",
    "Sphinx of black quartz, judge my vow 0123456789 -+!?",
    "Handgloves ABC abc 0123 -+!?",
    "Handgloves 123",
    "Abc 123",
)

state = {"page": 0}


def collect():
    """[(name, mono)] for every font in surfer's registry."""
    mono = set(surfer.fonts(True))
    return [(n, n in mono) for n in surfer.fonts()]


def sample(font):
    """Longest sample line that fits the column, in this font."""
    for s in SAMPLES:
        lb = surfer.label(s, SAMP_X, 0, C_TEXT, font)
        if lb.w <= SAMP_W:
            return lb
        lb.destroy()
    return surfer.label(SAMPLES[-1], SAMP_X, 0, C_TEXT, font)


def meta(name, mono, line_h):
    if not mono:
        return "prop, %dpx" % line_h
    f = surfer.font(name)
    cw, ch = f.cell_w, f.cell_h
    return "mono %dx%d, %dx%d grid" % (cw, ch, W // cw, H // ch)


def row(name, mono):
    """One specimen line: name, metrics, the face itself. (group, h)."""
    lb = sample(name)
    g = surfer.group(0, 0)
    g.add(surfer.label(name, NAME_X, 0, C_MONO if mono else C_TITLE, UI))
    g.add(surfer.label(meta(name, mono, lb.h), META_X, 0, C_DIM, UI))
    g.add(lb)
    return g, max(UI_H, lb.h)


def paginate(rows, body_h):
    """Greedy pack of (group, height) into pages that fit body_h."""
    pages, cur, y = [], [], 0
    for g, h in rows:
        if cur and y + h > body_h:
            pages.append(cur)
            cur, y = [], 0
        g.y_pos = y
        cur.append(g)
        y += h + GAP
    if cur:
        pages.append(cur)
    return pages


def main():
    # Only bring the screen up when we ARE the program. Imported by a
    # host (tulip mode: `import fontshow` at the REPL) the screen is
    # already live, and surfer.init() on a live scene is the SOFT-RESET
    # path — surf_deinit() then rebuild — which invalidates every node
    # the host still holds.
    if __name__ == "__main__":
        surfer.init(ui.W, ui.H)
    # An app is a UIScreen: build into it, present it, return. The host
    # calls _step once a frame while we are the app on screen.
    scr = ui.UIScreen("fontshow", frame=lambda _s: _step())
    root = scr
    root.add(surfer.rect(0, 0, W, H, C_BG))
    root.add(surfer.rect(0, 0, W, TOP, C_TOP))
    root.add(surfer.label("Fontshow", 16, 6, C_TEXT, ui.FONT_BIG))

    body_y = TOP + PAD
    body_h = H - body_y - PAD
    root.add(surfer.rect(PAD - 6, body_y - 6, W - 2 * (PAD - 6), body_h + 12,
                         C_PANEL))

    fonts = collect()
    pages = paginate([row(n, m) for n, m in fonts], body_h)

    groups = []
    for rows in pages:
        pg = surfer.group(PAD, body_y)
        for g in rows:
            pg.add(g)
        pg.hidden = True
        root.add(pg)
        groups.append(pg)

    page_lbl = surfer.label("", 200, 14, C_DIM, UI)
    root.add(page_lbl)
    root.add(surfer.label("%d fonts, %d mono"
                          % (len(fonts), sum(1 for f in fonts if f[1])),
                          330, 14, C_DIM, UI))

    def show(i):
        i %= len(groups)                    # wrap both ways
        groups[state["page"]].hidden = True
        groups[i].hidden = False
        state["page"] = i
        page_lbl.set_text("page %d of %d" % (i + 1, len(groups)))

    prev_b = surfer.button(W - 350, 8, 80, 30, "< prev")
    next_b = surfer.button(W - 260, 8, 80, 30, "next >")
    root.add(prev_b)
    root.add(next_b)
    prev_b.callback = lambda _v: show(state["page"] - 1)
    next_b.callback = lambda _v: show(state["page"] + 1)

    groups[0].hidden = False
    show(0)

    # ---------------- main loop
    try:
        import os
        shot = os.getenv("SURF_SHOT")
    except (ImportError, AttributeError):
        shot = None
    base = shot[:-4] if shot and shot.endswith(".ppm") else shot
    frames = 0

    def _step():
        nonlocal frames
        for kind, text, _shift in surfer.keys():
            if kind in (surfer.KEY_LEFT, surfer.KEY_PGUP, surfer.KEY_UP):
                show(state["page"] - 1)
            elif kind in (surfer.KEY_RIGHT, surfer.KEY_PGDN, surfer.KEY_DOWN,
                          surfer.KEY_ENTER):
                show(state["page"] + 1)
            elif kind == surfer.KEY_TEXT and text == " ":
                show(state["page"] + 1)

        if base:
            # headless: hold each page a few frames, screenshot it, advance
            frames += 1
            step = frames - 4
            if step >= 0 and step % 4 == 0:
                i = step // 4
                if i > 0:
                    surfer.screenshot("%s_fontshow%d.ppm" % (base, i))
                if i >= len(groups):
                    return False
                show(i)
        return True

    scr.present()
    if __name__ == "__main__":
        ui.run_standalone()      # no host to drive us: be one


main()
