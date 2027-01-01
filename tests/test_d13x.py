# SPDX-License-Identifier: MIT
import hashlib
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from artinchip_firmware import check_aic, d13x
from artinchip_firmware.rtthread import LOCK
from artinchip_firmware.profiles import D133


class TestD133(unittest.TestCase):
    def test_fit(self):
        raw = b'firmware' * 512
        fit = d13x.fit(raw, 42)
        self.assertEqual(fit, d13x.fit(raw, 42))
        self.assertEqual(len(fit), 6144)
        report = d13x.verify_fit(fit, raw)
        self.assertEqual(report['timestamp'], 42)
        self.assertEqual(report['images'][0]['hashes'], 2)
        with self.assertRaisesRegex(ValueError, 'payload'):
            d13x.verify_fit(fit, b'other')
        with self.assertRaisesRegex(ValueError, 'FIT'):
            d13x.verify_fit(fit[:-1] + b'x')
        with self.assertRaisesRegex(ValueError, 'exceeds'):
            d13x.fit(bytes((4 << 20) - 2047), 0)

    def test_sdk_fit_bytes(self):
        # SDK elf_parse.py and mk_image.py with the demo88-nand single-segment ITS.
        fit = d13x.fit(b'firmware' * 512, 1798736113)
        self.assertEqual(hashlib.sha256(fit).hexdigest(),
                         '5a86437f69f109c1daf0460bf34a29199ddd08661067fa67ace57a9323540224')

    def test_boot_headers(self):
        private = bytes(2048)
        init = d13x.boot_block(private, pbp=bytes(22240), extension=True)
        self.assertEqual(struct.unpack_from('<I', init, 80)[0], len(init))
        self.assertEqual(len(init) % 512, 0)
        loader = d13x.boot_block(private, loader=b'hello')
        self.assertEqual(check_aic(loader), len(loader))
        self.assertEqual(struct.unpack_from('<III', loader, 20), (5, 0x40400000, 0x40400100))
        self.assertEqual(loader[256:261], b'hello')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            check_aic(loader[:-1] + bytes([loader[-1] ^ 1]))

    def test_sdk_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / next(iter(LOCK['sdk']))
            path.parent.mkdir(parents=True)
            path.write_bytes(b'wrong board')
            with self.assertRaisesRegex(ValueError, 'SDK input mismatch'):
                d13x.resources(root)

    def test_bsp(self):
        raw = D133.upper().encode()
        elf = bytearray(84)
        elf[:6] = b'\x7fELF\x01\x01'
        struct.pack_into('<HHIIIIIHHH', elf, 16, 2, 243, 1, 0x40000000, 52, 0, 5, 52, 32, 1)
        struct.pack_into('<8I', elf, 52, 1, len(elf), 0x40000000, 0x40000000, len(raw), 4096, 7, 4)
        symbols = '40001000 B __heap_start\n41000000 B __heap_end\n'
        with tempfile.TemporaryDirectory() as tmp, patch('subprocess.check_output', return_value=symbols) as nm:
            root = Path(tmp)
            (root / 'rtthread.elf').write_bytes(elf + raw)
            (root / 'rtthread.bin').write_bytes(raw)
            self.assertEqual(d13x.read_bsp(root), raw)
            nm.return_value = symbols.replace('41000000', '40800000')
            with self.assertRaisesRegex(ValueError, '16 MiB'):
                d13x.read_bsp(root)
            (root / 'rtthread.bin').write_bytes(b'wrong')
            with self.assertRaisesRegex(ValueError, 'ELF/BIN'):
                d13x.read_bsp(root)
            for offset in (4, 18, 24, 36, 60, 64):
                bad = elf.copy()
                bad[offset] ^= 1
                (root / 'rtthread.elf').write_bytes(bad + raw)
                (root / 'rtthread.bin').write_bytes(raw)
                with self.assertRaises(ValueError):
                    d13x.read_bsp(root)
