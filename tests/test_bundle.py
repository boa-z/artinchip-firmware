# SPDX-License-Identifier: MIT
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from argparse import Namespace
from dataclasses import replace
from unittest.mock import patch

from artinchip_firmware.__main__ import run
from artinchip_firmware.bundle import publish
from artinchip_firmware.profiles import D213, D33X, PROFILES


class BundleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / 'out'
        profile = replace(PROFILES[D213], stock={})
        patcher = patch.dict(PROFILES, {D213: profile})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.files = {name: name.encode() for name, *_ in profile.entries if name != 'image.info'}
        with contextlib.redirect_stdout(io.StringIO()):
            publish(D213, self.files, self.out)
        self.image = self.out / (D213 + '.img')

    def test_extract_assemble(self):
        components = self.root / 'components'
        run(Namespace(command='extract', target=D213, image=self.image, out=components))
        self.assertEqual({p.name: p.read_bytes() for p in components.iterdir()}, self.files)
        rebuilt = self.root / 'rebuilt'
        args = Namespace(command='assemble', target=D213, components=components, out=rebuilt)
        with contextlib.redirect_stdout(io.StringIO()):
            run(args)
        for path in self.out.iterdir():
            self.assertEqual(path.read_bytes(), (rebuilt / path.name).read_bytes())
        (components / 'image.target.recovery').touch()
        with self.assertRaisesRegex(ValueError, 'component set'):
            run(args)

    def test_manifest_and_checksums(self):
        args = Namespace(command='verify', target=D213, image=self.out, bsp=None, plan=False)
        with contextlib.redirect_stdout(io.StringIO()):
            run(args)
        for name in [D213 + '.json', 'SHA256SUMS']:
            path = self.out / name
            original = path.read_bytes()
            path.write_bytes(original + b'garbage')
            with self.assertRaisesRegex(ValueError, 'Artifact mismatch'):
                run(args)
            path.write_bytes(original)

    def test_wrong_board(self):
        with self.assertRaises(ValueError):
            PROFILES[D33X].verify(self.image.read_bytes())
