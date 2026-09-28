# THE END, the real way in: every gate closed (vars 9..24, as the hub's
# setup reads them), the journal read, Escape past its page and past the
# letter -- which exits to level 17 -- then the sunset watched to its op
# $2B and the new game after. Photographs the scene at the moments the
# Hatari run did (tools/timebandit/NOTES.md, "THE END"): TB_SHOTS names a
# directory for them.
import sys, os, task, surfer
G = [m for m in sys.modules.values() if hasattr(m, "Timebandit")][0].Timebandit.last
M = sys.modules[G.__class__.__module__]
out = sys.stdout.write
shots = os.getenv("TB_SHOTS")
fails = []


def check(ok, what):
    out("%s %s\n" % ("ok  " if ok else "FAIL", what))
    if not ok:
        fails.append(what)


def esc():
    surfer._key(surfer.KEY_ESC, "", False)


def start():
    for k in range(9, 25):
        G.vars[k] = 0xFFFF
    G.vars[6] = 0xFF
    G.vars[3] = 0
    G.score = 1234
    G.tick_script(); G.end_script()
    check(G.vars[43] != 0, "every gate closed: the game is won (var 43)")
    G.ux, G.uy = 12 * 4, 9 * 4               # on the journal's sign
    G.run_script(0)
    task.after(600, esc)                     # past the page...
    task.after(1200, esc)                    # ...and the letter
    task.after(2000, arrived)


def arrived():
    check(G.level == M.END_LEVEL, "the letter exits to THE END (level %d)" % G.level)
    check((G.vw, G.vh) == M.END_VIEW and (G.camx, G.camy) == M.END_CAM,
          "full screen, from the ST's camera")
    check((G.ux // 4, G.uy // 4) == (7, 10) and G.frozen > 1000,
          "he stands at 7,10 and does not walk")
    G.t0 = G.tick_n
    for t in (40, 110, 150, 200, 300):
        task.after(t * 50, lambda t=t: look(t))
    task.after(21000, done)


def look(t):
    kinds = sorted(set(m.kind for m in G.actors))
    out("tick %d: var16 %d actors %d kinds %r sky %r\n" % (
        G.tick_n - G.t0, G.vars[16], len(G.actors), kinds, G.pal_words[8:15]))
    if shots:
        surfer.screenshot("%s/end_%03d.ppm" % (shots, t))


def done():
    check(G.level == 0 and not G.over_at, "after the sunset, a new game at the hub")
    check(G.vars[43] == 0 and G.score == 0 and not G.completed,
          "everything starts again")
    check(G.vw == M.VIEW and not G.live, "the usual view is back")
    out("theend: %d failures\n" % len(fails))


task.after(1500, start)
