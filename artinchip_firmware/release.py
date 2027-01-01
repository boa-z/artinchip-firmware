# SPDX-License-Identifier: MIT
"""Select locked builds, record tests and stage an offline release."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from . import catalog
from .bundle import artifacts, check_plan, validate
from .formats import require, sha256
from .profiles import PROFILES
from .registry import ACTIVE_SYSTEMS, LINUX, LOCKS, RTTHREAD, TARGETS, read_json


def matrix(scope):
    jobs = []
    for target, config in TARGETS.items():
        system, family = config['os'], config['family']
        if scope not in ('all', system, family, target):
            continue
        lock = LOCKS[system]
        if system == 'rtthread':
            require(set(lock['rtthread_commits']) == set(RTTHREAD), 'Incomplete RT-Thread revision lock')
            revision = lock['rtthread_commits'][target]
        else:
            require(set(lock['linux_release']['images']) == set(LINUX), 'Incomplete Linux image lock')
            revision = lock['linux_commit']
        job = dict(target=target, os=system, board=config['board'], soc=family,
                   qemu='qemu' in config, revision=revision)
        if job['qemu']:
            job.update(arch=f"riscv{config['boot']['elf_bits']}", machine=config['qemu']['machine'])
        jobs.append(job)
    require(jobs, f'Unknown build scope: {scope}')
    return jobs


def upstream(target, folder, digest):
    name = target + '.upstream.json'
    raw = (folder / name).read_bytes()
    lock = LOCKS['linux']
    pin = lock['linux_release']['images'][target]
    require(hashlib.sha256(raw).hexdigest() == pin['manifest_sha256'], 'Linux manifest digest mismatch')
    source = json.loads(raw)
    require(source['target'] == target and source['sha256'] == digest == pin['sha256']
            and source.get('project', lock['linux_commit']) == lock['linux_commit'],
            'Linux provenance mismatch')
    return name, raw


def reference(target, sdk=None):
    from . import rtthread

    ref = TARGETS[target]['reference']
    files = rtthread.boot_files(rtthread.resources(sdk, target), target)
    files['image.target.os'] = rtthread.fit(b'firmware' * 512, ref['epoch'], target)
    digest = hashlib.sha256(PROFILES[target].encode(files)).hexdigest()
    require(digest == ref['sha256'], f'Luban-Lite image mismatch: {digest}')


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def check_build(target, folder, bsp=None, qemu=None, sdk=None):
    job, = matrix(target)
    # A failed recheck must not leave a previous pass in the artifact directory.
    checks_path = folder / 'checks.json'
    checks_path.unlink(missing_ok=True)
    image = folder / (target + '.img')
    binary = None
    if target in RTTHREAD:
        from . import nand_boot, rtthread

        require(bsp, 'Release check requires a compiled BSP')
        binary = rtthread.read_bsp(bsp, target)
    report, parts = validate(target, image.read_bytes(), binary)
    selected = check_plan(image, parts)
    checks = dict(target=target, sha256=report['sha256'], revision=job['revision'],
                  format='passed', flash_plan='passed', selected=selected)
    if target in RTTHREAD:
        revision = subprocess.check_output(['git', '-C', bsp, 'rev-parse', 'HEAD'], text=True).strip()
        require(revision == job['revision'], 'Unexpected BSP revision')
        reference(target, sdk)
        prefix = os.environ.get('RTT_CC_PREFIX') or 'riscv64-unknown-elf-'
        gcc = Path(os.environ.get('RTT_EXEC_PATH', '')) / (prefix + 'gcc')
        checks.update(reference='passed', bin_sha256=hashlib.sha256(binary).hexdigest(),
                      config_sha256=sha256(bsp / 'rtconfig.h'),
                      compiler=subprocess.check_output([gcc, '--version'], text=True).splitlines()[0])
        if job['qemu']:
            require(qemu, 'Missing QEMU binary')
            checks['emulator'] = nand_boot.boot(qemu, parts, target)
            checks['qemu_boot'] = 'passed'
    else:
        upstream(target, folder, report['sha256'])
        checks['upstream'] = 'passed'
    write_json(checks_path, checks)


def read_checks(job, folder, report):
    checks = read_json(folder / 'checks.json')
    require(checks.get('target') == job['target'] and checks.get('sha256') == report['sha256']
            and checks.get('revision') == job['revision'], 'Checks refer to another build')
    required = ['format', 'flash_plan', 'reference' if job['os'] == 'rtthread' else 'upstream']
    if job['qemu']:
        required.append('qemu_boot')
    require(all(checks.get(key) == 'passed' for key in required), 'Incomplete build checks')
    selected = checks.get('selected', [])
    expected = [part['name'] for part in report['components']
                if 'required' in part['attributes'].split(';') or part['name'] in selected]
    require(selected == expected, 'Inconsistent flash plan selection')
    if job['qemu']:
        from . import nand_boot

        nand_boot.verify_boot(job['target'], checks.get('emulator', {}))
    if job['os'] == 'rtthread':
        require(checks.get('bin_sha256') == report['fit']['images'][0]['sha256'], 'Wrong BSP digest')
    return checks


def stage(root, out, tag, commit, system):
    require(system in ACTIVE_SYSTEMS, 'Select one OS for a release')
    jobs = matrix(system)
    require({p.name for p in root.iterdir()} == {job['target'] for job in jobs},
            'Expected one artifact directory per release target')
    if out.exists():
        raise FileExistsError(out)
    # Keep incomplete assets private until every target and checksum passes.
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        assets = Path(tmp) / 'assets'
        _stage_assets(root, assets, tag, commit, jobs)
        assets.rename(out)


def _stage_assets(root, out, tag, commit, jobs):
    out.mkdir()
    for job in jobs:
        target = job['target']
        folder = root / target
        image = target + '.img'
        data = (folder / image).read_bytes()
        report, parts = validate(target, data)
        job['checks'] = read_checks(job, folder, report)
        files = artifacts(target, data, report, parts)
        if job['os'] == 'linux':
            name, raw = upstream(target, folder, report['sha256'])
            files[name] = raw
            job['upstream_manifest'] = name
        else:
            job['fit'] = TARGETS[target]['fit_asset']
        require({p.name for p in folder.iterdir()} == set(files) | {'checks.json'}, f'Unexpected files: {target}')
        for name, raw in files.items():
            require((folder / name).read_bytes() == raw, f'Artifact mismatch: {name}')
            if name != 'SHA256SUMS':
                with (out / name).open('xb') as stream:
                    stream.write(raw)
        job.update(image=image, sha256=report['sha256'], size=report['bytes'], manifest=target + '.json')

    system = jobs[0]['os']
    index = dict(schema_version=1, os=system, tag=tag, commit=commit, builds=jobs)
    if system == 'rtthread':
        from . import rtthread

        for name in LOCKS[system]['vendor']['notices']:
            (out / name).write_bytes(rtthread.vendor_file('notices', name))
    else:
        index['linux_release'] = LOCKS[system]['linux_release']['tag']
    write_json(out / 'boards.json', catalog.hardware(system))
    write_json(out / 'release.json', index)
    write_json(out / 'firmware.json', catalog.catalog(index))
    sums = ''.join(f'{sha256(path)}  {path.name}\n' for path in sorted(out.iterdir()))
    (out / 'SHA256SUMS').write_text(sums)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('matrix').add_argument('scope')
    commands.add_parser('readme')
    notes = commands.add_parser('notes')
    notes.add_argument('index', type=Path)
    notes.add_argument('run')
    check = commands.add_parser('check-build')
    check.add_argument('target', choices=PROFILES)
    check.add_argument('folder', type=Path)
    check.add_argument('--bsp', type=Path)
    check.add_argument('--qemu', type=Path)
    check.add_argument('--sdk', type=Path)
    prepare = commands.add_parser('stage')
    prepare.add_argument('--os', choices=ACTIVE_SYSTEMS, required=True)
    prepare.add_argument('out', type=Path)
    prepare.add_argument('tag')
    prepare.add_argument('commit')
    prepare.add_argument('--root', type=Path, default=Path('artifacts'))
    args = parser.parse_args()
    if args.command == 'matrix':
        print('matrix=' + json.dumps(dict(include=matrix(args.scope))))
    elif args.command == 'check-build':
        check_build(args.target, args.folder, args.bsp, args.qemu, args.sdk)
    elif args.command == 'notes':
        print(catalog.notes(read_json(args.index), args.run))
    elif args.command == 'readme':
        Path('README.rst').write_text(catalog.readme())
    else:
        stage(args.root, args.out, args.tag, args.commit, args.os)


if __name__ == '__main__':
    main()
