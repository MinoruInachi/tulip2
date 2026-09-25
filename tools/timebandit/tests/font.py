import sys, task
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
G.load_level(7, 0, 3, 6)
task.after(600, lambda: (G.run_script(6), sys.stdout.write("font %d\n" % G.text.font)))
