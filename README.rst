ArtInChip firmware
==================

Choose one complete **.img** for your board and operating system. Use it
directly in AiBurn. Download the matching manifest and ``SHA256SUMS`` from
the `latest release <https://github.com/boa-z/artinchip-firmware/releases/latest>`_.
All boards below require 128 MiB SPI NAND with 2 KiB pages and 128 KiB
erase blocks. Back up the board before flashing.

.. list-table::
   :header-rows: 1

   * - Board
     - RAM
     - RT-Thread
     - Linux
   * - D213ECV-DEMO-V4-0
     - 128 MiB DDR3
     - `D21x RT-Thread IMG <https://github.com/boa-z/artinchip-firmware/releases/latest/download/d213ecv-demo-v4-0.img>`_
     - `D213 Linux IMG <https://github.com/boa-z/artinchip-firmware/releases/latest/download/d213ecv-demo128-nand.img>`_
   * - D133CBS-QFN88-V1-2
     - D133CCS with 16 MiB SiP PSRAM
     - `D13x RT-Thread IMG <https://github.com/boa-z/artinchip-firmware/releases/latest/download/d133cbs-qfn88-v1-2.img>`_
     - —
   * - D33x Demo NAND
     - 256 MiB DDR3
     - —
     - `D33x Linux IMG <https://github.com/boa-z/artinchip-firmware/releases/latest/download/d33x-demo-nand.img>`_

* **D213** uses different partition layouts for Linux and RT-Thread. Flash
  the full image when switching systems. RT-Thread writes tinySPL, boot
  environment and primary OS. Linux uses the Falcon layout and preserves
  recovery. After flashing, restore NAND boot and power cycle. UART0 is
  115200 8N1. RT-Thread should print ``D213ECV-DEMO-V4-0`` and ``msh >``.
* **D133** requires the 16 MiB D133CCS chip even though the PCB is marked
  D133CBS. The `board-tested D133 build 3.1 <https://github.com/boa-z/artinchip-firmware/releases/download/d133-build-3-1/d133cbs-qfn88-v1-2.img>`_
  has SHA-256 ``39f17081e6380565aa2bd9494969a28232a622796c0396c4a3aa0c049a5d2c1b``.
  This confirmation applies only to those bytes.
* **D33x** also overwrites recovery. Use the Demo NAND image only on the
  matching board.

Check a single download on Linux with
``sha256sum --ignore-missing -c SHA256SUMS``. Confirm the selected file
reports OK. The separate ITB files are for inspection. No packaging or
verification command writes to a device.

Build native RT-Thread images
-----------------------------

Use Python 3.11 or later, Make, curl, dtc, fdtget and dumpimage. On Ubuntu
install the host tools with the following command.

.. code-block:: sh

   sudo apt-get install make curl device-tree-compiler u-boot-tools

Use SCons, kconfiglib and a bare-metal RISC-V GCC with Newlib. Set
``RTT_EXEC_PATH`` to the toolchain bin directory. The prefix defaults to
``riscv64-unknown-elf-`` and can be set with ``RTT_CC_PREFIX``.

For `D213ECV <https://github.com/boa-z/rt-thread/tree/092583c22c72ec07111883bd013c28d8e60d572f/bsp/artinchip/d213ecv-demo-v4-0>`_
use the native RV64GC/LP64D BSP in boa-z/rt-thread at ``092583c22c``.
Build from this project with a sibling RT-Thread checkout.

.. code-block:: sh

   export TARGET=d213ecv-demo-v4-0
   export BSP="$PWD/../rt-thread/bsp/artinchip/$TARGET"
   make build

For `D133CCS <https://github.com/boa-z/rt-thread/tree/092583c22c72ec07111883bd013c28d8e60d572f/bsp/artinchip/d133cbs-qfn88-v1-2>`_
use the RV32IMAFDC/ILP32D BSP at ``092583c22c``. Set
``TARGET=d133cbs-qfn88-v1-2`` and repeat the steps including the BSP
assignment. D133 remains the default when TARGET is unset.

The first build downloads four data files and checks their SHA-256
digests against ``artinchip_firmware/inputs.lock.json``. Subsequent builds
reuse the cache. For offline builds set ``SDK`` to the locked
`Luban-Lite tree <https://github.com/boa-z/luban-lite/tree/90a740fe9c1b663ea52ec3f7e1af35acde200aea>`_.
D213 also needs ``BOOT`` pointing to the
`archived D213 resource tree <https://github.com/boa-z/d213-rtthread-firmware/tree/d80ba9a8bc53def3c0687d18097e080dd048260f>`_.
Only the unchanged D21x pre-boot program (PBP) comes from that tree.
The application, drivers and kernel all come from the native RT-Thread BSP.
The packager does not execute SDK scripts.

D213 uses the 30,000-byte PBP with the demo128-nand SDK 1.3.3 tinySPL,
DDR parameters and environment. The resulting 410,640-byte loader fits
the NAND updater's 202-entry page table including its own page. Using
the larger 1.3.3 PBP with this tinySPL would require 203 entries.
The loader runs at 0x47b80100 in the reserved top 8 MiB of DDR.
The packager checks the 120 MiB application limit, ELF64 load segments,
zero-filled alignment gaps and exact BIN bytes. D133 requires one ELF32
load segment and a 16 MiB heap limit. Both images use a single FIT segment
at 0x40000000 with CRC32 and MD5 in a 4 MiB OS partition at 0x180000.
The optional rodata and data filesystems are omitted.

The directory ``artifacts/<target>/`` contains the complete AiBurn image,
a JSON manifest, the OS FIT and ``SHA256SUMS``. Set ``OUT`` to change it.
The FIT timestamp uses SOURCE_DATE_EPOCH (default 1767225600).
RT-Thread itself can embed a new compilation time in the BIN.

Build and release checks
------------------------

The `Actions matrix <.github/workflows/ci.yml>`_ covers RT-Thread on
D13x and D21x and Linux on D21x and D33x. All four jobs check the
offline artinchip-flash plan. The RT-Thread jobs build with GCC 10.2.0,
repeat packaging and reproduce complete Luban-Lite reference images.
The reference input for ``mk_image.py -d . -b`` is 4096 bytes of repeated
``firmware`` text with FIT timestamp 1798736113 for D133 and 1798737280
for D213. Both RT-Thread targets boot from disposable W25N01GV NAND
in QEMU. CI checks the FIT CRC, board banner, default devices and the
MSH heap report. The D133 job adjusts only the pinned emulator's Demo88
PSRAM size to 16 MiB for the installed D133CCS and runs the original PBP.
The D213 model supplies initialized DDR. Physical USB flashing, electrical
timing and real memory training still need board tests.

The `Linux build matrix <https://github.com/boa-z/artinchip-linux/actions/workflows/ci.yml>`_
builds the two Linux systems from source. This workflow downloads their
locked release images, checks SHA-256, extracts and repacks the components
and requires identical bytes. Update the producer commit, release tag and
both image digests together in the input lock when promoting a Linux build.

Successful pushes to main publish one versioned release after the whole
matrix passes. The release job revalidates every bundle, uploads a draft,
downloads and compares each asset, then promotes the draft to Latest if
main still points to the tested commit. The combined SHA256SUMS covers
the images, manifests, FITs, notices and release.json. The index records
the packaging commit, source revisions, Linux release and per-board hashes.

Manual runs accept scope values ``all``, ``rtthread``, ``linux``, ``d13x``,
``d21x`` and ``d33x``. Only ``all`` on main with publication enabled can
publish a manual release. Other manual builds retain their Actions artifacts
for seven days. Pull requests only run checks.

.. code-block:: sh

   gh workflow run ci.yml -f scope=rtthread -f publish=false
   gh workflow run ci.yml -f scope=d21x -f publish=false
   gh workflow run ci.yml --ref main -f scope=all -f publish=true

Use the CLI in a downstream build
---------------------------------

Run ``python3 -m artinchip_firmware`` in this checkout or install the project
with ``pip install .`` in a virtual environment to use ``aicfw`` from any
directory. The package has no Python runtime dependencies outside the
standard library.

.. code-block:: sh

   aicfw rtthread "$TARGET" --bsp "$BSP" --out out/rtthread
   aicfw verify "$TARGET" out/rtthread --bsp "$BSP"
   aicfw inspect "out/rtthread/$TARGET.img"

Verify a directory to check the manifest, FIT and checksums together.
Verify an image file to check the container and the selected profile.
Pass ``--bsp`` for an independent comparison with the local ELF and BIN.
With artinchip-flash installed, ``--plan`` checks its offline component
selection and CRCs. Both RT-Thread environment entries are optional.
Checksums detect changes. They do not authenticate firmware or establish
that the board boots.

Linux integration
-----------------

In artinchip-linux the D213 nightly builder assembles Buildroot UBIFS,
kernel and boot FITs, NAND boot code and the stock USB inputs. D33x builds
its SPL and FITs and combines them with pinned factory components.
Keep the compiler, kernel, rootfs, boot policy and QEMU tests in the
producer. At the packaging boundary, supply a directory with one file
per component named ``image.updater.*`` or ``image.target.*``.
The packager creates ``image.info`` and checks stock digests, ordering,
addresses, flags, partition bounds, CRCs and padding. Linux payload
semantics remain the responsibility of the Linux build.

To reproduce a full 1.0.0 image from an existing Linux build, run

.. code-block:: sh

   target=d213ecv-demo128-nand
   aicfw extract "$target" existing.img --out inputs
   aicfw assemble "$target" --components inputs --out out/linux
   aicfw verify "$target" out/linux
   cmp existing.img "out/linux/$target.img"

Use ``d33x-demo-nand`` for D33x. The exact component lists are in
`profiles.py <artinchip_firmware/profiles.py>`_. Python producers can use
``PROFILES[target].encode(payloads)`` for the binary format or
``artinchip_firmware.bundle.publish(target, payloads, out)`` for the
validated artifact set. Run ``make check`` for the offline host tests.

Licensing
---------

The host code is MIT licensed. The build reads separately licensed
ArtInChip inputs. No boot binaries, SDK, toolchain or operating system
are distributed in this source tree. See `NOTICE <NOTICE>`_.
