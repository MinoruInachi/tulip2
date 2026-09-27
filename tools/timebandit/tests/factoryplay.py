# BANDIT STUDIO (the factory)'s PLAY: build a little map, press PLAY by a tap, check the
# bandit stands in the middle of what the editor was showing with the
# enemy and the item there, walk him, then the STUDIO button back to the
# editor and SAVE & EXIT to the hub. SURF_SHOT_FRAME around 700 catches
# the map being played. Run with TULIP_HOME a scratch drawer: it saves.
import sys, task, surfer
G = [m for m in sys.modules.values() if hasattr(m, "Timebandit")][0].Timebandit.last
M = sys.modules[G.__class__.__module__]
out = sys.stdout.write
p = surfer.pad(0)
fails = []


def check(ok, what):
    out("%s %s\n" % ("ok  " if ok else "FAIL", what))
    if not ok:
        fails.append(what)


def tap(x, y):
    surfer._touch(x, y, surfer.TOUCH_DOWN, 0)
    surfer._touch(x, y, surfer.TOUCH_UP, 0)


def build():
    G.set_invincible(True)
    G.open_factory()
    F = G.factory
    F.land_dd.value = [q[1] for q in M.PORTED].index(13)     # THE SENTINEL
    task.after(200, lambda: fill(F))


def fill(F):
    c = F.vw // 2
    cx, cy = (F.camx + c) // 16, (F.camy + c) // 16
    G._t_mid = (cx, cy)
    tiles, enemies, items = F.entries
    wall = [w for w in tiles if w[0][1] < M.SOLID_BELOW][0][0]
    for x in range(cx - 3, cx + 4):              # a wall along the top
        F.put(wall, (x, cy - 3))
    F.put(enemies[0][0], (cx + 3, cy + 2))
    F.put(items[0][0], (cx - 2, cy))            # a key, two cells left
    foot = F.vy + F.view - 40
    tap(G.px + 184 + 55, foot + 20)             # PLAY
    task.after(400, played)


def played():
    check(G.factory is None and G.level == M.FACTORY_LEVEL, "PLAY runs the map")
    check((G.ux // 4, G.uy // 4) == G._t_mid, "in the middle of the view %r"
          % ((G.ux // 4, G.uy // 4),))
    check(len(G.actors) == 1, "the enemy is there (%d)" % len(G.actors))
    check(len(G.items) == 1, "the item is there")
    k = G.keys
    p.set_dpad(surfer.DPAD_LEFT)
    task.after(700, lambda: walked(k))


def walked(k):
    p.set_dpad(0)
    check(G.keys == k + 1 or not G.items, "walking left picks up the key")
    task.after(300, lambda: tap(G.px + 124 + 65, G.vy + M.VIEW_PX - 36 + 18))
    task.after(700, back)


def back():
    F = G.factory
    check(F is not None, "the STUDIO button opens the editor again")
    check(F and len(F.tiles) == 7 and len(F.things) == 2, "with the map as it was")
    foot = F.vy + F.view - 40
    tap(G.px + 85, foot + 20)                   # SAVE & EXIT
    task.after(500, home)


def home():
    check(G.factory is None and G.level == 0, "SAVE & EXIT goes to the hub")
    check((G.ux, G.uy) == (M.FACTORY_CELL[0] * 4, (M.FACTORY_CELL[1] + 1) * 4),
          "below the gate")
    out("factoryplay: %d failures\n" % len(fails))


task.after(1500, build)
