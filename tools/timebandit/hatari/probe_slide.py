# Does the bandit animate while he walks, and does he keep going after
# the key is let go? Put him at X,Y at the west end of an open run, hold
# right, and read the walk frame $3a ($20276) and his units ($2025e);
# let go and keep reading. WELKIN ISLAND (tb_welkin.sav): 21,41, open to
# 40,41. The same from another land's save for comparison.
X, Y = [int(v) for v in os.environ.get("TB_AT", "21,41").split(",")]
def rd():
    send('hatari-debug m $20276 2'); send('hatari-debug m $2025e 4')
send('hatari-debug w $20256 0 %d 0 %d' % (X, Y)); time.sleep(0.3)
send('hatari-debug w $2025e 0 %d 0 %d 0 %d 0 %d' % (X*4, Y*4, X*4, Y*4))
time.sleep(0.5)
rd()
send('hatari-event keydown 77')
for i in range(int(os.environ.get("TB_HOLD", "7"))):
    rd()
    if i == 2: snap('moving')
send('hatari-event keyup 77')
for i in range(4):
    rd()
