"""Scenario test of the patch inside the real firmware image, with a fake SoftDevice.

Needs the stock files in ./firmware:  uv run --no-project --with unicorn python tests/emulate.py
"""
import os,struct,sys
from unicorn import *; from unicorn.arm_const import *
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.dont_write_bytecode=True;import rider460 as p
STOCK=p.load('img.bin');PEER=p.peer_bytes('AA:BB:CC:DD:EE:FF')
IMAGES={v:p.patched(STOCK,PEER,v)[0x1000:0xc2000] for v in('helio','helio-diag')};IMAGES['stock']=STOCK[0x1000:0xc2000]
INIT=0x20006a34;DRIVERS=0x20006d28   # default heart rate record (values from the stock image), driver registry
DEFAULT=bytes.fromhex('00ff7f47'+'00'*8+'ff00000004000000'+'00'*4+'000100000800000013000000f401000000000000')
REC=0x20036618
class Sim:
    def __init__(s,need=0x20003800,v='helio'):
        u=s.u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
        u.mem_map(0,0x200000);u.mem_map(0x20000000,0x40000);u.mem_map(0xe000e000,0x1000);u.mem_write(0x31000,IMAGES[v]);u.mem_write(INIT,DEFAULT);u.mem_write(DRIVERS+0x6a,b'\1')
        u.mem_write(0xe000ed88,struct.pack('<I',0xf<<20));u.reg_write(UC_ARM_REG_FPEXC,0x40000000)
        s.need=need;s.log=[];s.q=[];s.seen=[];s.cfg={};s.fail=set();s.busy=0
        u.hook_add(UC_HOOK_INTR,s.svc)
        u.hook_add(UC_HOOK_CODE,s.obs,begin=0xc5a94,end=0xc5a94)   # stock observer loop: record and skip delivery
        for a,f in((0x6f8ac,None),(0x95496,None),(0x735b8,None),(0x955fc,1),(0x9529a,0xe7a48),(0x952fa,1)):   # RTOS and list helpers
            u.hook_add(UC_HOOK_CODE,s.stub,f,a,a)
    def stub(s,u,a,n,f):
        if f is not None:u.reg_write(UC_ARM_REG_R0,f)
        u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    def r(s,n):return s.u.reg_read(UC_ARM_REG_R0+n)
    def m(s,a,n):return bytes(s.u.mem_read(a,n))
    def obs(s,u,a,n,_):
        e=s.m(u.reg_read(UC_ARM_REG_SP)+16,6);s.seen.append(struct.unpack('<HHH',e)[::2]);u.reg_write(UC_ARM_REG_PC,0xc5aa8|1)
    def svc(s,u,n,_):
        k=s.m(u.reg_read(UC_ARM_REG_PC)-2,1)[0];ret=4 if k in s.fail else 0
        if k==0xa5 and s.busy:s.busy-=1;ret=17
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
        else:s.log.append((hex(k),s.r(0),s.r(1) if k in(0x76,0xa5,0xb5) else s.m(s.r(1),8).hex() if s.r(1) else 0))
        u.reg_write(UC_ARM_REG_R0,ret)
    def go(s,a,end,r0=0):
        sp=0x2003f000;s.u.reg_write(UC_ARM_REG_SP,sp);s.u.reg_write(UC_ARM_REG_LR,0x100001);s.u.reg_write(UC_ARM_REG_R0,r0)
        keep=[s.u.reg_read(UC_ARM_REG_R4+i) for i in range(4)];s.u.emu_start(a|1,end,count=20000)
        assert s.u.reg_read(UC_ARM_REG_SP)==sp and s.u.reg_read(UC_ARM_REG_PC)==end,hex(s.u.reg_read(UC_ARM_REG_PC))
        return keep==[s.u.reg_read(UC_ARM_REG_R4+i) for i in range(4)]
    def init(s):s.go(0xe7968,0x100000)        # stock heart rate driver init: default record -> live record
    def ble(s):s.go(0xa7574,0xa758c)
    def boot(s):s.init();s.ble()
    def poll(s):assert s.go(0xe782e,0x100000)  # one cycle of the sensor task
    def source(s):assert s.go(0x6f78a,0x100000,3);return s.r(0)   # stock choice of the heart rate source: 4 = driver, 14 = none
    def shown(s):s.poll();return s.hr() if s.source()==4 else None
    def ev(s,*e):s.q+=e;assert s.go(0xc5a7c,0x100000)
    def hr(s):
        assert s.go(0xe7846,0x100000);return struct.unpack('<f',s.m(REC,4))[0]
    def live(s):return struct.unpack('<f',s.m(REC,4))[0]   # what the stock update left in the live record
def E(i,c,b=b''):return struct.pack('<HHH',i,0,c)+b
con=lambda c,role:E(0x10,c,bytes(9)+bytes([role])+bytes(20))
hvx=lambda c,d,h=0x5f:E(0x39,c,struct.pack('<HHHBxH',0,0,h,1,len(d))+d)
def ok(n,c):print('ok  ' if c else 'FAIL',n);assert c
for order in('init first','BLE first'):
    s=Sim()
    for f in((s.init,s.ble) if order=='init first' else (s.ble,s.init)):f()
    ok(order+': two links enabled, nothing started',s.log==[('enable','two',0)])
    ok(order+': no source, connect started by the sensor task',s.shown() is None and s.log[-1][0]=='connect')
print('    ',s.log[-1])
n=len(s.log);ok('no duplicate connect',s.shown() is None and len(s.log)==n)
s.ev(con(1,1),E(0x50,1));ok('phone events delivered while connecting',s.seen==[(0x10,1),(0x50,1)])
s.seen=[];s.ev(con(0,2));ok('strap connected, hidden, CCCD write',s.seen==[] and s.log[-1]==('write',0,'0100600000000200','0100',0))
ok('still no source before the first value',s.shown() is None)
s.ev(hvx(0,b'\0\x58'));ok('88 bpm selected and shown without ANT',s.poll() is None and s.live()==88 and s.shown()==88)
s.ev(hvx(0,b'\x11\x59\0\0\0'));ok('16-bit format 89',s.shown()==89)
s.ev(hvx(0,b'\0'),hvx(0,b'\0\x20',0x70));ok('short / foreign notifications ignored',s.shown()==89 and s.seen==[])
s.ev(hvx(1,b'\0\x20'),E(0x1f,1,bytes(10)));ok('phone events still delivered',s.seen==[(0x39,1),(0x1f,1)] and s.shown()==89)
s.seen=[];want=struct.pack('<4H',12,24,0,300)
s.ev(E(0x1f,0,b'\0\0'+want),E(0x21,0),E(0x23,0),E(0x52,0),E(0x55,0),E(0x26,0xffff))
ok('strap requests answered',s.seen==[(0x26,0xffff)] and ('0x75',0,want.hex()) in s.log);print('    ',s.log[-5:])
s.ev(E(0x11,0,b'\x08'));n=len(s.log);ok('disconnect clears value, reconnects',s.shown() is None and s.log[-1][0]=='connect' and len(s.log)==n+1)
s.ev(con(0,2),hvx(0,b'\0\x5a'));ok('value back after reconnecting',s.shown()==90)
cfgs=[]
for v,need in(('stock',0x20002a00),('helio',0x20005000),('helio',0x20003800)):
    s=Sim(need,v);s.ble();cfgs.append((s.cfg[0x20],s.cfg[0x40]))
ok('fallback configuration equals stock',cfgs[0]==cfgs[1])
ok('two links: stock plus one link and one central role',cfgs[2]==(cfgs[0][0][:2]+b'\2'+cfgs[0][0][3:],cfgs[0][1][:2]+b'\1'+cfgs[0][1][3:]))
s=Sim();s.boot();s.fail={0x8c};s.poll();s.poll();ok('failed connect retried',[x[0] for x in s.log].count('connect')==2)
s=Sim();s.boot();s.poll();s.fail={0xa3};s.ev(con(0,2));ok('failed subscribe drops link',s.log[-1]==('0x76',0,0x13))
s=Sim(0x20005000);s.boot();ok('RAM fallback, no source, no connect',s.log==[('enable','two',4),('enable','stock',0)] and s.shown() is None and len(s.log)==2)
for v in('stock','helio'):
    s=Sim(v=v);s.init();s.u.mem_write(REC+24,b'\1\1');s.u.mem_write(REC+40,b'\5');s.u.mem_write(REC,struct.pack('<f',77))
    ok(v+': connected ANT sensor selected',s.source()==4 and s.hr()==77)
s=Sim(v='stock');s.init();ok('stock: no source without ANT',s.source()==14)
s=Sim(0x20005000,'helio-diag');s.boot();ok('diag: 150 without two links',s.shown()==150)
s=Sim(v='helio-diag');s.boot();s.fail={0x8c};ok('diag: 165 connect refused',s.shown()==165)
s.fail=set();ok('diag: 180 searching',s.shown()==180)
s.ev(con(0,2));ok('diag: 195 connected without data',s.shown()==195)
s.ev(hvx(0,b'\0\x58'));ok('diag: real value',s.shown()==88)
S=0x20004a48   # recorder state: +1 = record heart rate, +0x40 = heart rate sample
def ride(s):   # the real start-of-ride check, up to the instruction that stores the flag
    u=s.u;u.mem_write(S+1,b'\x55');u.reg_write(UC_ARM_REG_R5,S);u.reg_write(UC_ARM_REG_SP,0x2003f000)
    u.emu_start(0x9d046|1,0x9d054,count=20000);assert u.reg_read(UC_ARM_REG_PC)==0x9d054 and u.reg_read(UC_ARM_REG_SP)==0x2003f000
    return s.m(S+1,1)[0]
def fields(s):   # the real FIT record definition, as handed to the writer
    d=[];u=s.u
    h=u.hook_add(UC_HOOK_CODE,lambda u,a,n,_:(d.append(s.m(s.r(1),s.r(2))),s.stub(u,a,n,0)),begin=0xbe440,end=0xbe440)
    s.go(0x9c54c,0x100000);u.hook_del(h);d=d[0];return [d[5+3*i] for i in range(d[4])]
s=Sim(v='stock');s.init();ok('stock: no ANT sensor, heart rate left out of the ride',ride(s)==0 and 3 not in fields(s))
s=Sim();s.boot();s.poll();ok('ride started before the strap connects: heart rate field present',ride(s)==1 and 3 in fields(s));print('    ',fields(s))
s.ev(con(0,2),hvx(0,b'\0\x58'));ok('ride started with the strap connected: same',ride(s)==1 and 3 in fields(s))
s=Sim(0x20005000);s.boot();ok('RAM fallback records like stock',ride(s)==0 and 3 not in fields(s))
for v in('stock','helio'):
    s=Sim(v=v);s.init();s.u.mem_write(REC+24,b'\1\1');s.u.mem_write(REC+40,b'\5');ok(v+': connected ANT sensor recorded',ride(s)!=0 and 3 in fields(s))
CTX,CB,APP=(struct.unpack('<I',STOCK[a-0x30000:][:4])[0] for a in(0xa7c80,0xa7c84,0xa77d0));CTX+=0x40   # GATT module, its callback, app BLE state
def phone(v,c,busy=0):   # real GATT module: phone connects on handle c and negotiates; returns SoftDevice calls and what the app learned
    s=Sim(v=v);s.busy=busy;u=s.u;u.reg_write(UC_ARM_REG_R1,CB);s.go(0xc5be0,0x100000,CTX);u.mem_write(APP+0x22,struct.pack('<H',c));u.mem_write(APP+0x19,b'\0');s.same=True
    for e in(con(c,1),E(0x55,c,b'\x05\x02'),E(0x23,c,struct.pack('<4H',251,251,2120,2120)),E(0x24,c,struct.pack('<4H',251,251,2120,2120)),E(0x3a,c,struct.pack('<HHH',0,0,247)),E(0x26,0xffff)):
        u.mem_write(0x2003e000,e+bytes(60));u.reg_write(UC_ARM_REG_R1,CTX);s.go(0xc5c18,0x100000,0x2003e000);s.same&=s.m(0x2003e000,len(e))==e
    return s.log,(s.m(APP+0x19,1),s.m(APP+0x34,8)),s.m(CTX,14),s.same
base=phone('stock',0);print('    ',base[0],base[1])
ok('stock: phone on handle 0 gets its MTU answer',('0xb5',0,153) in base[0])
ok('stock: phone on handle 1 gets no answer',phone('stock',1)[0]==[])
for v in('helio','helio-diag'):
    ok(v+': handle 0 as stock',phone(v,0)==base)
    for c in(1,2):
        g=phone(v,c);ok(f'{v}: phone on handle {c} negotiates like stock on 0',g==([(x[0],c)+x[2:] for x in base[0]],)+base[1:])
for busy in(1,2):   # SoftDevice busy: retried until it succeeds or the phone's own request settles the MTU
    base=phone('stock',0,busy);ok(f'stock: MTU request retried after {busy} busy',[x[0] for x in base[0]].count('0xa5')==2)
    ok('helio: same on handle 1',phone('helio',1,busy)==([(x[0],1)+x[2:] for x in base[0]],)+base[1:])
print('ALL PASS')
