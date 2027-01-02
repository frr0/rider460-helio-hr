#!/usr/bin/env python3
"""Patch a Bryton Rider 460 (firmware R045 only) to read heart rate from one BLE strap.

  rider460.py status                       show what is installed (read-only)
  rider460.py backup FILE                  save a full dump of the device (read-only)
  rider460.py apply MAC [public|random]    install the patch for the strap with this address
  rider460.py diag MAC [public|random]     same patch, but without a heart rate it shows the connection stage:
                                           150 BLE setup failed, 165 connect refused, 180 searching, 195 no data yet
  rider460.py restore                      put the stock application pages back

Options for apply and diag:
  --garmin-fit                             rides name a Garmin Edge 1050 as their recorder
  --trainer SETTINGS                       also connect to one BLE smart trainer; trainer_probe.py prints SETTINGS

Needs root, sg_raw (sg3_utils), the device in Engineer Mode, and the stock img.bin and iap.bin in ./firmware.

The bootloader dispatches on CDB byte 6 WITHOUT checking the opcode, so even a READ can write or erase flash.
Only sub-commands 0x04 (bootloader sum), 0x0d (2 KB readback) and 0x0c (2 KB write) are ever sent from here,
and 0x0c only to the seven application pages in PAGES.
"""
import glob, hashlib, json, os, re, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FIRMWARE = os.path.join(HERE, 'firmware')
SHA256 = {
    'img.bin': 'ffbfd84bd7e3c297740c7141bf6a8b3ba38bfe4fd973ab5ea595561c6bc0adbe',
    'iap.bin': 'c75b9715cfdc311c214368095c6ea6ae3036236b16104edeefdcda98677109c3',
}
CHUNK = 2048
BASE = 0x30000                      # img.bin offset 0 = flash 0x30000; chunks 0/1 are the DFU settings
APP = range(2, 386)                 # 0x31000..0xf0fff; page 0xf1000 is rewritten by the device (language)
PAGES = (0x9c000, 0x9d000, 0xa7000, 0xb9000, 0xc5000, 0xe7000, 0xf0000)
WRITABLE = [(p - BASE) // CHUNK + i for p in PAGES for i in (0, 1)]
PEER = 0xf0900                      # settings inside the patch: strap, FIT flag, trainer
SETTINGS = 26
NO_TRAINER = b'\xff' + bytes(17)
STOCK_BYTES = {0xa7588: '1ef070fa', 0xc5aba: '00bf04a1', 0xe784e: '08b95148', 0xe77f4: '9fed670a',
               0xe7830: 'fff796ff', 0xe7954: '95f82800', 0x9d04e: 'd2f770fb',
               0xc5c18: '02469088', 0xc5c6c: '0020a5df', 0xc5cd0: '32699047', 0xc5cf2: '3871b5df',
               0xc5d54: '30469047', 0xc5d6a: 'fff705ff', 0xc5d74: '0020a5df',
               0x9c39e: 'adf80a10', 0xb9534: 'dcf7b0bf'}


def peer_bytes(mac, kind='public'):
    if not re.fullmatch(r'([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', mac) or kind not in ('public', 'random'):
        sys.exit('expected an address like AA:BB:CC:DD:EE:FF, then public or random')
    return bytes([2 if kind == 'random' else 0]) + bytes.fromhex(mac.replace(':', ''))[::-1]


def trainer_bytes(text):
    """MAC,public|random,data,data CCCD,control,control CCCD,highest resistance (handles and resistance as numbers)"""
    mac, kind, *numbers = text.split(',') if text.count(',') == 6 else sys.exit('expected the line from trainer_probe.py')
    try:
        numbers = [int(n, 0) for n in numbers]
        if not all(0 <= n <= 0xffff for n in numbers) or not numbers[0] or not numbers[1]:
            raise ValueError
    except ValueError:
        sys.exit('wrong number in the trainer settings')
    return peer_bytes(mac, kind) + bytes(1) + struct.pack('<5H', *numbers)


def patched(img, peer, variant='helio', garmin=False, trainer=NO_TRAINER):
    out = bytearray(img)
    with open(os.path.join(HERE, 'src', variant + '.json')) as f:
        parts = [(int(a, 16), bytes.fromhex(h)) for a, h in json.load(f)]
    for addr, new in parts:
        o = addr - BASE
        if out[o:o+len(new)] != bytes.fromhex(STOCK_BYTES.get(addr, '00' * len(new))):
            sys.exit(f'{addr:#x}: stock bytes not found; nothing written')
        out[o:o+len(new)] = new
    out[PEER-BASE:PEER-BASE+SETTINGS] = peer + bytes([garmin]) + trainer
    return bytes(out)


def identify(now, img):
    """'stock', 'patched (...)' or None for the application part of a dump."""
    lo, hi = APP.start * CHUNK, APP.stop * CHUNK
    if now[lo:hi] == img[lo:hi]:
        return 'stock'
    settings = now[PEER-BASE:PEER-BASE+SETTINGS]
    peer, garmin, trainer = settings[:7], settings[7] == 1, settings[8:]
    for variant, label in (('helio', 'patched'), ('helio-diag', 'diagnostic patch')):
        if peer[0] in (0, 2) and now[lo:hi] == patched(img, peer, variant, garmin, trainer)[lo:hi]:
            extra = f', trainer {trainer[6:0:-1].hex(":").upper()}' if trainer != NO_TRAINER else ''
            extra += ', rides as Garmin Edge 1050' if garmin else ''
            return f'{label} (strap {peer[:0:-1].hex(":").upper()}, {"random" if peer[0] else "public"}{extra})'
    return None


def load(name):
    path = os.path.join(FIRMWARE, name)
    if not os.path.exists(path):
        sys.exit(f'{path} is missing, see README')
    with open(path, 'rb') as f:
        data = f.read()
    if hashlib.sha256(data).hexdigest() != SHA256[name]:
        sys.exit(f'{name} is not the R045 file this patch was made for; nothing sent')
    return data


def attribute(d, name):
    try:
        with open(f'{d}/{name}') as f:
            return f.read().strip()
    except OSError:
        return ''


def find_disk():
    for block in glob.glob('/sys/block/sd*'):
        d = os.path.realpath(block + '/device')
        while d != '/' and not os.path.exists(d + '/idVendor'):
            d = os.path.dirname(d)
        if d == '/':
            continue
        if (attribute(d, 'idVendor'), attribute(d, 'idProduct')) == ('0483', '5720'):
            name = attribute(d, 'product')
            if name != 'nRF52 USB MSC Demo':
                sys.exit(f'Bryton found, but not in Engineer Mode ({name!r}); nothing sent')
            return '/dev/' + os.path.basename(block)
    sys.exit('no Bryton disk found; nothing sent')


def read(disk, sub, k):
    if sub not in (0x04, 0x0d) or not 0 <= k < 0x10000:
        raise ValueError('refused read command')
    cdb = bytes([0x28, 0, 0, 0, k >> 8, k & 255, sub, 0, CHUNK // 512, 0])
    r = subprocess.run(['sg_raw', '-R', '-b', '-r', str(CHUNK), disk] + [f'{b:02x}' for b in cdb], capture_output=True)
    if r.returncode or len(r.stdout) != CHUNK:
        raise OSError(f'read {sub:#x} chunk {k} failed: {r.stderr.decode()[-300:]}')
    return r.stdout


def write(disk, k, data):
    """An even chunk erases its 4 KB page and writes the first half, the odd one writes the second half."""
    if k not in WRITABLE or len(data) != CHUNK:
        raise ValueError('refused write')
    cdb = bytes([0x2a, 0, 0, 0, k >> 8, k & 255, 0x0c, 0, CHUNK // 512, 0])
    with tempfile.NamedTemporaryFile() as f:
        f.write(data); f.flush()
        r = subprocess.run(['sg_raw', '-s', str(CHUNK), '-i', f.name, disk] + [f'{b:02x}' for b in cdb], capture_output=True)
    return r.returncode == 0


def matches(disk, k, data):
    try:
        return read(disk, 0x0d, k) == data
    except OSError as e:
        print(e)
        return False


def main(argv):
    argv, garmin, trainer = list(argv), False, NO_TRAINER
    if argv and argv[0] in ('apply', 'diag'):
        if '--garmin-fit' in argv:
            argv.remove('--garmin-fit')
            garmin = True
        if '--trainer' in argv[:-1]:
            i = argv.index('--trainer')
            trainer = trainer_bytes(argv[i+1])
            del argv[i:i+2]
    shapes = {'status': (1,), 'restore': (1,), 'backup': (2,), 'apply': (2, 3), 'diag': (2, 3)}
    if not argv or len(argv) not in shapes.get(argv[0], ()):
        sys.exit(__doc__)
    img, iap = load('img.bin'), load('iap.bin')
    want = img
    if argv[0] in ('apply', 'diag'):
        want = patched(img, peer_bytes(*argv[1:]), 'helio' if argv[0] == 'apply' else 'helio-diag', garmin, trainer)
    disk = find_disk()
    if int.from_bytes(read(disk, 0x04, 0)[:4], 'little') != sum(iap):
        sys.exit('unexpected bootloader; nothing written')
    if argv[0] == 'backup':
        with open(argv[1], 'xb') as f:
            for k in range(len(img) // CHUNK):
                f.write(read(disk, 0x0d, k))
        return print('saved', argv[1])
    now = bytearray(APP.stop * CHUNK)
    for k in APP:
        now[k*CHUNK:(k+1)*CHUNK] = read(disk, 0x0d, k)
    state = identify(bytes(now), img)
    print('now:', state or 'unknown')
    if argv[0] == 'status':
        return
    todo = [k for k in APP if now[k*CHUNK:(k+1)*CHUNK] != want[k*CHUNK:(k+1)*CHUNK]]
    if any(k not in WRITABLE for k in todo):    # the patched pages may hold another version of this patch
        sys.exit('the application differs from stock R045 outside the patched pages; nothing written')
    for page in sorted({k & ~1 for k in todo}):
        for attempt in (1, 2, 3):
            sent = [write(disk, k, want[k*CHUNK:(k+1)*CHUNK]) for k in (page, page + 1)]
            good = all(sent) and all(matches(disk, k, want[k*CHUNK:(k+1)*CHUNK]) for k in (page, page + 1))
            print(f'page {BASE + page*CHUNK:#x} attempt {attempt}: {"ok" if good else "FAILED"}')
            if good:
                break
    left = [k for k in APP if not matches(disk, k, want[k*CHUNK:(k+1)*CHUNK])]
    if left:
        sys.exit(f'RESULT: chunks {left} are WRONG. Do not reboot; run restore.')
    print(f'RESULT: {argv[0]} VERIFIED')


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except OSError as e:
        sys.exit(str(e))
