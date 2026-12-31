# SPDX-License-Identifier: MIT
"""Generate a single-segment D133CCS image from a native RT-Thread BSP build."""
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zlib

from .formats import check_aic, fdtget, inspect_fit, require, sha256
from .profiles import D133, LOCK, PROFILES

BOARD = PROFILES[D133]
BASE = 0x40000000
PAGE = 2048
OS_LIMIT = BOARD.layout['os']['size']
# demo88-nand tinySPL is linked within the lower 8 MiB even on the 16 MiB part.
SPL_BASE = 0x40400000
SPL_ENTRY = SPL_BASE + 256


def resources(sdk=None):
    """Use local SDK data or download just four pinned inputs. Never execute SDK code."""
    revision = LOCK['luban_lite_commit']
    result = {}
    for name, digest in LOCK['sdk'].items():
        root = sdk if sdk else Path('.cache') / revision
        path = root / name
        if not sdk and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            url = f'https://raw.githubusercontent.com/boa-z/luban-lite/{revision}/{name}'
            with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                download = Path(tmp) / path.name
                subprocess.run(['curl', '-fsSL', '--retry', '3', '-o', download, url], check=True)
                require(sha256(download) == digest, f'Download mismatch: {name}')
                download.replace(path)
        data = path.read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest, f'SDK input mismatch: {name}')
        result[path.name] = data
    return result


def mtd():
    names = []
    for name, part in BOARD.layout.items():
        if name == 'unused':
            continue
        kib = part['size'] // 1024
        size = f'{kib // 1024}m' if kib % 1024 == 0 else f'{kib}k'
        names.append(f'{size}({name})')
    return 'spi0.0:' + ','.join(names)


def private_data(raw):
    # The locked JSON stores each PSRAM register group in wire order.
    text = re.sub(r'//[^\n]*', '', raw.decode())
    cfg = json.loads(re.sub(r',\s*([}\]])', r'\1', text))

    def section(tag, data):
        return struct.pack('<II', 0x41490000 | tag, len(data)) + data

    def words(values):
        return b''.join(struct.pack('<I', int(value, 0)) for value in values)

    psram = cfg['psram']
    params = struct.pack('<I', len(psram))
    for entry in psram.values():
        row = b''.join(words(entry[key].values()) for key in
                       ('common', 'reset', 'getid', 'init', 'xip_cfg', 'backup'))
        require(len(row) == 44 * 4, 'Invalid PSRAM configuration')
        params += row
    system = cfg['system']
    jtag = system['jtag']
    parts = f'mtd={mtd()};nftl=data:-(data);data_r:-(data);'.encode()
    result = (section(6, params) + section(4, words(system['upgmode'].values())) +
              section(2, words(system['uart']['main'].values())) +
              section(3, words([jtag['jtag_only'], *jtag['main'].values()])) +
              section(5, parts + bytes(4 - len(parts) % 4)) + section(0xffff, b''))
    require(len(result) == PAGE, 'Unexpected private resource size')
    return result


def environment(raw):
    values = [b'MTD=' + mtd().encode(), *raw.splitlines()]
    body = b'\0'.join(values) + b'\0\0'
    require(len(body) <= 4091, 'Boot environment too large')
    body = body.ljust(4091, b'\xff')
    return struct.pack('<IB', zlib.crc32(body), 1) + body


def boot_block(private, *, pbp=b'', loader=b'', extension=False):
    """Unsigned AIC v1 with the optional 512-byte-aligned second loader."""
    require(bool(pbp) != bool(loader), 'Expected PBP or loader')
    data = bytearray(256)
    if loader:
        struct.pack_into('<III', data, 20, len(loader), SPL_BASE, SPL_ENTRY)
        data.extend(loader)
        data.extend(bytes(-len(data) % 256))
    else:
        struct.pack_into('<II', data, 72, 256, len(pbp))
        data.extend(pbp)
    struct.pack_into('<II', data, 64, len(data), len(private))
    data.extend(private)
    data.extend(bytes(-len(data) % 256))
    size = len(data) + 16
    struct.pack_into('<4sIII', data, 0, b'AIC ', 0, 0x10001, size)
    struct.pack_into('<II', data, 40, len(data), 16)
    if extension:
        struct.pack_into('<I', data, 80, size + (-size % 512))
    data.extend(hashlib.md5(data[8:], usedforsecurity=False).digest())
    checksum = ~sum(x for x, in struct.iter_unpack('<I', data)) & 0xffffffff
    struct.pack_into('<I', data, 4, checksum)
    check_aic(data)
    if extension:
        data.extend(bytes(-size % 512))
    return bytes(data)


def boot_files(inputs):
    private = private_data(inputs['pbp_cfg.json'])
    pbp = inputs['d13x.pbp']
    init = boot_block(private, pbp=pbp)
    boot = (boot_block(private, pbp=pbp, extension=True) +
            boot_block(private, loader=inputs['bootloader.bin']))
    require(len(boot) <= 404 * 1024, 'SPL exceeds demo88 boot limit')
    env = environment(inputs['env.txt'])
    return {'image.updater.psram': init, 'image.updater.spl': boot, 'image.target.spl': boot,
            'image.target.env': env, 'image.target.env_r': env}


def read_bsp(directory):
    """Reject a stale BIN, the wrong chip variant, or a mislinked ELF."""
    elf = directory / 'rtthread.elf'
    raw = elf.read_bytes()
    binary = (directory / 'rtthread.bin').read_bytes()
    require(len(raw) >= 52 and raw[:6] == b'\x7fELF\x01\x01', 'Expected little-endian ELF32')
    kind, arch, _, entry, start, _, flags, _, stride, count = struct.unpack_from('<HHIIIIIHHH', raw, 16)
    require((kind, arch, entry, flags & 7) == (2, 243, BASE, 5), 'Expected RV32 RVC/ILP32D at PSRAM base')
    require(stride == 32 and start + count * stride <= len(raw), 'Invalid program headers')
    headers = [struct.unpack_from('<8I', raw, start + i * stride) for i in range(count)]
    loads = [h for h in headers if h[0] == 1]
    require(len(loads) == 1, 'Expected a single load segment')
    _, offset, va, pa, size, memory, perms, _ = loads[0]
    require(va == pa == BASE and perms & 1 and 0 < size <= memory <= 16 << 20,
            'Invalid D133CCS load segment')
    require(size == len(binary) and raw[offset:offset + size] == binary, 'ELF/BIN mismatch')
    require(D133.upper().encode() in binary, 'Unexpected BSP identifier')
    prefix = os.environ.get('RTT_CC_PREFIX') or 'riscv64-unknown-elf-'
    nm = Path(os.environ.get('RTT_EXEC_PATH', '')) / (prefix + 'nm')
    symbols = subprocess.check_output([str(nm), elf], text=True)
    syms = {cols[2]: int(cols[0], 16) for line in symbols.splitlines()
            if len(cols := line.split()) == 3 and cols[2] in ('__heap_start', '__heap_end')}
    require(syms.get('__heap_end') == BASE + (16 << 20) and
            BASE + memory <= syms.get('__heap_start', 0) < syms['__heap_end'],
            'Expected D133CCS 16 MiB PSRAM layout')
    return binary


def fit(binary, epoch):
    """Emit the SDK external-data FIT layout, including both offset and position."""
    require(0 < len(binary) <= OS_LIMIT - PAGE, 'FIT exceeds 4 MiB OS partition')
    require(0 <= epoch <= 0xffffffff, 'Invalid SOURCE_DATE_EPOCH')
    md5 = hashlib.md5(binary, usedforsecurity=False).digest().hex(' ')
    source = f'''/dts-v1/;
/ {{
    description = "Artinchip Luban-lite";
    #address-cells = <1>;
    timestamp = <{epoch}>;
    images {{
        version = "1.0.0";
        seg0 {{
            description = "Artinchip segment 0";
            type = "firmware";
            arch = "riscv";
            os = "artinchip";
            load = <{BASE}>;
            entry = <{BASE}>;
            data-offset = <0>;
            data-size = <{len(binary)}>;
            data-position = <{PAGE}>;
            hash-1 {{ algo = "crc32"; value = <{zlib.crc32(binary)}>; }};
            hash-2 {{ algo = "md5"; value = [{md5}]; }};
        }};
    }};
    configurations {{
        default = "conf-1";
        conf-1 {{ description = "Luban-lite firmware"; firmware = "seg0"; }};
    }};
}};
'''
    header = subprocess.check_output(['dtc', '-I', 'dts', '-O', 'dtb'], input=source.encode())
    require(len(header) <= PAGE, 'FIT header exceeds first page')
    return header.ljust(PAGE, b'\0') + binary + bytes(-len(binary) % PAGE)


def verify_fit(data, expected=None):
    require(PAGE < len(data) <= OS_LIMIT, 'Bad D133 FIT size')
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'd13x_os.itb'
        path.write_bytes(data)
        epoch = int(fdtget(path, '/', 'timestamp', 'u'))
        size = int(fdtget(path, '/images/seg0', 'data-size', 'u'))
        binary = data[PAGE:PAGE + size]
        require(expected is None or binary == expected, 'Wrong RT-Thread payload')
        require(data == fit(binary, epoch), 'Invalid D133 FIT header, data or padding')
        report = inspect_fit(path, require_hashes=True)
        require(report['images'][0]['sha256'] == hashlib.sha256(binary).hexdigest(),
                'FIT extraction mismatch')
        return dict(report, timestamp=epoch, load=hex(BASE), entry=hex(BASE), bytes=len(binary))
