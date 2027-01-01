# SPDX-License-Identifier: MIT
"""Discover hardware and OS profiles from the installed package."""
import json
from pathlib import Path
import re

from .formats import require

ROOT = Path(__file__).parent
LOCK = json.loads((ROOT / 'inputs.lock.json').read_text())
D133 = 'd133cbs-qfn88-v1-2'
D213_RT = 'd213ecv-demo-v4-0'
D213 = 'd213ecv-demo128-nand'
D33X = 'd33x-demo-nand'


def load_registry(root):
    boards, targets = {}, {}
    for path in sorted(root.glob('*/*/board.json')):
        board = path.parent.name
        require(board not in boards, f'Duplicate board: {board}')
        hardware = json.loads(path.read_text())
        hardware.update(id=board, family=path.parent.parent.name)
        boards[board] = hardware
        for file in sorted(path.parent.glob('*.json')):
            if file == path:
                continue
            config = json.loads(file.read_text())
            system = file.stem
            target = config['target']
            require(system in ('rtthread', 'linux'), f'Unsupported OS: {system}')
            for value in (board, hardware['family'], target):
                require(re.fullmatch('[a-z0-9][a-z0-9-]*', value), f'Invalid identifier: {value}')
            require(target not in targets, f'Duplicate firmware target: {target}')
            if system == 'rtthread':
                boot = config['boot']
                require(boot['memory'] in ('psram', 'ddr') and boot['elf_bits'] in (32, 64)
                        and 0 < boot['app_mib'] <= hardware['ram_mib'], f'Invalid BSP: {target}')
                config.setdefault('fit_asset', target + '.itb')
                require(re.fullmatch(r'[a-z0-9_-]+\.itb', config['fit_asset']), 'Invalid FIT name')
                require(hardware['storage']['page_kib'] == 2, 'RT-Thread requires 2 KiB pages')
            config.update(board=board, os=system, family=hardware['family'])
            targets[target] = config
        require(any(t['board'] == board for t in targets.values()), f'No OS profiles: {board}')
    fits = [p['fit_asset'] for p in targets.values() if p['os'] == 'rtthread']
    require(targets and len(set(fits)) == len(fits), 'Empty registry or duplicate FIT name')
    return boards, targets


BOARDS, TARGETS = load_registry(ROOT / 'boards')
RTTHREAD = tuple(t for t, c in TARGETS.items() if c['os'] == 'rtthread')
LINUX = tuple(t for t, c in TARGETS.items() if c['os'] == 'linux')
