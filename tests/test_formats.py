# SPDX-License-Identifier: MIT
import hashlib
import struct
import unittest
from dataclasses import replace

from artinchip_firmware import parse_aiburn, partition_map
from artinchip_firmware.profiles import D133, D213, D33X, PROFILES


def payloads(profile):
    return {name: name.encode() for name, *_ in profile.entries if name != 'image.info'}


class Formats(unittest.TestCase):
    def test_linux_encoders(self):
        # artinchip-linux 64df077, records() component names as the payloads.
        expected = {
            D213: 'b993df385111b1295ce1127770b731081be10c18bdb99b1d67f9835f775d3064',
            D33X: 'a57d50349d5b2be0cd7111d7c94c5e476d58aec7dd584e88367d8cd89c63b741',
        }
        for target, digest in expected.items():
            with self.subTest(target=target):
                board = PROFILES[target]
                data = board.encode(payloads(board))
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                self.assertEqual(len(parse_aiburn(data)[1]), 13)
                with self.assertRaisesRegex(ValueError, 'Stock mismatch'):
                    board.verify(data)

    def test_partition_order(self):
        self.assertEqual(PROFILES[D213].layout['recovery']['offset'], 0x1000000)
        self.assertEqual(PROFILES[D33X].layout['kernel']['size'], 32 << 20)
        self.assertEqual(PROFILES[D133].layout['os']['offset'], 0x180000)
        for sizes in ((3, 5), (4, 0), (4, 8)):
            with self.assertRaises(ValueError):
                partition_map(dict(size=8, eraseblock_size=4,
                                   partitions=[dict(name=str(i), size=n) for i, n in enumerate(sizes)]))

    def test_d133_extended_metadata(self):
        board = replace(PROFILES[D133], stock={})
        data = board.encode(payloads(board))
        _, parts = board.verify(data)
        self.assertEqual(len(parts), 7)
        self.assertEqual(parts[0].ram, 0x30044000)
        self.assertEqual(parts[1].ram, 0x40100000)
        self.assertEqual([p.partition for p in parts[3:]], ['spl', 'env', 'env_r', 'os'])
        os_meta = 2048 + 6 * 512
        self.assertEqual(struct.unpack_from('<II8s', data, os_meta + 104), (0x180000, 4 << 20, b'spi-nand'))
        for offset in (2048 + 148, os_meta + 104, os_meta + 152, len(data) - 1):
            damaged = bytearray(data)
            damaged[offset] ^= 1
            with self.assertRaisesRegex(ValueError, 'metadata'):
                board.verify(bytes(damaged))

    def test_invalid_components(self):
        board = PROFILES[D133]
        files = payloads(board)
        for case in (b'', bytes((4 << 20) + 1), None):
            if case is None:
                del files['image.target.os']
            else:
                files['image.target.os'] = case
            with self.assertRaises(ValueError):
                board.encode(files)

    def test_corrupt_image(self):
        board = PROFILES[D133]
        data = board.encode(payloads(board))
        for offset in (0, 332, 2048, 2048 + 136, 2048 + 144, 5632):
            damaged = bytearray(data)
            damaged[offset] ^= 1
            with self.assertRaises(ValueError):
                parse_aiburn(bytes(damaged))
        with self.assertRaises(ValueError):
            parse_aiburn(data[:-1])
        duplicate = bytearray(data)
        duplicate[2568:2632] = duplicate[2056:2120]
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            parse_aiburn(bytes(duplicate))
        overlap = bytearray(data)
        struct.pack_into('<I', overlap, 2560 + 136, 5632)
        with self.assertRaisesRegex(ValueError, 'Overlapping'):
            parse_aiburn(bytes(overlap))
