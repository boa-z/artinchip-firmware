# SPDX-License-Identifier: MIT
"""Assemble and check ArtInChip SPI NAND images without flashing hardware."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from .bundle import artifacts, check_plan, publish, validate
from .formats import parse_aiburn, require
from .profiles import PROFILES
from .registry import ACTIVE_SYSTEMS, D133, LINUX, RTTHREAD, TARGETS


def run(args):
    if args.command == 'targets':
        print(' '.join(t for t, c in TARGETS.items() if not args.os or args.os == c['os']))
        return
    if args.command == 'inspect':
        media, parts = parse_aiburn(args.image.read_bytes())
        print(json.dumps(dict(media=media, components=[part.record() for part in parts]), indent=2))
        return

    target = args.target
    profile = PROFILES[target]
    if args.command == 'extract':
        _, parts = profile.verify(args.image.read_bytes())
        args.out.mkdir(parents=True, exist_ok=False)
        for part in parts:
            if part.name != 'image.info':
                (args.out / part.name).write_bytes(part.payload)
    elif args.command == 'rtthread':
        from . import rtthread

        binary = rtthread.read_bsp(args.bsp, target)
        epoch = int(os.environ.get('SOURCE_DATE_EPOCH', '1767225600'))
        inputs = rtthread.resources(args.sdk, target)
        files = rtthread.boot_files(inputs, target)
        files['image.target.os'] = rtthread.fit(binary, epoch, target)
        publish(target, files, args.out, binary)
    elif args.command == 'assemble':
        inputs = {name for name, *_ in profile.entries if name != 'image.info'}
        actual = {p.name for p in args.components.glob('image.*')}
        require(actual == inputs, f'Expected component set differs by {sorted(actual ^ inputs)}')
        publish(target, {n: (args.components / n).read_bytes() for n in inputs}, args.out)
    else:
        require(not args.bsp or target in RTTHREAD, '--bsp requires an RT-Thread target')
        binary = None
        if args.bsp:
            from . import rtthread

            binary = rtthread.read_bsp(args.bsp, target)
        folder = args.image.is_dir()
        image = args.image / (target + '.img') if folder else args.image
        data = image.read_bytes()
        report, parts = validate(target, data, binary)
        if folder:
            for name, expected in artifacts(target, data, report, parts).items():
                if name != image.name:
                    require((image.parent / name).read_bytes() == expected, f'Artifact mismatch: {name}')
        if args.plan:
            report['plan_selected'] = check_plan(image, parts)
        print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    targets = commands.add_parser('targets', help='List registered firmware targets')
    targets.add_argument('--os', choices=ACTIVE_SYSTEMS)
    show = commands.add_parser('inspect', help='List CRC-checked components without board checks')
    show.add_argument('image', type=Path)
    if RTTHREAD:
        rt = commands.add_parser('rtthread', help='Package a native RT-Thread BSP build')
        rt.add_argument('target', nargs='?', choices=RTTHREAD, default=D133)
        rt.add_argument('--bsp', type=Path, required=True, help='Directory with rtthread.elf and rtthread.bin')
        rt.add_argument('--sdk', type=Path, help='Offline Luban-Lite source tree at the locked revision')
        rt.add_argument('--out', type=Path, required=True, help='Dedicated artifact directory')
    if LINUX:
        extract = commands.add_parser('extract', help='Extract a verified Linux image into a new directory')
        extract.add_argument('target', choices=LINUX)
        extract.add_argument('image', type=Path)
        extract.add_argument('--out', type=Path, required=True)
        linux = commands.add_parser('assemble', help='Package prepared Linux components')
        linux.add_argument('target', choices=LINUX)
        linux.add_argument('--components', type=Path, required=True, help='Files named by AIC.FW component')
        linux.add_argument('--out', type=Path, required=True, help='Dedicated artifact directory')
    check = commands.add_parser('verify', help='Verify one image or a complete artifact directory')
    check.add_argument('target', choices=PROFILES)
    check.add_argument('image', type=Path)
    check.add_argument('--bsp', type=Path, help='Compare the embedded RT-Thread payload with this BSP build')
    check.add_argument('--plan', action='store_true', help='Also check the offline artinchip-flash plan')
    try:
        run(parser.parse_args())
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
