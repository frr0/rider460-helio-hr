"""Firmware-free checks: python3 -m unittest discover tests"""
import json, os, subprocess, sys, unittest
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
        a, b = image(), r.patched(image(), r.peer_bytes('AA:BB:CC:DD:EE:FF'))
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
            with self.assertRaises(AssertionError):
                r.write('/dev/null', k, bytes(r.CHUNK))


if __name__ == '__main__':
    unittest.main()
