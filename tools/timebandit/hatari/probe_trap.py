# WELKIN ISLAND: from inside the level (tb_welkin.sav), stand at 14,19
# beside the trap at 15,19, read lives and the cell, step right, read again
def rd(tag):
    send('hatari-debug m $20270 2'); send('hatari-debug m $46448 2')
    time.sleep(0.3); open(outdir + '/marks.txt', 'a').write(tag + '\n')
send('hatari-debug w $20256 0 14 0 19'); time.sleep(0.3)
send('hatari-debug w $2025e 0 56 0 76 0 56 0 76'); time.sleep(0.5)
rd('before')
send('hatari-event keydown 77'); time.sleep(0.4); send('hatari-event keyup 77')
time.sleep(1.5)
rd('after')
snap('trap')
