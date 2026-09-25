time.sleep(24); key(59); time.sleep(0.5); snap('title')
send('hatari-debug statesave %s/tb_title_kbd.sav' % os.path.dirname(outdir + '/'))
time.sleep(2)
