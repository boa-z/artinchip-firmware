# SPDX-License-Identifier: MIT
"""Exercise the release boundary offline with small, real AiBurn containers."""
from dataclasses import replace
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from artinchip_firmware import catalog, release
from artinchip_firmware.bundle import artifacts, validate
from artinchip_firmware.formats import sha256
from artinchip_firmware.profiles import PROFILES
from artinchip_firmware.registry import D133, D213, D213_RT, D33X, LOCKS, ACTIVE_SYSTEMS, TARGETS, read_json


class StageTests:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'bundles'
        self.out = Path(tmp.name) / 'release'
        self.enterContext(patch.dict(PROFILES, {t: replace(p, stock={}) for t, p in PROFILES.items()}))
        if self.system == 'linux':
            self.enterContext(patch.dict(LOCKS['linux']['linux_release']['images']))
        for job in release.matrix(self.system):
            self.bundle(job)

    def bundle(self, job):
        target = job['target']
        folder = self.root / target
        folder.mkdir(parents=True)
        profile = PROFILES[target]
        files = {name: name.encode() for name, *_ in profile.entries if name != 'image.info'}
        if job['os'] == 'rtthread':
            from artinchip_firmware import rtthread

            files['image.target.os'] = rtthread.fit(target.encode(), 42, target)
        image = profile.encode(files)
        digest = hashlib.sha256(image).hexdigest()
        checks = dict(target=target, revision=job['revision'], sha256=digest,
                      format='passed', flash_plan='passed',
                      selected=[e[0] for e in profile.entries if 'required' in e[3]])
        if job['os'] == 'linux':
            path = folder / (target + '.upstream.json')
            release.write_json(path, dict(target=target, sha256=digest, project=job['revision']))
            LOCKS['linux']['linux_release']['images'][target] = dict(sha256=digest, manifest_sha256=sha256(path))
            checks.update(upstream='passed')
        else:
            checks.update(reference='passed', bin_sha256=hashlib.sha256(target.encode()).hexdigest())
            if job['qemu']:
                test = TARGETS[target]['qemu']
                checks.update(qemu_boot='passed', emulator=dict(
                    machine=test['machine'], run_pbp=test['run_pbp'], devices=test['devices'],
                    available_bytes=(test['min_heap_mib'] << 20) + 1))
        report, parts = validate(target, image)
        for name, data in artifacts(target, image, report, parts).items():
            (folder / name).write_bytes(data)
        release.write_json(folder / 'checks.json', checks)

    def stage(self):
        with patch.dict(LOCKS, {self.system: LOCKS[self.system]}, clear=True):
            release.stage(self.root, self.out, 'test-1', 'local', self.system)

    def test_complete_release(self):
        self.stage()
        index = read_json(self.out / 'release.json')
        expected_targets = {t for t, c in TARGETS.items() if c['os'] == self.system}
        self.assertEqual({j['target'] for j in index['builds']}, expected_targets)
        self.assertEqual(index['os'], self.system)
        self.assertEqual('linux_release' in index, self.system == 'linux')
        self.assertEqual((self.out / 'SDK-NOTICE.txt').exists(), self.system == 'rtthread')
        self.assertEqual({p.stem for p in self.out.glob('*.img')}, expected_targets)
        self.assertEqual({p['target'] for p in read_json(self.out / 'boards.json')['targets']}, expected_targets)
        self.assertEqual({p['target'] for p in read_json(self.out / 'firmware.json')['firmware']}, expected_targets)
        self.assertEqual(read_json(self.out / 'boards.json'), catalog.hardware(self.system))
        self.assertEqual(read_json(self.out / 'firmware.json'), catalog.catalog(index))
        sums = (self.out / 'SHA256SUMS').read_text().splitlines()
        expected = [f'{sha256(p)}  {p.name}' for p in sorted(self.out.iterdir()) if p.name != 'SHA256SUMS']
        self.assertEqual(sums, expected)
        notes = catalog.notes(index, 'run')
        for other in set(PROFILES) - expected_targets:
            self.assertNotIn(other + '.img', notes)
        for job in index['builds']:
            self.assertIn('/test-1/' + job['image'], notes)
            if job['os'] == 'linux':
                name = job['upstream_manifest']
                self.assertEqual((self.out / name).read_bytes(), (self.root / job['target'] / name).read_bytes())
        with self.assertRaises(FileExistsError):
            self.stage()

    def test_mixed_directory_rejected(self):
        (self.root / (D213 if self.system == 'rtthread' else D133)).mkdir()
        with self.assertRaisesRegex(ValueError, 'one artifact directory'):
            self.stage()


@unittest.skipUnless('rtthread' in ACTIVE_SYSTEMS, 'RT-Thread only')
class RTThreadTests(StageTests, unittest.TestCase):
    system = 'rtthread'

    def test_inconsistent_checks(self):
        path = self.root / D133 / 'checks.json'
        checks = read_json(path)
        for change, error in [({'target': D213_RT}, 'another build'), ({'sha256': '0' * 64}, 'another build'),
                              ({'revision': '0' * 40}, 'another build'), ({'selected': []}, 'selection'),
                              ({'bin_sha256': '0' * 64}, 'BSP digest'), ({'qemu_boot': None}, 'Incomplete'),
                              ({'emulator': {}}, 'machine')]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, error):
                release.write_json(path, dict(checks, **change))
                self.stage()
            self.assertFalse(self.out.exists())


@unittest.skipUnless('linux' in ACTIVE_SYSTEMS, 'Linux only')
class LinuxTests(StageTests, unittest.TestCase):
    system = 'linux'

    def test_late_failure_then_retry(self):
        path = self.root / D33X / (D33X + '.upstream.json')
        original = path.read_bytes()
        path.write_bytes(original + b' ')
        with self.assertRaisesRegex(ValueError, 'manifest digest'):
            self.stage()
        self.assertFalse(self.out.exists())
        path.write_bytes(original)
        self.stage()

    def test_recheck_clears_old_pass(self):
        folder = self.root / D213
        with patch.object(release, 'check_plan', side_effect=ValueError('plan failed')):
            with self.assertRaisesRegex(ValueError, 'plan failed'):
                release.check_build(D213, folder)
        self.assertFalse((folder / 'checks.json').exists())


@unittest.skipUnless('rtthread' in ACTIVE_SYSTEMS, 'RT-Thread evidence')
class CatalogTests(unittest.TestCase):
    def test_evidence_follows_target_and_bytes(self):
        record = dict(target=D133, tag='tested', hardware_boot='passed', sha256='f' * 64,
                      stable=True, evidence='https://example.org/log')
        builds = [dict(job, sha256=record['sha256'], image=job['target'] + '.img', manifest='test.json',
                       size=42, checks={}) for job in release.matrix('rtthread')]
        with patch.object(catalog, 'read_json', return_value=[record]):
            def entries():
                return {item['target']: item for item in catalog.catalog(dict(os='rtthread', tag='new', builds=builds))['firmware']}
            self.assertEqual(entries()[D133]['latest']['hardware_boot'], 'passed')
            self.assertEqual(entries()[D213_RT]['latest']['hardware_boot'], 'not_verified')
            for build in builds:
                build['sha256'] = '0' * 64
            self.assertEqual(entries()[D133]['latest']['hardware_boot'], 'not_verified')
            self.assertEqual(entries()[D133]['stable']['tag'], 'tested')
            self.assertIsNone(entries()[D213_RT]['stable'])
        for change in [dict(hardware_boot='operator_reported'), dict(hardware_boot='failed'),
                       dict(stable='false'), dict(tag='../wrong'), dict(sha256='short')]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                list(catalog.history([dict(record, **change)]))
        with self.assertRaisesRegex(ValueError, 'one board-tested'):
            list(catalog.history([record, dict(record, tag='duplicate')]))
