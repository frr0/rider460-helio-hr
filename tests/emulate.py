"""Scenario test of the patch inside the real firmware image, with a fake SoftDevice.

Needs the stock files in ./firmware:  uv run --no-project --with unicorn python tests/emulate.py
"""
import os,struct,sys
from unicorn import *; from unicorn.arm_const import *
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.dont_write_bytecode=True;import rider460 as p
STOCK=p.load('img.bin');PEER=p.peer_bytes('AA:BB:CC:DD:EE:FF')
IMAGES={v:p.patched(STOCK,PEER,v)[0x1000:0xc2000] for v in('helio','helio-diag')};IMAGES['stock']=STOCK[0x1000:0xc2000]
TRAINER='11:22:33:44:55:66,random,0x21,0x22,0x31,0x32,100'
IMAGES['trainer']=p.patched(STOCK,PEER,'helio',True,p.trainer_bytes(TRAINER))[0x1000:0xc2000]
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
            c=s.cfg[0x40][2];n=s.need+0x500*(c-1) if c else 0x20002a00;ret=4 if struct.unpack('<I',s.m(s.r(0),4))[0]<n else 0
            s.log.append(('enable',('stock','two','three')[c],ret))
        elif k==97:
            if s.q:u.mem_write(s.r(0),s.q.pop(0))
            else:ret=5
        elif k==0x8c:s.log.append(('connect',s.m(s.r(0),7).hex(),s.m(s.r(1),13).hex(),struct.unpack('<4H',s.m(s.r(2),8)),s.r(3),ret))
        elif k==0xa3:
            w=s.m(s.r(1),12);v=struct.unpack_from('<I',w,8)[0];s.log.append(('write',s.r(0),w[:8].hex(),s.m(v,struct.unpack_from('<H',w,6)[0]).hex(),ret))
        else:s.log.append((hex(k),s.r(0),s.r(1) if k in(0x76,0xa4,0xa5,0xb5) else s.m(s.r(1),8).hex() if s.r(1) else 0))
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
def file_id(v,kind):   # the real file_id writer, as handed to the FIT writer
    s=Sim(v=v);d=[];h=lambda u,a,n,_:(d.append(s.m(s.r(1),15)),s.stub(u,a,n,0))
    for a in(0xbe440,0xbe456):s.u.hook_add(UC_HOOK_CODE,h,begin=a,end=a)
    s.u.mem_write(0x2003732a,struct.pack('<H',2205));s.go(0x9c368,0x100000,kind);return d[1]
ok('stock ride: Bryton Rider 460',struct.unpack_from('<HH',file_id('stock',1),8)==(267,2205))
ok('Garmin option off: both files as stock',all(file_id('helio',k)==file_id('stock',k) for k in(1,2)))
g,b=file_id('trainer',1),file_id('stock',1)
ok('Garmin option on: ride names an Edge 1050, nothing else changes',struct.unpack_from('<HH',g,8)==(1,4440) and g[:8]+g[12:]==b[:8]+b[12:])
ok('Garmin option on: summary file as stock',file_id('trainer',2)==file_id('stock',2))

CTL,FEC,MODE=0x20005efc,0x2003646c,0x20008fce   # trainer driver (+16 on, +17 present), FE-C receiver, 0 = known 1 = closed 2 = pairing
STRAP,BIKE='00ffeeddccbbaa','02665544332211'
def trainer(need=0x20003800,on=1,mode=0):
    s=Sim(need,'trainer');s.u.mem_write(0x20004710,b'\xa5'*16);s.boot();s.u.mem_write(CTL+16,bytes([on,1]));s.u.mem_write(MODE,bytes([mode]));s.u.mem_write(FEC,b'\2')   # 2 = the stock code has opened its ANT channel
    s.posts=[];s.ant=[]
    s.u.hook_add(UC_HOOK_CODE,lambda u,a,n,_:(s.posts.append((s.r(0),s.r(1),struct.unpack('<I',s.m(s.r(3)+4,4))[0])),s.stub(u,a,n,0)),begin=0x6fbf8,end=0x6fbf8)
    s.u.hook_add(UC_HOOK_CODE,lambda u,a,n,_:(s.ant.append(s.m(s.r(0),8)),s.stub(u,a,n,0)),begin=0x96498,end=0x96498);return s
timeout=E(0x1b,0xffff,b'\0\0\2'+bytes(9))   # parameters are 4-byte aligned
rsp=lambda c,st=0:E(0x38,c,struct.pack('<HH',st,0)+bytes(8))
ind=lambda c,d=b'\x80\0\1':E(0x39,c,struct.pack('<HHHBxH',0,0,0x31,2,len(d))+d)
bike=lambda c,d:hvx(c,d,0x21)
calls=lambda s:[x[1] for x in s.log if x[0]=='connect']
fec=lambda s:(s.m(FEC,1)[0],*struct.unpack('<fBBxxff',s.m(FEC+4,16))[0:1],*struct.unpack('<ff',s.m(FEC+12,8)),struct.unpack('<H',s.m(FEC+42,2))[0])
s=trainer();ok('three links, 16 bytes taken from the SoftDevice, state cleared',s.log==[('enable','three',0)] and s.m(0x20004710,16)==bytes(16))
s=trainer(0x20004400);ok('no RAM for three links: strap only',[x[1] for x in s.log]==['three','two']);s.poll();s.ev(con(0,2));s.ev(hvx(0,b'\0\x58'))
ok('strap-only fallback works, SoftDevice RAM untouched',s.shown()==88 and calls(s)==[STRAP] and s.m(0x20004710,16)==b'\xa5'*16)
s=trainer(0x20005000);ok('no RAM at all: stock',[x[1] for x in s.log]==['three','two','stock']);s.poll();ok('and nothing is searched',calls(s)==[])
base=Sim(0x20002a00,'stock');base.ble();ok('stock fallback configuration equals stock',(s.cfg[0x20],s.cfg[0x40])==(base.cfg[0x20],base.cfg[0x40]))
s=trainer(on=0)
for _ in range(3):s.poll();s.ev(timeout)
ok('trainer switched off: only the strap is searched',calls(s)==[STRAP]*3)
s=trainer()
for _ in range(4):s.poll();s.poll();s.ev(timeout)
ok('strap and trainer searched in turns',calls(s)==[STRAP,BIKE]*2 and s.seen==[])
s.poll();s.ev(con(1,2),hvx(1,b'\0\x58'));s.poll();ok('strap connected: trainer searched at once',s.shown()==88 and calls(s)[-1]==BIKE)
s.ev(con(0,1));s.seen=[];n=len(s.log);s.ev(con(2,2));s.poll()
ok('trainer on handle 2, hidden, data CCCD first',s.seen==[] and s.log[n:]==[('write',2,'0100220000000200','0100',0)])
s.poll();ok('waits for the answer',len(s.log)==n+1)
s.ev(rsp(2));s.poll();ok('then control point CCCD',s.log[-1]==('write',2,'0100320000000200','0200',0))
s.ev(rsp(2));s.poll();ok('then request control',s.log[-1]==('write',2,'0100310000000100','00',0))
s.ev(rsp(2));n=len(s.log);s.poll();ok('command waits for its indication',len(s.log)==n)
s.ev(ind(2));ok('indication confirmed',s.log[-1]==('0xa4',2,0x31));s.poll();ok('then start',s.log[-1][3]=='07');s.ev(rsp(2),ind(2));n=len(s.log);s.poll();ok('then idle',len(s.log)==n)
s.ev(bike(2,struct.pack('<HHHh',0x44,3600,180,250)));ok('values are not decoded in the event task',s.m(FEC,1)==b'\2')
s.poll();f=fec(s);print('    ',f);ok('36 km/h, 90 rpm, 250 W through the stock FE-C decoder; connected',f[0]==5 and abs(f[1]-36)<.1 and f[2:4]==(90,250))
ID=0x5566|1;ok('stock "trainer connected" message with the ID',s.posts==[(8,3,ID)] and f[4]==ID)
s.ev(bike(2,struct.pack('<HHHH3sHh',0x6e|0,3000,0,160,b'\0\0\0',5,200)[:13]));s.poll()
s.ev(bike(2,struct.pack('<HHHHHhh',0x6e,3000,1,160,1,5,200)));s.poll();f=fec(s);ok('average fields and resistance skipped',abs(f[1]-30)<.1 and f[2:4]==(80,200) and len(s.posts)==1)
s.ev(bike(2,struct.pack('<HHH3s',0x10,1800,7,b'')[:6]));s.poll();ok('truncated notification ignored',abs(fec(s)[1]-30)<.1)
s.ev(bike(2,struct.pack('<HH',1|0x40,300)),);s.poll();f=fec(s);ok('split notification keeps the other values',abs(f[1]-30)<.1 and f[2:4]==(80,300))
s.ev(bike(2,struct.pack('<HHh',0x40,0,-20)));s.poll();ok('negative power is 0',fec(s)[3]==0)
def cmd(a,*f):   # a real stock command function, then the next sensor cycle
    for i,x in enumerate(f):s.u.reg_write(UC_ARM_REG_S0+i,struct.unpack('<I',struct.pack('<f',x))[0])
    s.go(a,0x100000,int(f[0]));n=len(s.log);s.poll();w=[x[3] for x in s.log[n:] if x[0]=='write'];s.ev(rsp(2),ind(2));return w
ok('stock target power 215 W',cmd(0xa6712,215)==['05d700'])
ok('stock grade 3 % and -4 %',[cmd(0xa6770,g,0.0) for g in(3,-4)]==[['110000'+struct.pack('<h',g*100).hex()+'2833'] for g in(3,-4)])
w=[cmd(0xa66e0,v) for v in(0,50,100)];print('    ',w);ok('stock resistance 0, 50, 100 %',w==[['0400'],['0432'],['0464']])
ok('nothing sent over ANT',s.ant==[]);ok('other pages are dropped',cmd(0xa67fa,0)==[] and s.ant==[])
s.go(0xa6712,0x100000,100);s.poll();n=len(s.log);s.go(0xa6712,0x100000,120);s.go(0xa6712,0x100000,130)
for _ in range(49):s.poll()
ok('busy: newest command kept, sent after the wait even without an answer',len(s.log)==n);s.poll();s.poll();ok('   ',s.log[-1][3]=='058200' and len(s.log)==n+1)
s.ev(E(0x11,2,b'\x08'));ok('trainer lost: searching; strap and phone unaffected',s.m(FEC,1)==b'\3' and s.shown()==88 and calls(s)[-1]==BIKE)
s.go(0xa6712,0x100000,100);ok('without a BLE trainer commands go to ANT as in stock',len(s.ant)==1 and s.ant[0][0]==0x31)
s.ev(con(2,2));s.ev(bike(2,struct.pack('<HHHh',0x44,3600,180,250)));s.poll();ok('back after reconnecting',fec(s)[0]==5 and s.posts[-1]==(8,3,ID))
s.u.mem_write(CTL+16,b'\0');s.u.mem_write(MODE,b'\1');s.poll();ok('switched off in the menu: link dropped',s.log[-1]==('0x76',2,0x13));s.ev(E(0x11,2,b'\x16'));n=len(calls(s));s.poll();ok('not searched; receiver left at 3, so that the stock code still closes its ANT channel',s.m(FEC,1)==b'\3' and len(calls(s))==n)
def ready(mode=0):
    s=trainer(mode=mode);s.poll();s.ev(timeout);s.poll();s.ev(con(0,2))
    for e in((rsp(0),),(rsp(0),),(rsp(0),ind(0)),(rsp(0),ind(0))):s.poll();s.ev(*e)
    return s
W=lambda s:[x[3] for x in s.log if x[0]=='write']
s=ready();s.u.mem_write(FEC,b'\0');s.ev(bike(0,struct.pack('<HHHh',0x44,3600,180,250)));s.poll();ok('ANT channel not open: receiver not touched',s.m(FEC,1)==b'\0' and s.posts==[])
s.u.mem_write(FEC,b'\2');s.poll();ok('handed over once it is open',fec(s)[0]==5 and fec(s)[3]==250)
s.u.mem_write(FEC,b'\0');s.ev(E(0x11,0,b'\x08'));ok('stock close first, then link loss: stays closed',s.m(FEC,1)==b'\0')
s=ready();s.go(0xa6712,0x100000,100);s.fail={0xa3};s.poll();s.fail=set();s.poll();ok('refused write is repeated',W(s)[-2:]==['056400']*2);n=len(W(s));s.ev(rsp(0),ind(0));s.poll();ok('and sent only once',len(W(s))==n)
s.go(0xa6712,0x100000,100);s.poll();s.ev(rsp(0),ind(0,b'\x80\5\5'))
for _ in range(2):s.poll();s.ev(rsp(0),ind(0))
s.go(0xa6712,0x100000,90);s.poll();ok('control lost: requested again before the next command',W(s)[-4:]==['056400','00','07','055a00'])
s=ready();h=s.u.hook_add(UC_HOOK_CODE,lambda u,a,n,_:u.mem_write(0x20004710,b'\0'),begin=0xa65c0,end=0xa65c0);s.ev(bike(0,struct.pack('<HHHh',0x44,3600,180,250)));s.poll();ok('link lost while handing over values: searching',s.m(FEC,1)==b'\3')
s=trainer(mode=2);s.poll();s.ev(timeout);s.poll();s.ev(con(0,2),bike(0,struct.pack('<HHHh',0x44,0,0,0)));s.poll();ok('pairing menu: trainer found with its ID',s.posts==[(8,0,ID)])
for v in('stock','helio'):
    s=Sim(v=v);r=[];s.u.hook_add(UC_HOOK_CODE,lambda u,a,n,_:(r.append(s.m(s.r(0),8)[0]),s.stub(u,a,n,0)),begin=0x96498,end=0x96498);s.boot();s.go(0xa6712,0x100000,100);ok(v+': no BLE trainer set, ANT trainer command sent',r==[0x31])
print('ALL PASS')
