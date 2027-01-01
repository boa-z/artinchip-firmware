# SPDX-License-Identifier: MIT
"""Prove each OS can build and release with the other OS's files missing."""
from contextlib import chdir
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

from artinchip_firmware.registry import ROOT, SYSTEMS, TARGETS

router = runpy.run_path(str(ROOT.parent / '.github' / 'systems.py'))


class IsolationTests(unittest.TestCase):
    def test_missing_other_os(self):
        for system, other in [('linux', 'rtthread'), ('rtthread', 'linux')]:
            with self.subTest(system=system), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / ROOT.name
                ignore = [f'{other}*.json', '__pycache__']
                if other == 'rtthread':
                    ignore.extend(['vendor', 'rtthread.py', 'nand_boot.py', 'd13x.py'])
                shutil.copytree(ROOT, path, ignore=shutil.ignore_patterns(*ignore))
                env = dict(os.environ, AICFW_OS=system, PYTHONPATH=tmp)

                def run(module, *args):
                    return subprocess.check_output([sys.executable, '-S', '-m', module, *args],
                                                   cwd=tmp, env=env, text=True)

                expected = {t for t, c in TARGETS.items() if c['os'] == system}
                self.assertEqual(set(run('artinchip_firmware', 'targets').split()), expected)
                result = run('artinchip_firmware.release', 'matrix', 'all')
                jobs = json.loads(result.removeprefix('matrix='))['include']
                self.assertEqual({job['target'] for job in jobs}, expected)
                self.assertTrue(all(job['os'] == system for job in jobs))

    def test_dispatch(self):
        select = router['select']
        for system in SYSTEMS:
            self.assertEqual(select(system, ''), [system])
        for target, config in TARGETS.items():
            self.assertEqual(select(target, ''), [config['os']])
        self.assertCountEqual(select('d21x', ''), SYSTEMS)
        self.assertEqual(select('d13x', ''), ['rtthread'])
        self.assertEqual(select('d33x', ''), ['linux'])
        with self.assertRaisesRegex(SystemExit, 'Unknown build scope'):
            select('typo', '')

    def test_newer_commits_only_supersede_affected_releases(self):
        current = router['current']
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            def git(*args):
                return subprocess.check_output(['git', '-c', 'user.name=Test', '-c',
                                                'user.email=test@example.org', '-c', 'commit.gpgsign=false',
                                                *args], text=True).strip()

            git('init', '-q')
            git('commit', '--allow-empty', '-qm', 'base')
            base = git('rev-parse', 'HEAD')
            self.assertTrue(current('linux', base, 'HEAD'))
            Path('linux.lock.json').touch()
            git('add', 'linux.lock.json')
            git('commit', '-qm', 'Linux only')
            self.assertFalse(current('linux', base, 'HEAD'))
            self.assertTrue(current('rtthread', base, 'HEAD'))
            self.assertFalse(current('rtthread', 'HEAD', base))
            Path('formats.py').touch()
            git('add', 'formats.py')
            git('commit', '-qm', 'shared change')
            self.assertFalse(current('rtthread', base, 'HEAD'))

    def test_changes(self):
        changed = router['changed_systems']
        for system in SYSTEMS:
            for name in [f'{system}.lock.json', f'{system}.verification.json',
                         f'boards/d21x/demo/{system}.json']:
                self.assertEqual(changed(['README.rst', 'artinchip_firmware/' + name]), [system])
        self.assertEqual(changed(['artinchip_firmware/vendor/d21x.pbp']), ['rtthread'])
        self.assertEqual(changed(['README.rst', 'artinchip_firmware/downloads.json']), [])
        for shared in ['formats.py', 'boards/d21x/demo/board.json', 'release.py']:
            self.assertCountEqual(changed(['artinchip_firmware/' + shared]), SYSTEMS)
