# SPDX-License-Identifier: MIT
from pathlib import Path
import tempfile
import unittest

from artinchip_firmware import catalog, nand_boot
from artinchip_firmware.profiles import D133, D213, D213_RT, D33X, PROFILES
from artinchip_firmware.release import matrix, stage


class ReleaseTests(unittest.TestCase):
    def test_boot_contract(self):
        d133, = matrix(D133)
        d213, = matrix(D213_RT)
        self.assertEqual((d133['arch'], d213['arch']), ('riscv32', 'riscv64'))
        self.assertFalse(any(job['qemu'] for job in matrix('linux')))
        result = dict(machine=d133['machine'], run_pbp=True, devices=['uart0'],
                      available_bytes=15 << 20)
        nand_boot.verify_boot(D133, result)
        with self.assertRaisesRegex(ValueError, 'machine'):
            nand_boot.verify_boot(D213_RT, result)
        with self.assertRaisesRegex(ValueError, 'Missing devices'):
            nand_boot.verify_boot(D213_RT, dict(result, machine=d213['machine'], run_pbp=False))
        for mib in (8, 16):
            with self.assertRaisesRegex(ValueError, 'heap'):
                nand_boot.verify_boot(D133, dict(result, available_bytes=mib << 20))

    def test_download_table(self):
        self.assertEqual(catalog.readme(), Path('README.rst').read_text(),
                         'Refresh the table with python3 -m artinchip_firmware.release readme')

    def test_target_scope_and_board_identity(self):
        for target in PROFILES:
            job, = matrix(target)
            self.assertEqual(job['target'], target)
        linux, = matrix(D213)
        self.assertEqual(linux['board'], D213_RT)
        self.assertEqual(linux['soc'], 'd21x')
        self.assertEqual(PROFILES[D213].platform, 'd211')

    def test_build_scopes(self):
        for scope, targets in {
            'all': list(PROFILES),
            'rtthread': [D133, D213_RT],
            'linux': [D213, D33X],
            'd13x': [D133],
            'd21x': [D213_RT, D213],
            'd33x': [D33X],
        }.items():
            with self.subTest(scope=scope):
                jobs = matrix(scope)
                self.assertCountEqual([job['target'] for job in jobs], targets)
                for job in jobs:
                    self.assertRegex(job['revision'], r'^[0-9a-f]{40}$')
        with self.assertRaisesRegex(ValueError, 'Unknown build scope'):
            matrix('typo')

    def test_partial_matrix_cannot_be_released(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for job in matrix('rtthread'):
                (root / job['target']).mkdir()
            with self.assertRaisesRegex(ValueError, 'one artifact directory'):
                stage(root, root / 'release', 'test', 'local')
            self.assertFalse((root / 'release').exists())
