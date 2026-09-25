"""The level-script disassembler: reads tb_image.bin in the cwd. dis(a)
lists ops from address a; see NOTES.md for the opcode table."""
import struct,sys
m=open('tb_image.bin','rb').read(); B=0x20000
b=lambda a:m[a-B]
LEN=[struct.unpack_from('b',m,0x26f08-B+i)[0] for i in range(46)]
NAMES={0:'say_wait',1:'say',2:'color',3:'print',4:'print_item',5:'print_var',6:'input',7:'input2',
8:'if_var',9:'if_item',0xa:'endif',0xb:'end_b',0xc:'set_item_str',0xd:'set_var_b',0xe:'set_var_w',0xf:'copy_item',
0x10:'var=var',0x11:'set_w',0x12:'set_levelvar',0x13:'op13',0x14:'swap_players',0x15:'goto',0x16:'call',
0x17:'return',0x18:'teleport',0x19:'move_rel',0x1a:'exit_mark',0x1b:'end',0x1c:'rand_item',0x1d:'score',
0x1e:'var+=var',0x1f:'var-=var',0x20:'set_item_byte',0x21:'set_tile',0x22:'op22',0x23:'op23',0x24:'op24',
0x25:'op25',0x26:'life',0x27:'op27',0x28:'op28',0x29:'exit',0x2a:'sound',0x2b:'end_all',0x2c:'op2c',0x2d:'op2d'}
TEXT_OPS={3,0xc}
def text(a):
    s=''
    while True:
        c=b(a); a+=1
        if c==0: return s,a
        if c>=0x20: s+=chr(c)
        elif c==1: s+='\\n'
        elif c in (2,7): s+='{%d:%d}'%(c,b(a)); a+=1
        elif c==3: s+='{at %d,%d}'%(b(a),b(a+1)); a+=2
        else: s+='{%d}'%c
def dis(a,maxn=60,linear=False):
    out=[]
    for _ in range(maxn):
        op=b(a)
        if op>=46: out.append('%06x ??? %02x'%(a,op)); break
        n=LEN[op]; args=list(m[a+1-B:a+1+n-B]) if n>0 else []
        line='%06x %-12s %s'%(a,NAMES.get(op,'op%02x'%op),args)
        a2=a+1+max(n,0)
        if op==3:
            t,a2=text(a2); line+=' "%s"'%t
        elif op==0xc:
            e=m.index(b'\0',a2-B)+B; line+=' %r'%bytes(m[a2-B:e-B]); a2=e+1
        out.append(line); a=a2
        if not linear and op in (0x15,0x17,0x1b,0x2b,0x0b,0x1a,0x29): break
    return out
if __name__=='__main__':
    print('lengths',LEN)
    base,tab=0x47aac,0x482b2
    for k in range(int(sys.argv[1]) if len(sys.argv)>1 else 20):
        off=struct.unpack_from('>H',m,tab+2*k-B)[0]
        print('--- script %d @%x'%(k,base+off))
        print('\n'.join(dis(base+off)))
