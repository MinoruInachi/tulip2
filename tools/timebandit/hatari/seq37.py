# THE TIMEGATES JOURNAL: walk onto the sign (12,9), photograph the page
# op $28 draws, save to buffer 1 (S, Return, 1, Return), photograph that.
key('1'); time.sleep(3)
send('hatari-debug w $20256 0 12 0 10'); time.sleep(0.3)
send('hatari-debug w $2025e 0 48 0 40 0 48 0 40'); time.sleep(0.5)
send('hatari-event keydown 72'); time.sleep(0.5); send('hatari-event keyup 72')
time.sleep(3)
snap('journal')
send('hatari-event keypress s'); time.sleep(0.5); key(28); time.sleep(1.5)
snap('journal_s')
send('hatari-event keypress 1'); time.sleep(0.5); key(28); time.sleep(6)
snap('journal_saved', ram=True)
