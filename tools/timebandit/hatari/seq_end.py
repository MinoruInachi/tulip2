# THE END: every gate closed (vars 9..24 = $ffff at $20658 + 2k, var 6,
# var 3 = 0 so the hub sets var 43), warped onto the journal (seq37),
# Escape (scancode 01) through the page and the letter, then the sunset
# photographed every 3 s.
key('1'); time.sleep(3)
send('hatari-debug w $2066a ' + ' '.join(['255']*32)); time.sleep(0.3)
send('hatari-debug w $20664 0 255'); time.sleep(0.3)
send('hatari-debug w $2065e 0 0'); time.sleep(1)
send('hatari-debug w $20256 0 12 0 10'); time.sleep(0.3)
send('hatari-debug w $2025e 0 48 0 40 0 48 0 40'); time.sleep(0.5)
send('hatari-event keydown 72'); time.sleep(0.5); send('hatari-event keyup 72')
time.sleep(3)
snap('a_journal', ram=True)
key('01', hold=0.4); time.sleep(2)
snap('b_letter0')
time.sleep(1)
snap('b_letter')
key('01', hold=0.4); time.sleep(2)
snap('b_letter2')
time.sleep(1)
for i in range(14):
    snap('c_end%02d' % i, ram=(i in (0, 6, 13)))
    time.sleep(3)
