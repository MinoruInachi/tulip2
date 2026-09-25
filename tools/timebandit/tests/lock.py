import sys, task
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
G.load_level(12, 0, 29, 49)
def go():
    G.next_tick=1e9
    out("lock sprite %r free %d lent %d items %d\n"%(((30,49) in G.item_sprites), len(G.item_free), len(G.item_sprites), len(G.items)))
task.after(400, go)
