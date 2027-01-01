"""Route work without importing either OS's firmware or input locks."""
import json
from pathlib import Path
import subprocess
import sys

SYSTEMS = ('rtthread', 'linux')


def changed_systems(paths):
    systems = set()
    for path in paths:
        if path.startswith('artinchip_firmware/vendor/') or Path(path).name in (
                'rtthread.py', 'nand_boot.py', 'd13x.py', 'test_d13x.py', 'test_d21x.py',
                'rtthread.lock.json', 'rtthread.verification.json', 'rtthread.json'):
            systems.add('rtthread')
        elif Path(path).name in ('linux.lock.json', 'linux.verification.json', 'linux.json'):
            systems.add('linux')
        elif path not in ('README.rst', 'artinchip_firmware/downloads.json'):
            return SYSTEMS  # Shared code, hardware or workflow.
    return sorted(systems) or SYSTEMS


def select(scope, before):
    if scope in SYSTEMS:
        return [scope]
    if scope == 'all':
        if not before or not before.strip('0'):
            return SYSTEMS
        diff = subprocess.run(['git', 'diff', '--name-only', before, 'HEAD'], capture_output=True, text=True)
        return changed_systems(diff.stdout.splitlines()) if diff.returncode == 0 else SYSTEMS
    systems = set()
    for system in SYSTEMS:
        for path in Path('artinchip_firmware/boards').glob(f'*/*/{system}.json'):
            if scope == path.parent.parent.name or scope == json.loads(path.read_text())['target']:
                systems.add(system)
    if not systems:
        raise SystemExit(f'Unknown build scope: {scope}')
    return sorted(systems)


if __name__ == '__main__':
    print('systems=' + json.dumps(select(*sys.argv[1:])))
