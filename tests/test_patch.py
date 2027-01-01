"""Firmware-free checks: python3 -m unittest discover tests"""
import contextlib, io, json, os, subprocess, sys, unittest
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import rider460 as r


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
