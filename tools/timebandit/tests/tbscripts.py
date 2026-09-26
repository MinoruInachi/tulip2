# Every script a level's cells run (plus any it calls or jumps to), in
# every variant group, driven straight through its generator with an
# answer typed at each prompt: the fuzz only ever escapes a text screen,
# and resume() swallows the errors this exists to see. Answers cycle
# through the level's own set_item_str words and a few plausible ones.
# TB_LEVEL=n TB_CELL=x,y
import os, sys, task
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
N=int(os.getenv("TB_LEVEL"))
CX,CY=[int(c) for c in os.getenv("TB_CELL").split(",")]

def words(code):
    """The level's zstring constants (op $0c): what its prompts compare
    against."""
    found, i = [], 0
    while True:
        i = code.find(b"\x0c", i)
        if i < 0 or i + 2 >= len(code):
            return found
        end = code.find(b"\0", i + 2)
        w = code[i + 2:end]
        if 1 < len(w) < 20 and all(32 <= c < 91 for c in w):
            found.append(bytes(w))
        i += 1

def drive(k, answers):
    G.run_script(k)                      # sets up vars 0/25/26, starts it
    steps = 0
    while G.script is not None and steps < 40:
        steps += 1
        try:
            G.waiting = G.script.send(answers[steps % len(answers)])
        except StopIteration:
            break
        except Exception as e:
            sys.print_exception(e)
            out("FAIL script %d: %r\n" % (k, e))
            break
    G.end_script()
    return steps

def run():
    ran = fails = 0
    name = None
    for v in ((0,) if N == 0 else (0, 4, 8, 12)):   # the hub has one
        G.load_level(N, v, CX, CY)
        name = G.L.NAME
        ks = sorted(set(k for x, y, k in G.L.FLAGS))
        answers = [b"YES", b"NO", b"123456789"] + words(G.L.SCRIPTS)[:30]
        for k in ks:
            for a in range(3):          # three different answer phases
                # afresh each time: a script that EXITS leaves the level,
                # and the next would run in whatever it landed in
                G.load_level(N, v, CX, CY)
                G.set_invincible(True)
                drive(k, answers[a:] + answers[:a])
                ran += 1
    out("SCRIPTS %s: %d runs\n" % (name, ran))
def safe():
    try:
        run()
    except Exception as e:           # task.py prints to the glass, not here
        sys.print_exception(e, sys.stdout)
        out("FAIL harness: %r\n" % e)
task.after(500, safe)
