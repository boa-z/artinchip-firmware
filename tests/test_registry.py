# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from artinchip_firmware.profiles import profile
from artinchip_firmware.registry import D133, D213, D213_RT, ROOT, TARGETS, load_registry


class RegistryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'boards'
        shutil.copytree(ROOT / 'boards', self.root)
        self.board = self.root / 'd13x' / D133

    def test_orphan(self):
        (self.board / 'board.json').unlink()
        with self.assertRaisesRegex(ValueError, 'Missing hardware'):
            load_registry(self.root)

    def test_duplicate_partition_key(self):
        path = self.board / 'rtthread.json'
        path.write_text(path.read_text().replace('"os": 4096', '"os": 128, "os": 4096'))
        with self.assertRaisesRegex(ValueError, 'duplicate key os'):
            load_registry(self.root)

    def test_ambiguous_names(self):
        path = self.board / 'rtthread.json'
        config = json.loads(path.read_text())
        for target, error in [(D213, 'Duplicate'), ('release', 'Reserved'), ('checks', 'Reserved'),
                              ('all', 'Ambiguous'), ('d21x', 'Ambiguous'), ('../bad', 'Invalid')]:
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, error):
                path.write_text(json.dumps(dict(config, target=target)))
                load_registry(self.root)
        path.write_text(json.dumps(dict(config, fit_asset=TARGETS[D213_RT]['fit_asset'])))
        with self.assertRaisesRegex(ValueError, 'duplicate FIT'):
            load_registry(self.root)

    def test_boot_limits(self):
        path = self.board / 'rtthread.json'
        config = json.loads(path.read_text())
        for key, values, error in [('boot', dict(app_mib=32), 'BSP'),
                                   ('qemu', dict(min_heap_mib=16), 'QEMU'),
                                   ('qemu', dict(devices=[]), 'QEMU')]:
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, error):
                path.write_text(json.dumps({**config, key: {**config[key], **values}}))
                load_registry(self.root)

    def test_component_mapping(self):
        config = TARGETS[D213]
        with self.assertRaisesRegex(ValueError, 'Duplicate image component'):
            profile(dict(config, targets=['env', 'env']))
        with self.assertRaisesRegex(ValueError, 'Unknown partition'):
            profile(dict(config, targets=['typo']))
        with self.assertRaisesRegex(ValueError, 'Unknown stock component'):
            profile(dict(config, stock='d133'))
