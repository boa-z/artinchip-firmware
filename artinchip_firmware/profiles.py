# SPDX-License-Identifier: MIT
"""Ordered full-image profiles derived from artinchip-linux and Luban-Lite."""
from dataclasses import dataclass
import hashlib

from .formats import encode_aiburn, parse_aiburn, partition_map, require
from .registry import BOARDS, D133, D213, D213_RT, D33X, LINUX, LOCKS, RTTHREAD, TARGETS

INFO = ('image.info', '', 0xffffffff, 'required', 'info.bin')


@dataclass(frozen=True)
class Profile:
    platform: str
    product: str
    layout: dict
    entries: tuple
    stock: dict
    extended: bool = False
    media: str = 'spi-nand'
    page: int = 2
    block: int = 128

    def encode(self, payloads, version='1.0.0'):
        return encode_aiburn(payloads, version, self.entries, platform=self.platform,
                             product=self.product, media=self.media, page=self.page, block=self.block,
                             layout=self.layout, extended=self.extended)

    def verify(self, data):
        media, parts = parse_aiburn(data)
        require(media == self.media, f'Expected {self.media}')
        files = {p.name: p.payload for p in parts if p.name != 'image.info'}
        version = data[136:200].rstrip(b'\0').decode('ascii')
        # Compare all fields, component order, offsets and padding, including extended META.
        require(self.encode(files, version) == data, 'Unexpected board metadata or layout')
        for name, expected in self.stock.items():
            require(hashlib.sha256(files[name]).hexdigest() == expected, f'Stock mismatch: {name}')
        return version, parts


def linux_entries(ram, targets, files, page=2, block=128):
    for name, address in ram.items():
        attrs = 'required;run' if name in ('ddr', 'spl') else 'required'
        yield 'image.updater.' + name, '', address, attrs, files.get(name, name + '.bin')
    yield INFO
    for name in targets:
        if name == 'rootfs':
            part, attrs = 'ubiroot:rootfs', 'ubi;required'
            filename = f'rootfs_page_{page}k_block_{block}k.ubifs'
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


def profile(config):
    storage = BOARDS[config['board']]['storage']
    layout = partition_map(dict(size=storage['size_mib'] << 20,
                                eraseblock_size=storage['block_kib'] << 10,
                                partitions=[dict(name=name, size=kib << 10)
                                            for name, kib in config['partitions_kib'].items()]))
    rt = config['os'] == 'rtthread'
    if rt:
        boot = config['boot']
        entries = rtthread_entries(config['platform'], boot['memory'],
                                   int(boot['init_addr'], 0), int(boot['spl_addr'], 0))
    else:
        ram = {name: int(address, 0) for name, address in config['updaters'].items()}
        entries = linux_entries(ram, config['targets'], config['files'],
                                storage['page_kib'], storage['block_kib'])
    entries = tuple(entries)
    names = {entry[0] for entry in entries}
    require(len(names) == len(entries), 'Duplicate image component')
    for name, partitions, address, *_ in entries:
        require(0 <= address <= 0xffffffff, f'Invalid load address: {name}')
        for region in partitions.split(';') if partitions else ():
            require(region.split(':')[0] in layout, f'Unknown partition for {name}: {region}')
    stock = LOCKS[config['os']].get(config['stock'])
    require(isinstance(stock, dict) and stock.keys() <= names - {'image.info'},
            f"Unknown stock component: {config['target']}")
    return Profile(config['platform'], config['product'], layout, entries, stock, rt,
                   storage['media'], storage['page_kib'], storage['block_kib'])


PROFILES = {target: profile(config) for target, config in TARGETS.items()}
