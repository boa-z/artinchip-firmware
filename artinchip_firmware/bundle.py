# SPDX-License-Identifier: MIT
"""Assemble and verify the image, manifest and checksums as one artifact set."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import zlib

from .formats import require, sha256
from .profiles import PROFILES
from .registry import BOARDS, LOCKS, RTTHREAD, TARGETS


def validate(target, image, binary=None):
    version, parts = PROFILES[target].verify(image)
    records = [dict(p.record(), ram=hex(p.ram), attributes=p.attributes.decode('ascii')) for p in parts]
    config = TARGETS[target]
    board = BOARDS[config['board']]
    lock = LOCKS[config['os']]
    report = dict(target=target, version=version, media=PROFILES[target].media, bytes=len(image),
                  sha256=hashlib.sha256(image).hexdigest(), components=records,
                  hardware_flash='not_verified')
    if target in RTTHREAD:
        from . import rtthread

        require(version == '1.0.0', 'RT-Thread FIT and container versions disagree')
        payload = next(p.payload for p in parts if p.name == 'image.target.os')
        report.update(soc=board['soc'], luban_lite=lock['luban_lite_commit'],
                      sdk_inputs=lock[config['sdk']])
        memory = 'ddr3_mib' if config['boot']['memory'] == 'ddr' else 'psram_mib'
        report[memory] = board['ram_mib']
        if 'pbp' in config:
            spl = next(p.payload for p in parts if p.name == 'image.target.spl')
            pbp = config['pbp']
            report.update(boot_revision=lock['vendor']['pbp_commit'],
                          boot_inputs={pbp: lock['vendor']['pbp'][pbp]},
                          spl_table_entries=rtthread.spl_pages(len(spl)))
        report['fit'] = rtthread.verify_fit(payload, binary, target)
    else:
        require(binary is None, 'BSP comparison is only available for RT-Thread')
        report['linux_profile_revision'] = lock['linux_commit']
        release = lock['linux_release']
        if release['images'][target]['sha256'] == report['sha256']:
            report['linux_release'] = release['tag']
    return report, parts


def artifacts(target, data, report, parts):
    result = {target + '.img': data, target + '.json': (json.dumps(report, indent=2) + '\n').encode()}
    if target in RTTHREAD:
        result[TARGETS[target]['fit_asset']] = next(p.payload for p in parts if p.name == 'image.target.os')
    sums = ''.join(f'{hashlib.sha256(raw).hexdigest()}  {name}\n' for name, raw in result.items())
    result['SHA256SUMS'] = sums.encode()
    return result


def publish(target, payloads, out, binary=None):
    data = PROFILES[target].encode(payloads)
    report, parts = validate(target, data, binary)
    files = artifacts(target, data, report, parts)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        for name, raw in files.items():
            (Path(tmp) / name).write_bytes(raw)
        for name in files:
            (Path(tmp) / name).replace(out / name)
    image = out / (target + '.img')
    print(f'{image}  {len(data)} bytes  SHA256 {sha256(image)}')


def check_plan(image, parts):
    """Only inspect the offline artinchip-flash plan. No USB access is required."""
    cmd = ['artinchip-flash', 'burn', image, '--plan', '--json']
    plan = json.loads(subprocess.check_output(cmd))
    require(plan['mode'] == 0 and len(plan['components']) == len(parts), 'Expected full-disk plan')
    for item, part in zip(plan['components'], parts, strict=True):
        require(item['name'] == part.name and item['partition'] == part.partition
                and item['size'] == len(part.payload) and int(item['crc'], 16) == zlib.crc32(part.payload),
                f'Flash plan mismatch: {part.name}')
        if b'required' in part.attributes.split(b';'):
            require(item['selected'], f'Required component omitted: {part.name}')
    return [item['name'] for item in plan['components'] if item['selected']]
