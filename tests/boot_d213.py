# SPDX-License-Identifier: MIT
"""Boot the packaged D213 RT-Thread targets on disposable W25N01GV NAND."""
import argparse
import hashlib
import os
from pathlib import Path
import select
import struct
import subprocess
import tempfile
import time

from artinchip_firmware.bundle import validate
from artinchip_firmware.formats import require
from artinchip_firmware.profiles import D213_RT, PROFILES
from artinchip_firmware.rtthread import PAGE, spl_pages


def page_table(spl):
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
    # First page of the matching Luban-Lite mk_image.py -b programmer image.
    require(hashlib.sha256(table).hexdigest() ==
            '2c14eaa0481274d47cd8a40e9f50d7a17a0d89340f0ea6c6df55f7022eaf318c',
            'Unexpected SDK AICP page')
    return table


def nand_image(image, nand):
    _, parts = validate(D213_RT, image.read_bytes())
    with nand.open('wb') as stream:
        stream.write(b'\xff' * (PAGE + 64) * 65536)
        for part in parts:
            if not part.name.startswith('image.target.'):
                continue
            region = PROFILES[D213_RT].layout[part.partition]
            data = part.payload
            if part.partition == 'spl':
                data = page_table(data) + data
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
                'D213 boot failed')
    return output


def boot(qemu, machine, image):
    with tempfile.TemporaryDirectory() as tmp:
        nand = Path(tmp) / 'nand.raw'
        nand_image(image, nand)
        cmd = [qemu, '-M', machine + ',boot-nand=on', '-display', 'none', '-serial', 'stdio',
               '-monitor', 'none', '-drive', f'if=none,id=nand,format=raw,file={nand},snapshot=on',
               '-device', 'w25n01gv,bus=qspi0,drive=nand']
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as process:
            try:
                log = wait_for(process, b'msh >')
                for marker in (b'FDT CRC32 verify OK', b'Thread Operating System', D213_RT.upper().encode()):
                    require(marker in log, f'Missing NAND boot marker {marker!r}')
                process.stdin.write(b'free\r')
                process.stdin.flush()
                require(b'available' in wait_for(process, b'msh >'), 'No MSH heap report')
            finally:
                process.kill()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu')
    parser.add_argument('image', type=Path)
    parser.add_argument('--machine', default='artinchip-d21x-d213ecv-demo')
    args = parser.parse_args()
    boot(args.qemu, args.machine, args.image)
