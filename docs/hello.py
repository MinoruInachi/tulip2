# hello.py — the smallest Tulip 5 app that is still a real one.
#
# Walked through line by line in docs/tulip5_api.md. Drop it in your user
# directory (`ls` at the prompt to see where you are) and `import hello`.
import surfer

import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H permanently, so anything drawn below ui.APP_H is behind it.
W, H = ui.W, ui.APP_H

BG = surfer.rgb(16, 18, 24)
INK = surfer.rgb(230, 234, 240)
DIM = surfer.rgb(130, 138, 156)
VAL = surfer.rgb(120, 200, 255)


def main():
    # Anything the frame hook and the callbacks share lives here. A dict
    # rather than globals, so a second copy of the app cannot tread on
    # the first — several apps run at once and one of them may be you.
    state = {"beats": 0, "level": 0.5}

    # An app IS a UIScreen: a group to build into, a name for the task
    # bar, and hooks. Every hook is optional.
    scr = ui.UIScreen("hello", frame=lambda s: tick(),
                      quit=lambda s: scr.save_data(state))

    # ...and it remembers what it had. load_data returns the default when
    # there is nothing saved yet, and never raises.
    state.update(scr.load_data({}) or {})

    scr.add(surfer.rect(0, 0, W, H, BG))
    scr.add(surfer.label("hello, tulip", 40, 36, INK, ui.FONT_BIG))
    scr.add(surfer.label("a slider, a button and a beating dot",
                         40, 76, DIM, ui.FONT_SMALL))

    readout = surfer.label("", 40, 300, VAL, ui.FONT_MID)
    scr.add(readout)

    # A slider is VERTICAL when it is taller than it is wide, horizontal
    # when it is wider. The shape is the orientation; there is no flag.
    level = surfer.slider(40, 130, 320, 40)
    scr.add(level)

    def moved(v):
        state["level"] = v
        readout.set_text("level %.2f   beats %d" % (v, state["beats"]))
    level.callback = moved
    level.value = state["level"]

    def reset(_pressed):
        state["beats"] = 0
        moved(level.value)
    b = surfer.button(40, 200, 160, 48, "reset")
    b.callback = reset
    scr.add(b)

    # A rect is a node like any other, and moving one is just a position:
    # the compositor repaints what it uncovers.
    dot = surfer.rect(420, 140, 24, 24, VAL)
    scr.add(dot)

    def tick():
        """The frame hook. The HOST owns the loop — an app builds its UI
        and RETURNS, and this is called once a frame while the app is on
        screen. Return False to quit."""
        state["beats"] += 1
        n = state["beats"] // 20 % 8
        dot.y_pos = 140 + n * 12
        if state["beats"] % 20 == 0:
            moved(level.value)

    moved(state["level"])
    scr.present()          # ...and put it on screen
    return scr


# Imported by the launcher (or by `import hello`) -> build and present.
# Run as a script (`micropython hello.py`) -> bring up our own window and
# host the loop ourselves. An app must NOT call surfer.init() when tulip
# is already running: that is the soft-reset path and it invalidates
# every node the host still holds, console included.
if __name__ == "__main__":
    surfer.init(W, ui.H)
    main()
    ui.run_standalone()
else:
    main()
