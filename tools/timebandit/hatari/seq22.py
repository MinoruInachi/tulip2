import re
def xy():
    send('hatari-debug m $2025e 4'); time.sleep(0.3)
    lines=[l for l in open(outdir+'/hatari.log', errors='ignore') if l.startswith('0002025E')]
    b=lines[-1].split()[1:5]; return int(b[0]+b[1],16), int(b[2]+b[3],16)
key('1'); time.sleep(3)
send('hatari-event keydown 77'); time.sleep(0.8); send('hatari-event keyup 77'); time.sleep(0.5)
for i in range(10):
    x,y=xy()
    if x==48: break
    k=77 if x<48 else 75
    send('hatari-event keydown %d'%k); time.sleep(0.05); send('hatari-event keyup %d'%k); time.sleep(0.5)
x,y=xy()
open(outdir+'/pos.txt','w').write('%d %d'%(x,y))
send('hatari-event keydown 72'); time.sleep(0.9); send('hatari-event keyup 72')
time.sleep(5)
send('hatari-event keydown 57'); time.sleep(0.1); send('hatari-event keyup 57'); time.sleep(3)
snap('excal',ram=True)
