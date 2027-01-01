"""Raw ATT client at LOW security: does the strap send heart rate on an unencrypted link? Ends within ~35 s."""
import ctypes, os, socket, struct, sys, time
addr = bytes.fromhex(sys.argv[1].replace(':', ''))[::-1]
AT = {'public': 1, 'random': 2}[sys.argv[2]]
libc = ctypes.CDLL(None, use_errno=True)
s = socket.socket(31, socket.SOCK_SEQPACKET, 0)          # AF_BLUETOOTH, L2CAP
def sa(a, t): return struct.pack('<HH6sHBx', 31, 0, a, 4, t)
def call(f, a):
    if f(s.fileno(), a, len(a)):
        e = ctypes.get_errno(); sys.exit(f'{f.__name__}: {os.strerror(e)}')
call(libc.bind, sa(bytes(6), 1))
s.setsockopt(274, 4, struct.pack('BB', 1, 0))            # BT_SECURITY = LOW
s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack('ll', 12, 0))
t0 = time.time(); call(libc.connect, sa(addr, AT)); print(f'connected in {time.time()-t0:.1f}s')
sec = lambda: s.getsockopt(274, 4, 2)[0]
s.settimeout(4)
def req(p):
    s.send(p)
    while True:
        r = s.recv(512)
        if r[0] == 0x02: s.send(b'\x03\x17\x00'); continue      # peer MTU request
        if r[0] in (0x1b, 0x1d) or not r[0] & 1: print('  other pdu', r.hex()); continue
        return r
print('security level', sec())
r = req(struct.pack('<BHHHH', 0x06, 1, 0xffff, 0x2800, 0x180d)); print('find 180d', r.hex())
if r[0] != 7: sys.exit('no heart rate service')
lo, hi = struct.unpack_from('<HH', r, 1)
r = req(struct.pack('<BHHH', 0x08, lo, hi, 0x2803)); print('chars', r.hex())
n = r[1]; val = None
for i in range(2, len(r), n):
    h, prop, vh, u = struct.unpack_from('<HBHH', r, i); print(f'  char {u:#x} value handle {vh:#x} props {prop:#x}')
    if u == 0x2a37: val = vh
r = req(struct.pack('<BHH', 0x04, val + 1, hi)); print('descriptors', r.hex())
cccd = next(struct.unpack_from('<H', r, i)[0] for i in range(2, len(r), 4) if r[i+2:i+4] == b'\x02\x29')
r = req(struct.pack('<BHH', 0x12, cccd, 1)); print(f'CCCD {cccd:#x} write ->', r.hex(), 'security', sec())
if r[0] == 0x13:
    end = time.time() + 12; k = 0
    while time.time() < end and k < 5:
        try: p = s.recv(512)
        except TimeoutError: continue
        print('  pdu', p.hex()); k += p[0] == 0x1b
    print('notifications', k, 'security', sec())
    print('CCCD off ->', req(struct.pack('<BHH', 0x12, cccd, 0)).hex())
s.close()
