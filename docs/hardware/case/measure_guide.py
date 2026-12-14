import os
import numpy as np
from PIL import Image, ImageDraw, ImageFont
im = Image.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample_back.jpg"))
src = [(184,226),(886,229),(103,653),(979,654)]
dst = [(2.99,127.49),(219.69,127.49),(2.99,2.99),(219.69,2.99)]
S = 6.0; ML, MR, MT, MB = 58, 58, 16, 78
BW, BH = 222.67, 130.47
W = int((BW+ML+MR)*S); H = int((BH+MT+MB)*S)
def P(X,Y): return ((X+ML)*S, (BH+MT-Y)*S)
A=[]; b=[]
for (u,v),(X,Y) in zip(src,dst):
    x,y = P(X,Y)
    A.append([x,y,1,0,0,0,-u*x,-u*y]); b.append(u)
    A.append([0,0,0,x,y,1,-v*x,-v*y]); b.append(v)
c = np.linalg.solve(np.array(A,float), np.array(b,float))
r = im.transform((W,H), Image.PERSPECTIVE, tuple(c), Image.BICUBIC)
# white out everything off the board, keep a little of the plugs
mask = Image.new("L",(W,H),0); ImageDraw.Draw(mask).rectangle([P(-9,BH+1.5), P(BW+9,-1.5)], fill=255)
bg = Image.new("RGB",(W,H),(255,255,255)); bg.paste(r,(0,0),mask); r = bg
d = ImageDraw.Draw(r)
F = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 25)
FB = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 30)
RED=(210,30,30); BLU=(20,80,200)
def arrow(p,q,col,w=4):
    d.line([p,q],fill=col,width=w)
    for a,bq in ((p,q),(q,p)):
        v=np.array(bq)-np.array(a); v=v/np.linalg.norm(v); n=np.array([-v[1],v[0]])
        d.polygon([tuple(a),tuple(a+v*16+n*7),tuple(a+v*16-n*7)],fill=col)
def badge(x,y,letter,col):
    d.ellipse([x-21,y-21,x+21,y+21],fill=(255,255,255),outline=col,width=4)
    w=d.textlength(letter,font=FB); d.text((x-w/2,y-16),letter,fill=col,font=FB)
def vdim(x_mm, y_mm, letter, col=RED):
    arrow(P(x_mm,0),P(x_mm,y_mm),col)
    d.line([P(x_mm,y_mm), P(1 if x_mm<0 else BW-1, y_mm)], fill=col, width=3)
    x,y=P(x_mm,y_mm/2); badge(x,y,letter,col)
d.line([P(-56,0),P(BW+56,0)],fill=(0,0,0),width=3)
vdim(-14, 26.5, "A"); vdim(-30, 103.5, "B"); vdim(-46, 117.5, "C", BLU)
vdim(BW+14, 33.9, "D"); vdim(BW+30, 96.8, "E"); vdim(BW+46, 116.5, "F", BLU)
arrow(P(0,BH+7),P(175.0,BH+7),RED); d.line([P(175,BH+7),P(175,126.5)],fill=RED,width=3)
x,y=P(88,BH+7); badge(x,y,"G",RED)
arrow(P(175,BH+2.5),P(187,BH+2.5),BLU,3); x,y=P(194,BH+4); badge(x,y,"H",BLU)
arrow(P(169,BH),P(169,126.5),BLU,3); x,y=P(163,125); badge(x,y,"I",BLU)
for X in (40.08,182.57):
    x,y=P(X,5.04); d.ellipse([x-30,y-30,x+30,y+30],outline=RED,width=5)
x,y=P(49,6); badge(x,y,"J",RED)
x,y=P(204,116.5); badge(x,y,"K",BLU); d.line([P(207.5,116.5),P(212,116.5)],fill=BLU,width=3)
L=[("A","bottom edge to the centre of the LINE IN jack (lowest jack)"),
   ("B","bottom edge to the centre of the top jack"),
   ("C","bottom edge to the middle of the microSD socket"),
   ("D","bottom edge to the centre of USB1 (lowest USB-C)"),
   ("E","bottom edge to the centre of the UART0 USB-C (highest)"),
   ("F","bottom edge to the middle of the power slider"),
   ("G","jack edge to the centre of the first button"),
   ("H","spacing between the two buttons, centre to centre"),
   ("I","top edge to the button centres"),
   ("J","diameter of the two bottom-edge holes"),
   ("K","power slider: height of its lever above the board"),
   ("L","FRONT, screen lit all white: width and height of the lit area"),
   ("M","FRONT: glass edge to lit area, at the left side and at the bottom")]
y0=P(0,-9)[1]; x0=P(-56,0)[0]
d.text((x0,y0),"All from the back of the board, logo upright. Vertical ones start at the bottom edge (the black line).",fill=(0,0,0),font=F)
for i,(k,t) in enumerate(L):
    cx = x0 + (i%2)*1010; cy = y0+48+(i//2)*50
    col = (0,0,0)
    d.text((cx,cy),k,fill=RED,font=FB); d.text((cx+40,cy+3),t,fill=col,font=F)
r.save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "measure_guide.png")); print(r.size)
