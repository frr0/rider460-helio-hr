"""Scenario test of the patch inside the real firmware image, with a fake SoftDevice.

Needs the stock files in ./firmware:  uv run --no-project --with unicorn python tests/emulate.py
"""
import os,struct,sys
from unicorn import *; from unicorn.arm_const import *
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rider460 as p
img=p.patched(p.load('img.bin'),p.peer_bytes('AA:BB:CC:DD:EE:FF'))[0x1000:0xc2000]
REC=0x20036618
class Sim:
    def __init__(s,need=0x20003800):
        u=s.u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
        u.mem_map(0,0x200000);u.mem_map(0x20000000,0x40000);u.mem_map(0xe000e000,0x1000);u.mem_write(0x31000,img)
        u.mem_write(0xe000ed88,struct.pack('<I',0xf<<20));u.reg_write(UC_ARM_REG_FPEXC,0x40000000)
        s.need=need;s.log=[];s.q=[];s.seen=[];s.cfg={};s.fail=set()
        u.hook_add(UC_HOOK_INTR,s.svc)
        u.hook_add(UC_HOOK_CODE,s.obs,begin=0xc5a94,end=0xc5a94)   # stock observer loop: record and skip delivery
    def r(s,n):return s.u.reg_read(UC_ARM_REG_R0+n)
    def m(s,a,n):return bytes(s.u.mem_read(a,n))
    def obs(s,u,a,n,_):
        e=s.m(u.reg_read(UC_ARM_REG_SP)+16,6);s.seen.append(struct.unpack('<HHH',e)[::2]);u.reg_write(UC_ARM_REG_PC,0xc5aa8|1)
    def svc(s,u,n,_):
        k=s.m(u.reg_read(UC_ARM_REG_PC)-2,1)[0];ret=4 if k in s.fail else 0
        if k==105:s.cfg[s.r(0)]=s.m(s.r(1),8)
        elif k==96:
            n=s.need if s.cfg[0x40][2] else 0x20002a00;ret=4 if struct.unpack('<I',s.m(s.r(0),4))[0]<n else 0
            s.log.append(('enable','two' if s.cfg[0x40][2] else 'stock',ret))
        elif k==97:
            if s.q:u.mem_write(s.r(0),s.q.pop(0))
            else:ret=5
        elif k==0x8c:s.log.append(('connect',s.m(s.r(0),7).hex(),s.m(s.r(1),13).hex(),struct.unpack('<4H',s.m(s.r(2),8)),s.r(3),ret))
        elif k==0xa3:
            w=s.m(s.r(1),12);v=struct.unpack_from('<I',w,8)[0];s.log.append(('write',s.r(0),w[:8].hex(),s.m(v,2).hex(),ret))
        else:s.log.append((hex(k),s.r(0),s.r(1) if k in(0x76,0xb5) else s.m(s.r(1),8).hex() if s.r(1) else 0))
        u.reg_write(UC_ARM_REG_R0,ret)
    def go(s,a,end):
        sp=0x2003f000;s.u.reg_write(UC_ARM_REG_SP,sp);s.u.reg_write(UC_ARM_REG_LR,0x100001)
        keep=[s.u.reg_read(UC_ARM_REG_R4+i) for i in range(4)];s.u.emu_start(a|1,end,count=20000)
        assert s.u.reg_read(UC_ARM_REG_SP)==sp and s.u.reg_read(UC_ARM_REG_PC)==end,hex(s.u.reg_read(UC_ARM_REG_PC))
        return keep==[s.u.reg_read(UC_ARM_REG_R4+i) for i in range(4)]
    def boot(s):s.go(0xa7574,0xa758c)
    def ev(s,*e):s.q+=e;assert s.go(0xc5a7c,0x100000)
    def hr(s):
        assert s.go(0xe7846,0x100000);return struct.unpack('<f',s.m(REC,4))[0]
    def upd(s):
        s.u.reg_write(UC_ARM_REG_R4,REC);s.go(0xe77f4,0xe7800);return struct.unpack('<f',s.m(REC,4))[0]
def E(i,c,b=b''):return struct.pack('<HHH',i,0,c)+b
con=lambda c,role:E(0x10,c,bytes(9)+bytes([role])+bytes(20))
hvx=lambda c,d,h=0x5f:E(0x39,c,struct.pack('<HHHBxH',0,0,h,1,len(d))+d)
def ok(n,c):print('ok  ' if c else 'FAIL',n);assert c
s=Sim();s.boot();ok('two links enabled',s.log==[('enable','two',0)])
ok('no strap: stock no-value, connect started',s.hr()==65535 and s.log[-1][0]=='connect');print('    ',s.log[-1])
n=len(s.log);ok('no duplicate connect',s.hr()==65535 and len(s.log)==n)
s.ev(con(1,1),E(0x50,1));ok('phone events delivered while connecting',s.seen==[(0x10,1),(0x50,1)])
s.seen=[];s.ev(con(0,2));ok('strap connected, hidden, CCCD write',s.seen==[] and s.log[-1]==('write',0,'0100600000000200','0100',0))
s.ev(hvx(0,b'\0\x58'));ok('88 bpm read+update',s.hr()==88 and s.upd()==88)
s.ev(hvx(0,b'\x11\x59\0\0\0'));ok('16-bit format 89',s.hr()==89)
s.ev(hvx(0,b'\0'),hvx(0,b'\0\x20',0x70));ok('short / foreign notifications ignored',s.hr()==89 and s.seen==[])
s.ev(hvx(1,b'\0\x20'),E(0x1f,1,bytes(8)));ok('phone events still delivered',s.seen==[(0x39,1),(0x1f,1)] and s.hr()==89)
s.seen=[];s.ev(E(0x1f,0,struct.pack('<4H',12,24,0,300)),E(0x21,0),E(0x23,0),E(0x52,0),E(0x55,0),E(0x26,0xffff));ok('strap requests answered',s.seen==[(0x26,0xffff)]);print('    ',s.log[-5:])
s.ev(E(0x11,0,b'\x08'));n=len(s.log);ok('disconnect clears value, reconnects',s.hr()==65535 and s.log[-1][0]=='connect' and len(s.log)==n+1)
s=Sim();s.boot();s.fail={0x8c};s.hr();s.hr();ok('failed connect retried',[x[0] for x in s.log].count('connect')==2)
s=Sim();s.boot();s.hr();s.fail={0xa3};s.ev(con(0,2));ok('failed subscribe drops link',s.log[-1]==('0x76',0,0x13))
s=Sim(0x20005000);s.boot();ok('RAM fallback, stock HR, no connect',s.log==[('enable','two',4),('enable','stock',0)] and s.hr()==65535 and len(s.log)==2)
s=Sim();s.boot();s.u.mem_write(REC+24,b'\1\1');s.u.mem_write(REC,struct.pack('<f',77));ok('ANT value kept without strap',s.hr()==77)
print('ALL PASS')
