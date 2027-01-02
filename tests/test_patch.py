"""Firmware-free checks: python3 -m unittest discover tests"""
import contextlib, io, json, os, struct, subprocess, sys, unittest
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import rider460 as r, trainer_probe

TRAINER = '11:22:33:44:55:66,random,0x21,0x22,0x31,0x32,100'


def image():
    img = bytearray(0xd0000)
    for a, h in r.STOCK_BYTES.items():
        img[a-r.BASE:a-r.BASE+4] = bytes.fromhex(h)
    return bytes(img)


class Patch(unittest.TestCase):
    def test_source_matches_json(self):
        for name, args in (('helio', []), ('helio-diag', ['--defsym', 'DIAG=1'])):
            out = subprocess.run([ROOT + '/src/build.sh'] + args, capture_output=True, text=True, check=True).stdout
            with open(f'{ROOT}/src/{name}.json') as f:
                self.assertEqual(json.loads(out), json.load(f))

    def test_only_writable_chunks_change(self):
        for variant in ('helio', 'helio-diag'):
            a, b = image(), r.patched(image(), r.peer_bytes('AA:BB:CC:DD:EE:FF'), variant)
            changed = {i // r.CHUNK for i in range(len(a)) if a[i] != b[i]}
            self.assertTrue(changed and changed <= set(r.WRITABLE))

    def test_identify(self):
        img = image()
        self.assertEqual(r.identify(img, img), 'stock')
        for kind in ('public', 'random'):
            new = r.patched(img, r.peer_bytes('AA:BB:CC:DD:EE:FF', kind))
            self.assertEqual(r.identify(new, img), f'patched (strap AA:BB:CC:DD:EE:FF, {kind})')
            diag = r.patched(img, r.peer_bytes('AA:BB:CC:DD:EE:FF', kind), 'helio-diag')
            self.assertEqual(r.identify(diag, img), f'diagnostic patch (strap AA:BB:CC:DD:EE:FF, {kind})')
            self.assertIsNone(r.identify(new[:0x2000] + b'\1' + new[0x2001:], img))

    def test_options(self):
        img, peer = image(), r.peer_bytes('AA:BB:CC:DD:EE:FF')
        trainer = r.trainer_bytes(TRAINER)
        self.assertEqual(trainer.hex(), '02665544332211' + '00' + '2100' + '2200' + '3100' + '3200' + '6400')
        self.assertEqual(r.patched(img, peer)[r.PEER-r.BASE+7:][:r.SETTINGS-7], b'\0' + r.NO_TRAINER)
        both = r.identify(r.patched(img, peer, 'helio', True, trainer), img)
        self.assertEqual(both, 'patched (strap AA:BB:CC:DD:EE:FF, public, trainer 11:22:33:44:55:66, rides as Garmin Edge 1050)')
        for bad in ('', TRAINER + ',1', TRAINER.replace('0x21', '0'), TRAINER.replace('0x21', 'x'), TRAINER.replace('100', '70000')):
            with self.assertRaises(SystemExit):
                r.trainer_bytes(bad)

    def test_trainer_probe(self):
        trainer = [(0x10, 0x2800, b'\x26\x18'), (0x11, 0x2803, b'\x10\x12\0\xd2\x2a'), (0x12, 0x2ad2, b''), (0x13, 0x2902, b''),
                   (0x14, 0x2803, b'\x02\x15\0\xd6\x2a'), (0x15, 0x2ad6, b''),
                   (0x16, 0x2803, b'\x20\x17\0\xd9\x2a'), (0x17, 0x2ad9, b''), (0x18, 0x2901, b''), (0x19, 0x2902, b'')]

        def ask(pdu):    # one attribute per answer, the slowest a real server can be
            op, lo, hi = struct.unpack_from('<BHH', pdu)
            if op == 0x06:
                return struct.pack('<BHH', 7, 0x10, 0x19)
            for h, kind, value in trainer:
                if lo <= h <= hi and op == 0x08 and kind == 0x2803:
                    return struct.pack('<BBH', 9, 2 + len(value), h) + value
                if lo <= h <= hi and op == 0x04:
                    return struct.pack('<BBHH', 5, 1, h, kind)
            return b'\x01' + pdu[:3] + b'\x0a'
        self.assertEqual(trainer_probe.discover(ask), {0x2ad2: (0x12, 0x13), 0x2ad6: (0x15, 0), 0x2ad9: (0x17, 0x19)})

    def test_refuses_other_firmware_and_bad_address(self):
        with self.assertRaises(SystemExit):
            r.patched(bytes(len(image())), bytes(7))
        with self.assertRaises(SystemExit):
            r.peer_bytes('AA:BB:CC')

    def test_write_whitelist(self):
        for k in (0, 1, 386, 387, 388):
            with self.assertRaises(ValueError):
                r.write('/dev/null', k, bytes(r.CHUNK))


class Device(unittest.TestCase):
    """main() against a simulated device."""
    def run_main(self, *argv, flash=None, bad_reads=(), dead=()):
        img, flash, bad_reads = image(), bytearray(flash or image()), list(bad_reads)
        written = []

        def read(disk, sub, k):
            if sub == 0x04:
                return bytes(r.CHUNK)
            if written and (k in dead or k in bad_reads):
                if k in bad_reads:
                    bad_reads.remove(k)
                raise OSError('simulated read error')
            return bytes(flash[k*r.CHUNK:(k+1)*r.CHUNK])

        def write(disk, k, data):
            self.assertIn(k, r.WRITABLE)
            written.append(k)
            flash[k*r.CHUNK:(k+1)*r.CHUNK] = data
            return True

        out = io.StringIO()
        with mock.patch.multiple(r, read=read, write=write, find_disk=lambda: 'fake',
                                 load=lambda n: img if n == 'img.bin' else b''), contextlib.redirect_stdout(out):
            try:
                r.main(list(argv))
                error = None
            except SystemExit as e:
                error = str(e)
        return bytes(flash), error, out.getvalue(), written

    def test_apply_switch_variant_and_restore(self):
        mac = 'AA:BB:CC:DD:EE:FF'
        diag, error, out, _ = self.run_main('diag', mac)
        self.assertIsNone(error)
        self.assertIn('diag VERIFIED', out)
        new, error, out, _ = self.run_main('apply', mac, flash=diag)
        self.assertEqual((error, new), (None, r.patched(image(), r.peer_bytes(mac))))
        new, error, out, _ = self.run_main('apply', mac, 'public', '--trainer', TRAINER, '--garmin-fit', flash=new)
        self.assertEqual((error, new), (None, r.patched(image(), r.peer_bytes(mac), 'helio', True, r.trainer_bytes(TRAINER))))
        back, error, out, _ = self.run_main('restore', flash=new)
        self.assertEqual((error, back), (None, image()))

    def test_read_errors(self):
        k = r.WRITABLE[0]
        new, error, out, _ = self.run_main('apply', 'AA:BB:CC:DD:EE:FF', bad_reads=[k])
        self.assertIsNone(error)                       # one failed readback: the page is written again
        self.assertIn('attempt 2: ok', out)
        new, error, out, _ = self.run_main('apply', 'AA:BB:CC:DD:EE:FF', dead=[k])
        self.assertIn('Do not reboot', error)

    def test_other_changes_are_refused(self):
        other = bytearray(image())
        other[0x5000] = 1
        flash, error, out, written = self.run_main('apply', 'AA:BB:CC:DD:EE:FF', flash=other)
        self.assertEqual(written, [])
        self.assertIn('nothing written', error)


if __name__ == '__main__':
    unittest.main()
