"""68000 disassembly of the game: reads tb_image.bin (extract.py) in the
cwd, writes listing.txt and dis.pkl. Needs capstone. Output is the game's
own code -- keep it out of the repo."""
import re,struct,pickle,sys
from capstone import *
from capstone.m68k import *
BASE=0x20000
m=open('tb_image.bin','rb').read(); END=BASE+len(m)
md=Cs(CS_ARCH_M68K,CS_MODE_BIG_ENDIAN|CS_MODE_M68K_000); md.detail=True
ins={}; funcs=set(); xref={}; todo=[0x20000,0x25372,0x25406]
funcs.update(todo)
ptrs=set()
for o in range(0,len(m)-3,2):
    v=struct.unpack_from('>I',m,o)[0]
    if 0x25372<=v<0x31800 and v%2==0: ptrs.add(v)
todo+=sorted(ptrs); funcs.update(ptrs)
def target(i):
    for op in i.operands:
        if op.type==M68K_OP_BR_DISP: return op.br_disp.disp+i.address+2
        if op.type==M68K_OP_MEM and op.address_mode in (M68K_AM_ABSOLUTE_DATA_LONG,): return op.imm
    return None
while todo:
    a=todo.pop()
    while BASE<=a<END and a not in ins:
        try: i=next(md.disasm(m[a-BASE:a-BASE+12],a))
        except StopIteration: break
        ins[a]=(i.mnemonic,i.op_str,i.size)
        mn=i.mnemonic
        t=None
        if mn.startswith(('b','j','db')) and mn not in ('btst','bset','bclr','bchg') :
            # branch / jump / dbcc
            ms=re.findall(r'\$([0-9a-f]+)',i.op_str)
            if mn in ('jmp','jsr') and ('(' in i.op_str and '.l' not in i.op_str and 'pc' not in i.op_str): ms=[]
            if ms: t=int(ms[-1],16)
        if t is not None and BASE<=t<END:
            xref.setdefault(t,[]).append(a)
            if mn in('bsr','jsr') or mn.startswith('bsr'): funcs.add(t)
            todo.append(t)
        if mn in ('rts','rte','jmp','bra','illegal') or mn.startswith('bra'): break
        a+=i.size
# data refs: any $xxxxx absolute in operands
dref={}
for a,(mn,op,sz) in ins.items():
    for h in re.findall(r'\$([0-9a-f]{5,8})',op):
        v=int(h,16)&0xffffff
        dref.setdefault(v,[]).append(a)
pickle.dump((ins,funcs,xref,dref),open('dis.pkl','wb'))
with open('listing.txt','w') as f:
    last=None
    for a in sorted(ins):
        if last is not None and a!=last: f.write('\n')
        if a in funcs: f.write('\n; ---- sub_%x   (called from %s)\n'%(a,' '.join('%x'%x for x in xref.get(a,[])[:8])))
        elif a in xref: f.write('loc_%x:\n'%a)
        mn,op,sz=ins[a]; f.write('%06x: %-8s %s\n'%(a,mn,op)); last=a+sz
print(len(ins),'instructions',len(funcs),'subs')
