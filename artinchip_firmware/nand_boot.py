# SPDX-License-Identifier: MIT
"""Boot the packaged D133 or D213 RT-Thread targets on disposable W25N01GV NAND."""
import hashlib
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import tempfile
import time

from .formats import require
from .profiles import PROFILES
from .registry import TARGETS
from .rtthread import PAGE, spl_pages


def page_table(spl, target):
    """Two columns of 101 page addresses and checksums, including the table itself."""
    def checksum(data):
        return ~sum(x for x, in struct.iter_unpack('<I', data)) & 0xffffffff

    table = bytearray(b'\xff' * PAGE)
    count = spl_pages(len(spl))
    struct.pack_into('<4sIHBBB', table, 0, b'AICP', count, PAGE, 64, 0xff, 1)
    struct.pack_into('<I', table, 20, 0)
    struct.pack_into('<I', table, 36, 0)
    for row in range(1, count):
        record = 20 + (row % 101) * 20
        value = checksum(spl[(row - 1) * PAGE:row * PAGE])
        if row < 101:
            struct.pack_into('<I', table, record, row)
            struct.pack_into('<I', table, record + 16, value)
        else:
            struct.pack_into('<II', table, record + 4, row, value)
    struct.pack_into('<I', table, 36, checksum(table))
    expected = TARGETS[target]['qemu']['page_table_sha256']
    require(hashlib.sha256(table).hexdigest() == expected, 'Unexpected AICP page')
    return table


def nand_image(parts, nand, target):
    with nand.open('wb') as stream:
        stream.write(b'\xff' * (PAGE + 64) * 65536)
        for part in parts:
            if not part.name.startswith('image.target.'):
                continue
            region = PROFILES[target].layout[part.partition]
            data = part.payload
            if part.partition == 'spl':
                data = page_table(data, target) + data
            require(len(data) <= region['size'], f'NAND overflow: {part.partition}')
            stream.seek(region['offset'] // PAGE * (PAGE + 64))
            for pos in range(0, len(data), PAGE):
                stream.write(data[pos:pos + PAGE].ljust(PAGE + 64, b'\xff'))


def wait_for(process, marker):
    deadline = time.monotonic() + 45
    output = bytearray()
    while marker not in output:
        timeout = deadline - time.monotonic()
        require(timeout > 0 and select.select([process.stdout], [], [], timeout)[0],
                f'Timeout waiting for {marker!r}')
        chunk = os.read(process.stdout.fileno(), 4096)
        require(chunk, f'QEMU exited before {marker!r}')
        print(chunk.decode(errors='replace'), end='', flush=True)
        output.extend(chunk)
        require(b'Exception' not in output and b'assertion failed' not in output,
                'RT-Thread boot failed')
    return bytes(output)


def verify_boot(target, result):
    config = TARGETS[target]
    test = config['qemu']
    require(result.get('machine') == test['machine'] and result.get('run_pbp') is test['run_pbp'],
            'Wrong QEMU machine or boot mode')
    missing = set(test['devices']) - set(result.get('devices', []))
    require(not missing, f'Missing devices {missing}')
    available = result.get('available_bytes', 0)
    low, high = test['min_heap_mib'], config['boot']['app_mib']
    require(low << 20 < available < high << 20, f'Unexpected free heap: {available}')


def boot(qemu, parts, target):
    config = TARGETS[target]
    test = config['qemu']
    machine = test['machine'] + ',boot-nand=on'
    if test['run_pbp']:
        machine += ',run-pbp=on'

    with tempfile.TemporaryDirectory() as tmp:
        nand = Path(tmp) / 'nand.raw'
        nand_image(parts, nand, target)
        cmd = [qemu, '-M', machine, '-display', 'none', '-serial', 'stdio',
               '-monitor', 'none', '-drive', f'if=none,id=nand,format=raw,file={nand},snapshot=on',
               '-device', 'w25n01gv,bus=qspi0,drive=nand']
        if test['run_pbp']:
            cmd += ['-L', qemu.parent]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as process:
            try:
                log = wait_for(process, b'msh >')
                for marker in (b'FDT CRC32 verify OK', b'Thread Operating System', target.upper().encode()):
                    require(marker in log, f'Missing NAND boot marker {marker!r}')
                process.stdin.write(b'list device\r')
                process.stdin.flush()
                listing = wait_for(process, b'msh >')
                names = {line.split()[0] for line in listing.splitlines() if line.split()}
                expected = {name.encode() for name in test['devices']}
                process.stdin.write(b'free\r')
                process.stdin.flush()
                report = wait_for(process, b'msh >')
                match = re.search(rb'available\s*:\s*(\d+)', report)
                require(match, 'No MSH heap report')
                result = dict(machine=test['machine'], run_pbp=test['run_pbp'],
                              devices=sorted(name.decode() for name in names & expected),
                              available_bytes=int(match[1]))
                verify_boot(target, result)
                return result
            finally:
                process.kill()
