# SPDX-License-Identifier: MIT
"""Boot the packaged D133 or D213 RT-Thread targets on disposable W25N01GV NAND."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import tempfile
import time

from artinchip_firmware.bundle import validate
from artinchip_firmware.formats import require
from artinchip_firmware.profiles import D133, D213_RT, PROFILES
from artinchip_firmware.rtthread import PAGE, spl_pages


MACHINES = {
    D133: 'artinchip-d13x-demo88-nand',
    D213_RT: 'artinchip-d21x-d213ecv-demo',
}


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
    # D213 comes from the SDK programmer image. D133 pins the page
    # accepted by the Demo88 ROM with the locked PBP and tinySPL.
    digest = {
        D133: 'd86ba30c7d78abf9eb5380783f184f90912eb8ba3bf7f2c74aa66e2c371afd3b',
        D213_RT: '2c14eaa0481274d47cd8a40e9f50d7a17a0d89340f0ea6c6df55f7022eaf318c',
    }
    require(hashlib.sha256(table).hexdigest() == digest[target], 'Unexpected AICP page')
    return table


def nand_image(image, nand, target):
    _, parts = validate(target, image.read_bytes())
    with nand.open('wb') as stream:
        stream.write(b'\xff' * (PAGE + 64) * 65536)
        for part in parts:
            if not part.name.startswith('image.target.'):
                continue
            region = PROFILES[target].layout[part.partition]
            data = part.payload
            if part.partition == 'spl':
                data = page_table(data, target) + data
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


def boot(qemu, machine, image, target, bios_dir):
    machine = (machine or MACHINES[target]) + ',boot-nand=on'
    if target == D133:
        machine += ',run-pbp=on'

    with tempfile.TemporaryDirectory() as tmp:
        nand = Path(tmp) / 'nand.raw'
        nand_image(image, nand, target)
        cmd = [qemu, '-M', machine, '-display', 'none', '-serial', 'stdio',
               '-monitor', 'none', '-drive', f'if=none,id=nand,format=raw,file={nand},snapshot=on',
               '-device', 'w25n01gv,bus=qspi0,drive=nand']
        if bios_dir:
            cmd += ['-L', str(bios_dir)]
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
                expected = {b'uart0', b'gpio', b'wdt', b'rtc'}
                if target == D213_RT:
                    expected.update({b'i2c0', b'i2c3', b'adc0'})
                require(expected <= names, f'Missing devices {expected - names}')
                process.stdin.write(b'free\r')
                process.stdin.flush()
                report = wait_for(process, b'msh >')
                match = re.search(rb'available\s*:\s*(\d+)', report)
                require(match, 'No MSH heap report')
                available = int(match[1])
                # Permit growth of the default firmware while catching wrong RAM layouts.
                low, high = (8, 16) if target == D133 else (64, 120)
                require(low << 20 < available < high << 20, f'Unexpected free heap: {available}')
            finally:
                process.kill()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu')
    parser.add_argument('image', type=Path)
    parser.add_argument('--machine')
    parser.add_argument('--target', choices=MACHINES, default=D213_RT)
    parser.add_argument('--bios-dir', type=Path)
    args = parser.parse_args()
    boot(args.qemu, args.machine, args.image, args.target, args.bios_dir)
