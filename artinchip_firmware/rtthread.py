# SPDX-License-Identifier: MIT
"""Build D133CCS and D213ECV AiBurn images from native RT-Thread BSPs."""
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
from .profiles import PROFILES
from .registry import D133, D213_RT, LOCKS, ROOT, TARGETS

LOCK = LOCKS['rtthread']
BASE = 0x40000000
PAGE = 2048
OS_LIMIT = PROFILES[D133].layout['os']['size']
# demo88-nand tinySPL is linked within the lower 8 MiB even on the 16 MiB part.
SPL_BASE = int(TARGETS[D133]['boot']['loader_base'], 0)
D213_SPL_BASE = int(TARGETS[D213_RT]['boot']['loader_base'], 0)


def pinned_files(repo, revision, inputs, root=None):
    """Read pinned data from a checkout or the download cache. Never execute SDK code."""
    result = {}
    for name, digest in inputs.items():
        path = (root or Path('.cache') / revision) / name
        if not root and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            url = f'https://raw.githubusercontent.com/boa-z/{repo}/{revision}/{name}'
            with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                download = Path(tmp) / path.name
                subprocess.run(['curl', '-fsSL', '--retry', '3', '-o', download, url], check=True)
                require(sha256(download) == digest, f'Download mismatch: {name}')
                download.replace(path)
        data = path.read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest, f'SDK input mismatch: {name}')
        result[path.name] = data
    return result


def vendor_file(group, name):
    digest = LOCK['vendor'][group][name]
    data = (ROOT / 'vendor' / name).read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest, f'Vendor input mismatch: {name}')
    return data


def resources(sdk=None, target=D133):
    config = TARGETS[target]
    result = pinned_files('luban-lite', LOCK['luban_lite_commit'], LOCK[config['sdk']], sdk)
    if 'pbp' in config:
        name = config['pbp']
        result[name] = vendor_file('pbp', name)
    return result


def mtd(target=D133):
    names = []
    for name, part in PROFILES[target].layout.items():
        if name == 'unused':
            continue
        kib = part['size'] // 1024
        size = f'{kib // 1024}m' if kib % 1024 == 0 else f'{kib}k'
        names.append(f'{size}({name})')
    return 'spi0.0:' + ','.join(names)


def private_data(raw, target=D133):
    # The locked JSON stores each memory register group in wire order.
    text = re.sub(r'//[^\n]*', '', raw.decode())
    cfg = json.loads(re.sub(r',\s*([}\]])', r'\1', text))

    def section(tag, data):
        return struct.pack('<II', 0x41490000 | tag, len(data)) + data

    def words(values):
        return b''.join(struct.pack('<I', int(value, 0)) for value in values)

    ddr = TARGETS[target]['boot']['memory'] == 'ddr'
    memory = cfg['dram' if ddr else 'psram']
    params = struct.pack('<I', len(memory))
    for entry in memory.values():
        if ddr:
            row = words(entry.values())
            require(len(row) == 33 * 4, 'Invalid DDR configuration')
        else:
            row = b''.join(words(entry[key].values()) for key in
                           ('common', 'reset', 'getid', 'init', 'xip_cfg', 'backup'))
            require(len(row) == 44 * 4, 'Invalid PSRAM configuration')
        params += row
    system = cfg['system']
    jtag = system['jtag']
    parts = f'mtd={mtd(target)};nftl=data:-(data);data_r:-(data);'.encode()
    result = (section(1 if ddr else 6, params) + section(4, words(system['upgmode'].values())) +
              section(2, words(system['uart']['main'].values())) +
              section(3, words([jtag['jtag_only'], *jtag['main'].values()])) +
              section(5, parts + bytes(4 - len(parts) % 4)) + section(0xffff, b''))
    require(len(result) == (552 if ddr else PAGE), 'Unexpected private resource size')
    return result


def environment(raw, target=D133):
    values = [b'MTD=' + mtd(target).encode(), *raw.splitlines()]
    body = b'\0'.join(values) + b'\0\0'
    require(len(body) <= 4091, 'Boot environment too large')
    body = body.ljust(4091, b'\xff')
    return struct.pack('<IB', zlib.crc32(body), 1) + body


def boot_block(private, *, pbp=b'', loader=b'', extension=False, load=SPL_BASE):
    """Unsigned AIC v1 with the optional 512-byte-aligned second loader."""
    require(bool(pbp) != bool(loader), 'Expected PBP or loader')
    data = bytearray(256)
    if loader:
        struct.pack_into('<III', data, 20, len(loader), load, load + 256)
        data.extend(loader)
        data.extend(bytes(-len(data) % 256))
    else:
        struct.pack_into('<II', data, 72, 256, len(pbp))
        data.extend(pbp)
        data.extend(bytes(-len(data) % 32))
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


def spl_pages(size):
    # nand_fwc_spl.c counts the page table itself in the two banks of 101 entries.
    pages = (size + PAGE - 1) // PAGE + 1
    require(size > 0 and pages <= 202, f'SPL exceeds NAND page table ({pages}/202)')
    return pages


def boot_files(inputs, target=D133):
    boot = TARGETS[target]['boot']
    config = 'ddr_init.json' if boot['memory'] == 'ddr' else 'pbp_cfg.json'
    init_name = 'image.updater.' + boot['memory']
    load = int(boot['loader_base'], 0)
    private = private_data(inputs[config], target)
    pbp = inputs[PROFILES[target].platform + '.pbp']
    init = boot_block(private, pbp=pbp)
    boot = (boot_block(private, pbp=pbp, extension=True) +
            boot_block(private, loader=inputs['bootloader.bin'], load=load))
    spl_pages(len(boot))
    env = environment(inputs['env.txt'], target)
    return {init_name: init, 'image.updater.spl': boot, 'image.target.spl': boot,
            'image.target.env': env, 'image.target.env_r': env}


def read_bsp(directory, target=D133):
    """Check executable segments, zero-filled alignment gaps and loader reservations."""
    elf = directory / 'rtthread.elf'
    raw = elf.read_bytes()
    binary = (directory / 'rtthread.bin').read_bytes()
    boot = TARGETS[target]['boot']
    bits = boot['elf_bits']
    rv64 = bits == 64
    limit = boot['app_mib'] << 20
    header = struct.Struct('<HHIQQQIHHH' if rv64 else '<HHIIIIIHHH')
    segment = struct.Struct('<II6Q' if rv64 else '<8I')
    require(len(raw) >= (64 if rv64 else 52) and raw[:6] == b'\x7fELF' + bytes([bits // 32, 1]),
            f'Expected little-endian ELF{bits}')
    kind, arch, _, entry, start, _, flags, _, stride, count = header.unpack_from(raw, 16)
    require((kind, arch, entry, flags & 7) == (2, 243, BASE, 5),
            f'Expected RV{bits} RVC double-float ABI at RAM base')
    require(stride == segment.size and start + count * stride <= len(raw), 'Invalid program headers')
    loads = []
    for fields in segment.iter_unpack(raw[start:start + count * stride]):
        if fields[0] != 1:
            continue
        if rv64:
            _, perms, offset, va, pa, size, memory, _ = fields
        else:
            _, offset, va, pa, size, memory, perms, _ = fields
        require(va == pa and BASE <= va and 0 < size <= memory and va + memory <= BASE + limit,
                f'Invalid {target} load segment')
        require(offset + size <= len(raw), 'Truncated load segment')
        loads.append((va - BASE, offset, size, memory, perms))
    require(len(loads) in ((1, 2) if rv64 else (1,)), 'Unexpected load segment count')
    require(loads[0][0] == 0 and loads[0][4] & 1, 'Entry outside executable segment')
    end = 0
    image = bytearray()
    for pos, offset, size, memory, _ in loads:
        require(pos >= end and pos + size <= PROFILES[target].layout['os']['size'] - PAGE, 'Overlapping or oversized load segment')
        image.extend(bytes(pos - len(image)))
        image.extend(raw[offset:offset + size])
        end = pos + memory
    require(image == binary, 'ELF/BIN mismatch')
    require(target.upper().encode() in binary, 'Unexpected BSP identifier')
    prefix = os.environ.get('RTT_CC_PREFIX') or 'riscv64-unknown-elf-'
    nm = Path(os.environ.get('RTT_EXEC_PATH', '')) / (prefix + 'nm')
    symbols = subprocess.check_output([str(nm), elf], text=True)
    syms = {cols[2]: int(cols[0], 16) for line in symbols.splitlines()
            if len(cols := line.split()) == 3 and cols[2] in ('__heap_start', '__heap_end')}
    require(syms.get('__heap_end') == BASE + limit and
            BASE + end <= syms.get('__heap_start', 0) < syms['__heap_end'],
            f'Expected {target} {limit >> 20} MiB RAM layout')
    return binary


def fit(binary, epoch, target=D133):
    """Emit the SDK external-data FIT layout, including both offset and position."""
    require(0 < len(binary) <= PROFILES[target].layout['os']['size'] - PAGE, 'FIT exceeds OS partition')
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


def verify_fit(data, expected=None, target=D133):
    require(PAGE < len(data) <= PROFILES[target].layout['os']['size'], 'Bad RT-Thread FIT size')
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'os.itb'
        path.write_bytes(data)
        epoch = int(fdtget(path, '/', 'timestamp', 'u'))
        size = int(fdtget(path, '/images/seg0', 'data-size', 'u'))
        binary = data[PAGE:PAGE + size]
        require(expected is None or binary == expected, 'Wrong RT-Thread payload')
        require(data == fit(binary, epoch, target), 'Invalid RT-Thread FIT header, data or padding')
        report = inspect_fit(path, require_hashes=True)
        require(report['images'][0]['sha256'] == hashlib.sha256(binary).hexdigest(),
                'FIT extraction mismatch')
        return dict(report, timestamp=epoch, load=hex(BASE), entry=hex(BASE), bytes=len(binary))
