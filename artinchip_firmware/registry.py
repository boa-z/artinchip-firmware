# SPDX-License-Identifier: MIT
"""Discover hardware and OS profiles from the installed package."""
import json
import os
from pathlib import Path
import re

from .formats import require

ROOT = Path(__file__).parent
D133 = 'd133cbs-qfn88-v1-2'
D213_RT = 'd213ecv-demo-v4-0'
D213 = 'd213ecv-demo128-nand'
D33X = 'd33x-demo-nand'
SYSTEMS = ('rtthread', 'linux')


def read_json(path):
    """Reject duplicate keys before they silently replace partitions or pins."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f'{path}: duplicate key {key}')
            result[key] = value
        return result

    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique)


# In an OS-specific build even the other OS's input files may be absent.
ACTIVE_OS = os.environ.get('AICFW_OS')
require(ACTIVE_OS is None or ACTIVE_OS in SYSTEMS, f'Unknown AICFW_OS: {ACTIVE_OS}')
ACTIVE_SYSTEMS = (ACTIVE_OS,) if ACTIVE_OS else SYSTEMS
LOCKS = {system: read_json(ROOT / f'{system}.lock.json') for system in ACTIVE_SYSTEMS}


def check_rtthread(config, hardware):
    lock = LOCKS['rtthread']
    target = config['target']
    boot = config['boot']
    require(boot['memory'] in ('psram', 'ddr') and boot['elf_bits'] in (32, 64)
            and 0 < boot['app_mib'] <= hardware['ram_mib'], f'Invalid BSP: {target}')
    config.setdefault('fit_asset', target + '.itb')
    require(re.fullmatch(r'[a-z0-9_-]+\.itb', config['fit_asset']), 'Invalid FIT name')
    require(hardware['storage']['page_kib'] == 2, 'RT-Thread requires 2 KiB pages')
    require(config['sdk'] in lock and re.fullmatch('[0-9a-f]{64}', config['reference']['sha256']),
            f'Invalid SDK or reference: {target}')
    if 'pbp' in config:
        require(config['pbp'] in lock['vendor']['pbp'], f'Unpinned PBP: {target}')
    if 'qemu' in config:
        test = config['qemu']
        storage = hardware['storage']
        require(storage['size_mib'] == 128 and storage['block_kib'] == 128,
                'W25N01GV requires 128 MiB and 128 KiB erase blocks')
        require(re.fullmatch('[a-z0-9-]+', test['machine']) and type(test['run_pbp']) is bool
                and re.fullmatch('[0-9a-f]{64}', test['page_table_sha256'])
                and 0 < test['min_heap_mib'] < boot['app_mib']
                and isinstance(test['devices'], list) and test['devices'],
                f'Invalid QEMU settings: {target}')


def load_registry(root, system_filter=None):
    boards, targets = {}, {}
    families = set()
    reserved = {'all', *SYSTEMS}
    pattern = f'*/*/{system_filter}.json' if system_filter else '*/*/*.json'
    for directory in sorted({path.parent for path in root.glob(pattern)}):
        board, family = directory.name, directory.parent.name
        path = directory / 'board.json'
        require(path.is_file(), f'Missing hardware definition: {path}')
        require(board not in boards, f'Duplicate board: {board}')
        require(family not in reserved, f'Ambiguous family scope: {family}')
        families.add(family)
        hardware = read_json(path)
        hardware.update(id=board, family=family)
        storage = hardware['storage']
        require(storage['media'] == 'spi-nand' and storage['page_kib'] > 0
                and storage['block_kib'] > 0 and storage['block_kib'] % storage['page_kib'] == 0
                and storage['size_mib'] > 0 and hardware['ram_mib'] > 0, f'Invalid hardware: {board}')
        boards[board] = hardware
        profiles = ([directory / f'{system_filter}.json'] if system_filter
                    else sorted(set(directory.glob('*.json')) - {path}))
        require(profiles, f'No OS profiles: {board}')
        for file in profiles:
            system = file.stem
            require(system in SYSTEMS, f'Unsupported OS: {system}')
            config = read_json(file)
            target = config['target']
            for value in (board, family, target):
                require(re.fullmatch('[a-z0-9][a-z0-9-]*', value), f'Invalid identifier: {value}')
            require(target not in targets, f'Duplicate firmware target: {target}')
            require(target not in ('boards', 'firmware', 'release', 'checks'),
                    f'Reserved manifest name: {target}')
            if system == 'rtthread':
                check_rtthread(config, hardware)
            else:
                require('qemu' not in config, 'NAND boot tests require RT-Thread')
            config.update(board=board, os=system, family=family)
            targets[target] = config
    require(not targets.keys() & (families | reserved), 'Ambiguous firmware target scope')
    fits = [p['fit_asset'] for p in targets.values() if p['os'] == 'rtthread']
    require(targets and len(set(fits)) == len(fits), 'Empty registry or duplicate FIT name')
    return boards, targets


BOARDS, TARGETS = load_registry(ROOT / 'boards', ACTIVE_OS)
RTTHREAD = tuple(t for t, c in TARGETS.items() if c['os'] == 'rtthread')
LINUX = tuple(t for t, c in TARGETS.items() if c['os'] == 'linux')
