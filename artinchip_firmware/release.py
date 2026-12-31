# SPDX-License-Identifier: MIT
"""Select locked builds and stage a complete, verified GitHub release."""
import argparse
import json
from pathlib import Path

from .bundle import artifacts, validate
from .formats import require, sha256
from .profiles import D213, LOCK, PROFILES, RTTHREAD
from .rtthread import pinned_files


def matrix(scope):
    revisions = LOCK['rtthread_commits']
    images = LOCK['linux_release']['images']
    require(set(revisions) == set(RTTHREAD), 'Incomplete RT-Thread revision lock')
    require(set(images) == set(PROFILES) - set(RTTHREAD), 'Incomplete Linux image lock')
    jobs = []
    for target in [*revisions, *images]:
        system = 'rtthread' if target in RTTHREAD else 'linux'
        # The D213 Linux container uses the legacy D211 platform identifier.
        soc = 'd21x' if target == D213 else PROFILES[target].platform
        if scope in ('all', system, soc):
            jobs.append(dict(target=target, os=system, soc=soc,
                             revision=revisions.get(target, LOCK['linux_commit'])))
    require(jobs, f'Unknown build scope: {scope}')
    return jobs


def stage(root, out, tag, commit):
    jobs = matrix('all')
    require({p.name for p in root.iterdir()} == {job['target'] for job in jobs},
            'Expected one artifact directory per release target')
    out.mkdir()
    for job in jobs:
        target = job['target']
        folder = root / target
        image = target + '.img'
        data = (folder / image).read_bytes()
        report, parts = validate(target, data)
        if job['os'] == 'linux':
            require(report.get('linux_release') == LOCK['linux_release']['tag'],
                    f'Unexpected Linux release image: {target}')
        files = artifacts(target, data, report, parts)
        require({p.name for p in folder.iterdir()} == set(files), f'Unexpected files: {target}')
        for name, raw in files.items():
            require((folder / name).read_bytes() == raw, f'Artifact mismatch: {name}')
            if name != 'SHA256SUMS':
                with (out / name).open('xb') as stream:
                    stream.write(raw)
        job.update(image=image, sha256=report['sha256'], size=report['bytes'],
                   manifest=target + '.json')
        if target in RTTHREAD:
            job['fit'] = PROFILES[target].platform + '_os.itb'

    notices = pinned_files('d213-rtthread-firmware', LOCK['d21x_boot_commit'], LOCK['d21x_notices'])
    for name, raw in notices.items():
        (out / name).write_bytes(raw)
    index = dict(tag=tag, commit=commit, linux_release=LOCK['linux_release']['tag'], builds=jobs)
    (out / 'release.json').write_text(json.dumps(index, indent=2) + '\n')
    sums = ''.join(f'{sha256(path)}  {path.name}\n' for path in sorted(out.iterdir()))
    (out / 'SHA256SUMS').write_text(sums)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('matrix').add_argument('scope')
    prepare = commands.add_parser('stage')
    prepare.add_argument('out', type=Path)
    prepare.add_argument('tag')
    prepare.add_argument('commit')
    args = parser.parse_args()
    if args.command == 'matrix':
        print('matrix=' + json.dumps(dict(include=matrix(args.scope))))
    else:
        stage(Path('artifacts'), args.out, args.tag, args.commit)
