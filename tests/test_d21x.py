# SPDX-License-Identifier: MIT
import contextlib
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from artinchip_firmware import check_aic, rtthread
from artinchip_firmware.bundle import publish, validate
from artinchip_firmware.rtthread import LOCK
from artinchip_firmware.profiles import D133, D213_RT, PROFILES


class TestD213RT(unittest.TestCase):
    def test_boot_geometry(self):
        self.assertEqual(rtthread.spl_pages(410640), 202)
        self.assertEqual(rtthread.spl_pages(201 * 2048), 202)
        for size in (0, 201 * 2048 + 1, 412688):
            with self.assertRaisesRegex(ValueError, 'page table'):
                rtthread.spl_pages(size)
        private = bytes(552)
        pbp = rtthread.boot_block(private, pbp=bytes(30000), extension=True)
        self.assertEqual(check_aic(pbp), 30992)
        self.assertEqual(struct.unpack_from('<5I', pbp, 64), (30272, 552, 256, 30000, 31232))
        loader = rtthread.boot_block(private, loader=bytes(378184), load=rtthread.D213_SPL_BASE)
        self.assertEqual(struct.unpack_from('<3I', loader, 20), (378184, 0x47b80000, 0x47b80100))
        self.assertEqual(len(pbp + loader), 410640)
        self.assertIn('12m(rodata),12m(rodata_r)', rtthread.mtd(D213_RT))

    def test_image(self):
        board = PROFILES[D213_RT]
        self.assertEqual(board.layout['os']['offset'], 0x180000)
        self.assertEqual(board.layout['os']['size'], 4 << 20)
        files = {name: name.encode() for name, *_ in board.entries if name != 'image.info'}
        raw = D213_RT.upper().encode()
        files['image.target.os'] = rtthread.fit(raw, 42)
        data = board.encode(files)
        for wrong in PROFILES:
            with self.assertRaises(ValueError):
                PROFILES[wrong].verify(data)
        with patch.dict(PROFILES, {D213_RT: replace(board, stock={})}):
            report, parts = validate(D213_RT, data, raw)
            self.assertEqual(report['ddr3_mib'], 128)
            self.assertEqual([p.ram for p in parts[:2]], [0x103000, 0x41000000])
            self.assertEqual([p.partition for p in parts[3:]], ['spl', 'env', 'env_r', 'os'])
            self.assertEqual(parts[4].attributes, b'mtd;optional')
            self.assertEqual(parts[-1].attributes, b'mtd;required')
            with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
                out = Path(tmp)
                publish(D213_RT, files, out, raw)
                self.assertEqual((out / 'd21x_os.itb').read_bytes(), files['image.target.os'])
                self.assertEqual(json.loads((out / (D213_RT + '.json')).read_text()), report)
                self.assertIn(hashlib.sha256(data).hexdigest(), (out / 'SHA256SUMS').read_text())

    def test_boot_pin(self):
        data = rtthread.vendor_file('pbp', 'd21x.pbp')
        self.assertEqual(len(data), 30000)
        with patch.object(Path, 'read_bytes', return_value=b'unknown PBP'):
            with self.assertRaisesRegex(ValueError, 'Vendor input mismatch'):
                rtthread.vendor_file('pbp', 'd21x.pbp')
        with patch.object(rtthread, 'pinned_files', return_value={}) as sdk:
            self.assertEqual(rtthread.resources(target=D213_RT), {'d21x.pbp': data})
            sdk.assert_called_once_with('luban-lite', LOCK['luban_lite_commit'], LOCK['d21x_sdk'], None)

    @patch('subprocess.check_output')
    def test_elf64(self, nm):
        # GCC 10 can emit one RWE segment. Newer linkers split out the RW data.
        nm.return_value = '40001000 B __heap_start\n47800000 B __heap_end\n'
        address = 0x40000000
        code = D213_RT.upper().encode()
        binary = code.ljust(64, b'\0') + b'data'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            elf = root / 'rtthread.elf'
            binfile = root / 'rtthread.bin'
            binfile.write_bytes(binary)
            raw = bytearray(176)
            raw[:6] = b'\x7fELF\x02\x01'
            struct.pack_into('<HHIQQQIHHH', raw, 16, 2, 243, 1, address, 64, 0, 5, 64, 56, 1)
            struct.pack_into('<II6Q', raw, 64, 1, 7, 176, address, address, len(binary), 4096, 4)
            elf.write_bytes(raw + binary)
            self.assertEqual(rtthread.read_bsp(root, D213_RT), binary)
            struct.pack_into('<H', raw, 56, 2)
            struct.pack_into('<II6Q', raw, 64, 1, 5, 176, address, address, len(code), 32, 4)
            struct.pack_into('<II6Q', raw, 120, 1, 6, 208, address + 64, address + 64, 4, 4032, 4)
            raw.extend(code.ljust(32, b'\0') + b'data')
            elf.write_bytes(raw)
            self.assertEqual(rtthread.read_bsp(root, D213_RT), binary)
            with self.assertRaisesRegex(ValueError, 'ELF32'):
                rtthread.read_bsp(root, D133)
            binfile.write_bytes(code.ljust(64, b'x') + b'data')
            with self.assertRaisesRegex(ValueError, 'ELF/BIN'):
                rtthread.read_bsp(root, D213_RT)
            binfile.write_bytes(binary)
            for offset in (4, 18, 24, 48, 68, 88, 136, 144, 208):
                bad = raw.copy()
                bad[offset] ^= 1
                elf.write_bytes(bad)
                with self.subTest(offset=offset), self.assertRaises(ValueError):
                    rtthread.read_bsp(root, D213_RT)
            elf.write_bytes(raw)
            nm.return_value = nm.return_value.replace('47800000', '48000000')
            with self.assertRaisesRegex(ValueError, '120 MiB'):
                rtthread.read_bsp(root, D213_RT)
