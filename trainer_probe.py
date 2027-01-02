#!/usr/bin/env python3
"""Ask a BLE smart trainer (FTMS) for what rider460.py --trainer needs. Takes up to ~40 s; sends no control commands.

  trainer_probe.py AA:BB:CC:DD:EE:FF public|random

Turn the pedals while it runs, and close any app that is connected to the trainer.
"""
import ctypes, os, re, socket, struct, sys, time

ERRORS = {0x05: 'authentication required', 0x08: 'authorization required', 0x0c: 'longer key required', 0x0f: 'encryption required'}


def connect(mac, kind):
    libc = ctypes.CDLL(None, use_errno=True)
    s = socket.socket(31, socket.SOCK_SEQPACKET, 0)          # AF_BLUETOOTH, L2CAP
    s.setsockopt(274, 4, struct.pack('BB', 1, 0))            # BT_SECURITY = LOW, as on the Rider
    s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack('ll', 12, 0))
    for f, addr, t in ((libc.bind, bytes(6), 1), (libc.connect, bytes.fromhex(mac.replace(':', ''))[::-1], kind)):
        a = struct.pack('<HH6sHBx', 31, 0, addr, 4, t)
        if f(s.fileno(), a, len(a)):
            sys.exit(f'{f.__name__}: {os.strerror(ctypes.get_errno())}')
    s.settimeout(5)
    return s


def request(s, pdu):
    s.send(pdu)
    while True:
        r = s.recv(512)
        if r[0] == 0x02:
            s.send(b'\x03\x17\x00')                          # the trainer's own MTU request
        elif r[0] == 0x01 or r[0] == pdu[0] + 1:
            return r


def discover(ask):
    """ask(pdu) -> response. Returns {uuid: (value handle, CCCD handle)} of the Fitness Machine service."""
    r = ask(struct.pack('<BHHHH', 0x06, 1, 0xffff, 0x2800, 0x1826))
    if r[0] != 0x07:
        sys.exit('no Fitness Machine service (0x1826): this trainer does not speak FTMS')
    first, last = struct.unpack_from('<HH', r, 1)
    chars, h = [], first
    while h <= last:
        r = ask(struct.pack('<BHHH', 0x08, h, last, 0x2803))
        if r[0] != 0x09:
            break
        for i in range(2, len(r), r[1]):
            h, _, value = struct.unpack_from('<HBH', r, i)
            chars.append((h, value, struct.unpack_from('<H', r, i + 5)[0] if r[1] == 7 else None))
        h += 1
    found = {}
    for n, (_, value, uuid) in enumerate(chars):
        end, cccd, h = chars[n+1][0] - 1 if n + 1 < len(chars) else last, 0, value + 1
        while h <= end and not cccd:
            r = ask(struct.pack('<BHH', 0x04, h, end))
            if r[0] != 0x05 or r[1] != 1:
                break
            for i in range(2, len(r), 4):
                h, kind = struct.unpack_from('<HH', r, i)
                cccd = h if kind == 0x2902 else cccd
            h += 1
        found[uuid] = value, cccd
    return found


def main(argv):
    if len(argv) != 2 or argv[1] not in ('public', 'random') or not re.fullmatch(r'([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', argv[0]):
        sys.exit(__doc__)
    s = connect(argv[0], 1 if argv[1] == 'public' else 2)
    found = discover(lambda pdu: request(s, pdu))
    data, control = found.get(0x2ad2, (0, 0)), found.get(0x2ad9, (0, 0))
    if not all(data):
        sys.exit('no Indoor Bike Data (0x2ad2): not usable')
    top = 200
    if 0x2ad6 in found:
        r = request(s, struct.pack('<BH', 0x0a, found[0x2ad6][0]))
        if r[0] == 0x0b and len(r) >= 5:
            top = max(struct.unpack_from('<h', r, 3)[0], 0)
    if not all(control):
        control = 0, 0
        print('note: no control point, so the Rider can only read this trainer')
    for name, cccd, value in (('data', data[1], 1), ('control', control[1], 2)):
        r = request(s, struct.pack('<BHH', 0x12, cccd, value)) if cccd else b'\x13'
        if r[0] != 0x13:
            sys.exit(f'{name}: subscription refused, {ERRORS.get(r[4], hex(r[4]))}: not usable')
    end, seen = time.time() + 12, 0
    while time.time() < end and seen < 3:
        try:
            p = s.recv(512)
        except TimeoutError:
            continue
        if p[0] == 0x1b and struct.unpack_from('<H', p, 1)[0] == data[0]:
            print('data', p[3:].hex())
            seen += 1
    print(f'{seen} notifications' + ('' if seen else ': pedal and try again'))
    print('\n--trainer ' + ','.join([argv[0].upper(), argv[1], *(f'{h:#x}' for h in data + control), str(top)]))


if __name__ == '__main__':
    main(sys.argv[1:])
