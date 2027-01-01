# SPDX-License-Identifier: MIT
"""Render download tables and digest-bound release channels from the registry."""
import re
from pathlib import Path

from .formats import require
from .profiles import PROFILES
from .registry import ACTIVE_OS, BOARDS, ROOT, SYSTEMS, TARGETS, read_json

PROJECT = 'https://github.com/boa-z/artinchip-firmware'
DOWNLOAD = PROJECT + '/releases/download'
LABELS = {'rtthread': 'RT-Thread', 'linux': 'Linux'}


def boards(system):
    ids = {c['board'] for c in TARGETS.values() if c['os'] == system}
    return [board for key, board in BOARDS.items() if key in ids]


def hardware(system):
    return dict(schema_version=1, os=system, boards=boards(system), targets=[
        dict(target=t, board=c['board'], os=c['os'], platform=c['platform'],
             partitions=PROFILES[t].layout, warning=c['warning'])
        for t, c in TARGETS.items() if c['os'] == system])


def history(records):
    seen, stable = set(), set()
    for record in records:
        target, tag, digest = record['target'], record['tag'], record['sha256']
        require(target in TARGETS and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', tag)
                and re.fullmatch('[0-9a-f]{64}', digest), 'Invalid verification identity')
        require((target, tag) not in seen, 'Duplicate verification record')
        seen.add((target, tag))
        require(record['hardware_boot'] in ('passed', 'operator_reported', 'failed')
                and record['evidence'].startswith('https://'), 'Invalid board evidence')
        require(isinstance(record.get('stable', False), bool), 'Expected boolean stable flag')
        if record.get('stable', False):
            require(record['hardware_boot'] == 'passed' and target not in stable,
                    'Stable needs one board-tested image per target')
            stable.add(target)
        yield dict(record, url=f'{DOWNLOAD}/{tag}/{target}.img')


def catalog(index):
    system = index['os']
    records = list(history(read_json(ROOT / f'{system}.verification.json')))
    require(all(TARGETS[r['target']]['os'] == system for r in records), 'Wrong OS for verification')
    entries = []
    for build in index['builds']:
        target = build['target']
        prior = [r for r in records if r['target'] == target]
        evidence = [r for r in prior if r['sha256'] == build['sha256']]
        latest = dict(tag=index['tag'], image=build['image'], sha256=build['sha256'],
                      size=build['size'], url=f"{DOWNLOAD}/{index['tag']}/{build['image']}",
                      manifest=build['manifest'], checks=build['checks'],
                      hardware_boot=evidence[-1]['hardware_boot'] if evidence else 'not_verified')
        entries.append(dict(target=target, board=build['board'], os=build['os'],
                            warning=TARGETS[target]['warning'], latest=latest,
                            stable=next((r for r in prior if r.get('stable')), None),
                            verification=prior))
    return dict(schema_version=1, os=system, boards=boards(system), firmware=entries)


def rows(bases, rst=False):
    yield ['Board', 'Memory', *(LABELS[system] for system in bases)]
    for board, hw in BOARDS.items():
        if not any(c['board'] == board and c['os'] in bases for c in TARGETS.values()):
            continue
        row = [hw['name'], f"{hw['soc']} · {hw['ram_mib']} MiB {hw['memory']}"]
        for system, base in bases.items():
            title = LABELS[system]
            target = next((t for t, c in TARGETS.items() if c['board'] == board and c['os'] == system), None)
            if target:
                url = f'{base}/{target}.img'
                row.append(f'`{hw["family"].capitalize()} {title} IMG <{url}>`_' if rst else f'[{title} IMG]({url})')
            else:
                row.append('—')
        yield row


def readme():
    require(ACTIVE_OS is None, 'Unset AICFW_OS to render the complete download table')
    path = Path('README.rst')
    content = path.read_text()
    start = content.index('.. begin-downloads') + len('.. begin-downloads')
    end = content.index('.. end-downloads', start)
    table = '\n\n.. list-table::\n   :header-rows: 1\n\n'
    tags = read_json(ROOT / 'downloads.json')
    require(set(tags) == set(SYSTEMS), 'Missing or unknown OS download tag')
    bases = {system: f'{DOWNLOAD}/{tags[system]}' for system in SYSTEMS}
    for row in rows(bases, rst=True):
        table += '   * - ' + '\n     - '.join(row) + '\n'
    return content[:start] + table + '\n' + content[end:]


def notes(index, run):
    base = DOWNLOAD + '/' + index['tag']
    system = index['os']
    table = ['| ' + ' | '.join(row) + ' |' for row in rows({system: base})]
    table.insert(1, '| --- | --- | --- |')
    lines = ['Download **one .img** for your board and OS. Back up the board before flashing '
             'a full image in AiBurn. Check NAND geometry in [boards.json](' + base + '/boards.json).',
             '', *table, '']
    for build in index['builds']:
        target = build['target']
        if build['os'] == 'rtthread':
            source = f"https://github.com/boa-z/rt-thread/tree/{build['revision']}/bsp/artinchip/{target}"
        else:
            source = 'https://github.com/boa-z/artinchip-linux/releases/tag/' + index['linux_release']
        checks = build['checks']
        boot = ''
        if checks.get('qemu_boot') == 'passed':
            mode = 'the original PBP' if checks['emulator']['run_pbp'] else 'initialized DDR'
            boot = f' QEMU NAND boot passed with {mode}.'
        lines.append(f"- [{target}]({source}) · {TARGETS[target]['warning']}{boot}")
    lines += ['', 'All images passed offline flash planning. See [firmware.json](' + base +
              '/firmware.json) for hardware reports and stable selections. Latest builds may be untested on hardware.',
              'Verify your selected image with '
              '`sha256sum --ignore-missing -c SHA256SUMS` from the same release.', '',
              f"[Release index]({base}/release.json) · [Checksums]({base}/SHA256SUMS) · "
              f"[Build log]({PROJECT}/actions/runs/{run}) · [Notices]({PROJECT}/blob/{index['commit']}/NOTICE)"]
    return '\n'.join(lines)
