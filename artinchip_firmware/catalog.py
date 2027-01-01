# SPDX-License-Identifier: MIT
"""Render download tables and digest-bound release channels from the registry."""
import re
from pathlib import Path

from .formats import require
from .profiles import PROFILES
from .registry import BOARDS, ROOT, TARGETS, read_json

PROJECT = 'https://github.com/boa-z/artinchip-firmware'
DOWNLOAD = PROJECT + '/releases/download'
LABELS = {'rtthread': 'RT-Thread', 'linux': 'Linux'}


def hardware():
    return dict(schema_version=1, boards=list(BOARDS.values()), targets=[
        dict(target=t, board=c['board'], os=c['os'], platform=c['platform'],
             partitions=PROFILES[t].layout, warning=c['warning'])
        for t, c in TARGETS.items()])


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
    records = list(history(read_json(ROOT / 'verification.json')))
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
    return dict(schema_version=1, boards=list(BOARDS.values()), firmware=entries)


def rows(base, rst=False):
    yield ['Board', 'Memory', *LABELS.values()]
    for board, hw in BOARDS.items():
        row = [hw['name'], f"{hw['soc']} · {hw['ram_mib']} MiB {hw['memory']}"]
        for system, title in LABELS.items():
            target = next((t for t, c in TARGETS.items() if c['board'] == board and c['os'] == system), None)
            if target:
                url = f'{base}/{target}.img'
                row.append(f'`{hw["family"].capitalize()} {title} IMG <{url}>`_' if rst else f'[{title} IMG]({url})')
            else:
                row.append('—')
        yield row


def readme():
    path = Path('README.rst')
    content = path.read_text()
    start = content.index('.. begin-downloads') + len('.. begin-downloads')
    end = content.index('.. end-downloads', start)
    table = '\n\n.. list-table::\n   :header-rows: 1\n\n'
    for row in rows(PROJECT + '/releases/latest/download', rst=True):
        table += '   * - ' + '\n     - '.join(row) + '\n'
    return content[:start] + table + '\n' + content[end:]


def notes(index, run):
    base = DOWNLOAD + '/' + index['tag']
    table = ['| ' + ' | '.join(row) + ' |' for row in rows(base)]
    table.insert(1, '| ' + ' | '.join(['---'] * (len(LABELS) + 2)) + ' |')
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
              'Separate ITBs are for inspection. Verify your selected image with '
              '`sha256sum --ignore-missing -c SHA256SUMS` from the same release.', '',
              f"[Release index]({base}/release.json) · [Checksums]({base}/SHA256SUMS) · "
              f"[Build log]({PROJECT}/actions/runs/{run}) · [Notices]({PROJECT}/blob/{index['commit']}/NOTICE)"]
    return '\n'.join(lines)
