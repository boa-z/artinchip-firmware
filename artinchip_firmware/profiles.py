# SPDX-License-Identifier: MIT
"""Ordered full-image profiles derived from artinchip-linux and Luban-Lite."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from .formats import encode_aiburn, parse_aiburn, partition_map, require

LOCK = json.loads(Path(__file__).with_name('inputs.lock.json').read_text())
INFO = ('image.info', '', 0xffffffff, 'required', 'info.bin')
D133 = 'd133cbs-qfn88-v1-2'
D213_RT = 'd213ecv-demo-v4-0'
RTTHREAD = (D133, D213_RT)
D213 = 'd213ecv-demo128-nand'
D33X = 'd33x-demo-nand'


def nand(parts):
    """Partition sizes in KiB, in physical order on 128 MiB SPI NAND."""
    return partition_map({'size': 128 << 20, 'eraseblock_size': 128 << 10,
                          'partitions': [{'name': k, 'size': v << 10} for k, v in parts.items()]})


@dataclass(frozen=True)
class Profile:
    platform: str
    product: str
    layout: dict
    entries: tuple
    stock: dict
    extended: bool = False

    def encode(self, payloads, version='1.0.0'):
        return encode_aiburn(payloads, version, self.entries, platform=self.platform,
                             product=self.product, media='spi-nand', page=2, block=128,
                             layout=self.layout, extended=self.extended)

    def verify(self, data):
        media, parts = parse_aiburn(data)
        require(media == 'spi-nand', 'Expected SPI NAND')
        files = {p.name: p.payload for p in parts if p.name != 'image.info'}
        version = data[136:200].rstrip(b'\0').decode('ascii')
        # Compare all fields, component order, offsets and padding, including extended META.
        require(self.encode(files, version) == data, 'Unexpected board metadata or layout')
        for name, expected in self.stock.items():
            require(hashlib.sha256(files[name]).hexdigest() == expected, f'Stock mismatch: {name}')
        return version, parts


def linux_entries(ram, targets, files):
    for name, address in ram.items():
        attrs = 'required;run' if name in ('ddr', 'spl') else 'required'
        yield 'image.updater.' + name, '', address, attrs, files.get(name, name + '.bin')
    yield INFO
    for name in targets:
        if name == 'rootfs':
            part, attrs, filename = 'ubiroot:rootfs', 'ubi;required', 'rootfs_page_2k_block_128k.ubifs'
        else:
            part = 'env;env_r' if name == 'env' else name
            attrs, filename = 'mtd;required', files.get(name, f'target-{name}.bin')
        yield 'image.target.' + name, part, 0xffffffff, attrs, filename


def rtthread_entries(platform, ram, init_addr, spl_addr):
    yield f'image.updater.{ram}', '', init_addr, 'required;run', f'usbupg-{ram}-init.aic'
    yield 'image.updater.spl', '', spl_addr, 'required;run', 'bootloader.aic'
    yield INFO
    for name, filename in [('spl', 'bootloader.aic'), ('env', 'env.bin'),
                           ('env_r', 'env.bin'), ('os', f'{platform}_os.itb')]:
        attrs = 'mtd;optional' if name in ('env', 'env_r') else 'mtd;required'
        yield 'image.target.' + name, name, 0xffffffff, attrs, filename


PROFILES = {
    D213: Profile(
        'd211', 'demo128_nand',
        nand(dict(spl=1024, uboot=1024, userid=256, bbt=256, env=256, env_r=256, falcon=256,
                  logo=768, kernel=12288, recovery=16384, ubiroot=65536, ubisystem=32768)),
        tuple(linux_entries(dict(ddr=0x103000, env=0x41000000, uboot=0x41100000,
                                 logo=0x42400000, spl=0x40000000),
                            ('rootfs', 'kernel', 'spl', 'uboot', 'env', 'logo', 'falcon'), {})),
        LOCK['d213']),
    D33X: Profile(
        'd33x', 'demo_nand',
        nand(dict(spl=512, uboot=1536, userid=256, bbt=256, env=256, env_r=256, falcon=256,
                  logo=768, kernel=32768, recovery=16384, ubiroot=65536, ubisystem=12288)),
        tuple(linux_entries(dict(ddr=0x30044000, env=0x41000000, uboot=0x41800000,
                                 logo=0x42400000, spl=0x40060000),
                            ('spl', 'uboot', 'env', 'logo', 'kernel', 'recovery', 'rootfs'),
                            dict(ddr='usbupg-ddr-init.aic', spl='u-boot-spl-dtb.aic', env='env.bin',
                                 uboot='u-boot.itb', logo='logo.itb', kernel='kernel.itb',
                                 recovery='recovery.itb'))),
        LOCK['d33x']),
    D133: Profile(
        'd13x', 'demo88-nand',
        nand(dict(spl=1024, env=256, env_r=256, os=4096, os_r=4096, rodata=14336,
                  rodata_r=14336, data=40960, data_r=40960, refresh=1024, unused=9728)),
        tuple(rtthread_entries('d13x', 'psram', 0x30044000, 0x40100000)),
        LOCK['d133'], extended=True),
    D213_RT: Profile(
        'd21x', 'demo128_nand',
        nand(dict(spl=1024, env=256, env_r=256, os=4096, os_r=4096, rodata=12288,
                  rodata_r=12288, data=40960, data_r=40960, refresh=1024, unused=13824)),
        tuple(rtthread_entries('d21x', 'ddr', 0x103000, 0x41000000)),
        LOCK['d213_rt'], extended=True),
}
