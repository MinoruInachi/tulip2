# BANDIT STUDIO (the factory), end to end through the real input paths: walk from the
# start onto the gate, drag a tile, an enemy and an item out of the lists
# onto the map, select a tile and stamp it twice, carry the enemy to
# another cell, drag a tile off the map, pan, SAVE & EXIT by a tap -- then
# walk back in and check it all came back. Leaves the factory up for
# SURF_SHOT. Run with TULIP_HOME pointing at a scratch drawer: it saves.
import sys, task, surfer
G = [m for m in sys.modules.values() if hasattr(m, "Timebandit")][0].Timebandit.last
M = sys.modules[G.__class__.__module__]
out = sys.stdout.write
p = surfer.pad(0)
steps = []
fails = []


def check(ok, what):
    out("%s %s\n" % ("ok  " if ok else "FAIL", what))
    if not ok:
        fails.append(what)


def at(F, cell):
    """The screen centre of a map cell."""
    return (F.vx + (cell[0] * 16 - F.camx) * F.S + 24,
            F.vy + (cell[1] * 16 - F.camy) * F.S + 24)


def drag(a, b, n=6):
    steps.append(lambda: surfer._touch(a[0], a[1], surfer.TOUCH_DOWN, 0))
    for i in range(1, n + 1):
        x = a[0] + (b[0] - a[0]) * i // n
        y = a[1] + (b[1] - a[1]) * i // n
        steps.append(lambda x=x, y=y: surfer._touch(x, y, surfer.TOUCH_MOVE, 0))
    steps.append(lambda: surfer._touch(b[0], b[1], surfer.TOUCH_UP, 0))


def tap(a):
    drag(a, a, 0)


def run_steps(then):
    def go():
        if steps:
            steps.pop(0)()
            return True
        task.after(300, then)
        return False
    task.every(40, go)


def walk_in(then):
    """Left to the gate's column, then up onto it."""
    def go():
        if G.factory:
            p.set_dpad(0)
            task.after(300, then)
            return False
        p.set_dpad(surfer.DPAD_LEFT if G.ux > M.FACTORY_CELL[0] * 4
                   else surfer.DPAD_UP)
        return True
    task.every(50, go)


def first():
    F = G.factory
    check(F is not None, "walking onto the gate opens the factory")
    check(not F.tiles and not F.things, "a first visit is empty")
    F.land_dd.value = [q[1] for q in M.PORTED].index(13)   # THE SENTINEL
    task.after(200, lambda: build(F))


def build(F):
    c = (F.camx // 16 + 2, F.camy // 16 + 2)
    F.c = c
    tiles, enemies, items = F.entries
    check(len(tiles) > 5 and enemies and items, "the Sentinel's lists: %d tiles "
          "%d enemies %d items" % (len(tiles), len(enemies), len(items)))
    drag(tiles[3][1:], at(F, c))                       # a tile, dragged
    tap(tiles[7][1:])                                  # select another...
    tap(at(F, (c[0] + 1, c[1])))                       # ...and stamp it twice
    tap(at(F, (c[0] + 2, c[1])))
    tap(tiles[7][1:])                                  # and let it go
    steps.append(lambda: setattr(F.tabs, "value", 1))
    drag(enemies[0][1:], at(F, (c[0], c[1] + 1)))
    steps.append(lambda: setattr(F.tabs, "value", 2))
    drag(items[0][1:], at(F, (c[0] + 1, c[1] + 1)))
    run_steps(lambda: moves(F))


def moves(F):
    c = F.c
    check(len(F.tiles) == 3, "three tiles placed (%d)" % len(F.tiles))
    check(len(F.things) == 2, "an enemy and an item placed (%d)" % len(F.things))
    check(F.sel is None, "the second tap let the selection go")
    tap(at(F, c))                                      # nothing selected:
    tap(at(F, c))                                      # two quarter turns
    run_steps(lambda: turned(F))


def turned(F):
    c = F.c
    t, n, r = F.tiles[c]
    check(r == 2, "two taps on a placed tile turn it twice (%d)" % r)
    rows, st = F.tile_rows(t, n, r), F.map_img.stride
    o = c[1] * 16 * st + c[0] * 32
    drawn = [bytes(F.mv[o + y * st:o + y * st + 32]) for y in range(16)]
    check(drawn == rows, "the map shows it turned")
    flat = F.tile_rows(t, n)
    check(rows[0][:2] == flat[15][30:32] and rows[15][30:32] == flat[0][:2],
          "a half turn is the tile upside down")
    drag(at(F, (c[0], c[1] + 1)), at(F, (c[0] + 3, c[1] + 3)))   # carry the enemy
    drag(at(F, (c[0] + 2, c[1])), (F.vx + F.view + 150, 300))   # a tile off the map
    cam = (F.camx, F.camy)
    drag(at(F, (c[0] + 5, c[1] + 6)), at(F, (c[0] + 3, c[1] + 4)))  # pan
    def after():
        e = [t for t in F.things if t[2] == "e"]
        check(e and (e[0][0], e[0][1]) == (c[0] + 3, c[1] + 3), "the enemy was carried")
        check(len(F.tiles) == 2 and (c[0] + 2, c[1]) not in F.tiles,
              "the tile dragged off the map is gone")
        check((F.camx, F.camy) == (cam[0] + 32, cam[1] + 32),
              "dragging empty space pans (%r -> %r)" % (cam, (F.camx, F.camy)))
        F.want = (dict(F.tiles), sorted(t[:5] for t in F.things),
                  (F.camx, F.camy), F.land_n)
        foot = F.vy + F.view - 40
        tap((G.px + 85, foot + 20))                    # SAVE & EXIT
        run_steps(lambda: left(F.want))
    run_steps(after)


def left(want):
    check(G.factory is None, "SAVE & EXIT closes it")
    check((G.ux, G.uy) == (M.FACTORY_CELL[0] * 4, (M.FACTORY_CELL[1] + 1) * 4),
          "and he stands below the gate")
    p.set_dpad(surfer.DPAD_UP)
    walk_in(lambda: back(want))


def back(want):
    F = G.factory
    check(F is not None, "walking in again opens it again")
    got = (dict(F.tiles), sorted(t[:5] for t in F.things), (F.camx, F.camy),
           F.land_n)
    check(got == want, "the way it was left")
    out("factory: %d failures\n" % len(fails))


task.after(1500, lambda: walk_in(first))
