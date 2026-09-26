# Drive the level scripts the way the walkthrough (Marcel Schoen's, IGN,
# tb.pdf) says to, and report what each did. A scenario is WALK in
# walkdata.py: (title, level, variant, steps), a step being (phrase,
# answers): the script whose code holds `phrase` is run on its own cell
# with `answers` typed at its prompts (None = any key). State carries
# from step to step within a scenario, as it would in one game.
import sys, task
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
import walkdata

said=[]
# what reaches the glass, a character at a time: a text's own codes can
# hold a 0 (a cursor move to column 0), so reading to the first NUL
# misses whole screens
real_put=G.text.put
def tap_put(ch):
    said.append(chr(ch) if 32 <= ch < 127 else " ")
    return real_put(ch)
G.text.put=tap_put
real_write=G.text.write
def tap_write(data, pc=0):
    said.append(" ")
    return real_write(data, pc)
G.text.write=tap_write

M=sys.modules[G.__class__.__module__]
def reach(L, k):
    """The text ranges script k can print: its code walked from its
    offset, every branch taken (an IF's skip is forward in the same
    code), gotos and calls followed."""
    code, T = L.SCRIPTS, M.T
    seen, todo, spans = set(), [L.SCRIPT_OFFS[k]], []
    while todo:
        pc=todo.pop()
        depth=0                        # inside an IF, an end is one branch
        while 0 <= pc < len(code) and pc not in seen:
            seen.add(pc)
            op=code[pc]
            if op >= len(T.OP_LEN): break
            a=code[pc+1:pc+5]
            nxt=pc+1+max(0, T.OP_LEN[op])
            if op==0x03:
                e=G.skip_text(nxt); spans.append((nxt,e)); pc=e; continue
            if op==0x0C:
                e=code.index(b"\0", nxt)+1; spans.append((nxt,e)); pc=e; continue
            if op in (0x08,0x09): depth+=1
            elif op==0x0A: depth=max(0,depth-1)
            if op in (0x15,0x16) and a[0] < len(L.SCRIPT_OFFS):
                todo.append(L.SCRIPT_OFFS[a[0]])
            if op in (0x15,0x17,0x1b,0x2b,0x0b,0x1a,0x29) and depth==0: break
            pc=nxt
    return spans

def find(L, phrase):
    """A script (with a cell of its own, if any has one) that prints
    phrase."""
    at=L.SCRIPTS.find(phrase.encode())
    if at<0: return None
    cells=set(kk for x,y,kk in L.FLAGS)
    hits=[k for k in range(len(L.SCRIPT_OFFS))
          if any(s<=at<e for s,e in reach(L,k))]
    # the closest script start at or below the phrase, among the ones
    # that reach it and have a cell to stand on: reach() over-reaches
    # (an if's early end is walked through into the next script)
    for pool in ([k for k in hits if k in cells], hits):
        below=[k for k in pool if L.SCRIPT_OFFS[k] <= at]
        if below:
            return max(below, key=lambda k: L.SCRIPT_OFFS[k])
        if pool:
            return pool[0]
    return None

def cell_of(L, k):
    for x,y,kk in L.FLAGS:
        if kk==k: return x,y
    return None

def settle():
    """A couple of game ticks: the land's own tick script sets its stage
    up (var 55 opens the Mad Hermit's door, for one)."""
    for _ in range(2):
        G.tick_script()
        G.end_script()

def run(title, level, variant, steps, pre=None):
    out("\n##### %s\n" % title)
    G.set_invincible(True)
    # a fresh game each scenario
    G.vars=[0]*256; G.score=0; G.item_strs={}; G.visits={}; G.completed={}
    G.invuln=0; G.keys=0; G.pal_mods={}
    G.visits[level]=variant
    G.load_level(level, variant, 5, 5)
    settle()
    if pre: pre(G)
    for phrase, answers in steps:
        if phrase == "@":                 # on to another stage, same game
            if isinstance(answers, tuple):
                level, answers = answers
            G.visits[level]=answers
            G.load_level(level, answers, 5, 5)
            settle()
            out("  -- now %s %s\n" % (G.L.NAME, G.L.LABEL))
            continue
        if callable(phrase):
            phrase(G); continue
        L=G.L
        k=phrase if isinstance(phrase, int) else find(L, phrase)
        if k is None:
            out("  [%s] NOT FOUND in %s %s\n" % (phrase, L.NAME, L.LABEL)); continue
        if isinstance(phrase, int): phrase="script %d" % k
        c=cell_of(L, k)
        if c: G.ux,G.uy=c[0]*4,c[1]*4
        before=(G.score, G.vars[6], G.lives, G.invuln, G.level, G.variant, G.keys)
        del said[:]
        G.run_script(k)
        typed=list(answers)
        n=0
        while G.script is not None and n<30:
            n+=1
            w=G.waiting
            if w and w[0]=="input" and w[1]==0:
                # "PRESS ESCAPE": only Escape answers it ($274b4). From
                # op 7 that goes on; from op 6 it ends the script
                if typed and typed[0]=="<esc>": typed.pop(0)
                said.append(" > <esc> ")
                G.typed=None
                if w[2]:
                    G.resume(b"")
                else:
                    G.resume(None)
                continue
            if w and w[0]=="input":
                if typed and typed[0]=="<esc>": typed.pop(0)
                if not typed:
                    said.append(" > <esc> ")
                    G.typed=None
                    G.resume(None)          # Escape, as a player would
                    continue
                a=typed.pop(0)
                a=(a(G) if callable(a) else a).encode()
                said.append(" > %s " % a.decode())
                G.resume(a)
            else:
                G.resume(None)
        G.end_script()
        settle()                       # the ticks after: tallies land here
        text=" ".join("".join(said).split())
        after=(G.score, G.vars[6], G.lives, G.invuln, G.level, G.variant, G.keys)
        out("  step [%s] script %d at %s\n    text: %s\n" % (phrase, k, c, text[-1100:]))
        out("    cubits %+d  artifacts %s->%s  lives %+d  invuln %d->%d  level %d/%s -> %d/%s keys %d->%d  unused answers %r\n" % (
            (after[0]-before[0])*10, bin(before[1]), bin(after[1]), after[2]-before[2], before[3], after[3],
            before[4], L.LABEL, after[4], G.L.LABEL, before[6], after[6], typed))

def go():
    for sc in walkdata.WALK:
        try:
            run(*sc)
        except Exception as e:
            sys.print_exception(e)
            out("  CRASH %r\n" % e)
    out("\nWALK-DONE\n")
import os
if not os.getenv('WALK_QUIET'):
    task.after(400, go)
