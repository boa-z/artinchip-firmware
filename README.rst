ArtInChip firmware
==================

Choose one complete **.img** for your board and operating system. Use it
directly in AiBurn. The table links to pinned downloads. Browse newer
`RT-Thread releases <https://github.com/boa-z/artinchip-firmware/releases?q=rtthread-build->`_
or `Linux releases <https://github.com/boa-z/artinchip-firmware/releases?q=linux-build->`_.
Use the manifest and ``SHA256SUMS`` from the same tag as the image.
All boards below require 128 MiB SPI NAND with 2 KiB pages and 128 KiB
erase blocks. Back up the board before flashing.

.. begin-downloads

.. list-table::
   :header-rows: 1

   * - Board
     - Memory
     - RT-Thread
     - Linux
   * - D133CBS-QFN88-V1-2
     - D133CCS · 16 MiB SiP PSRAM
     - `D13x RT-Thread IMG <https://github.com/boa-z/artinchip-firmware/releases/download/firmware-build-4-1/d133cbs-qfn88-v1-2.img>`_
     - —
   * - D213ECV-DEMO-V4-0
     - D213ECV · 128 MiB DDR3
     - `D21x RT-Thread IMG <https://github.com/boa-z/artinchip-firmware/releases/download/firmware-build-4-1/d213ecv-demo-v4-0.img>`_
     - `D21x Linux IMG <https://github.com/boa-z/artinchip-firmware/releases/download/firmware-build-4-1/d213ecv-demo128-nand.img>`_
   * - D33x Demo NAND
     - D33x · 256 MiB DDR3
     - —
     - `D33x Linux IMG <https://github.com/boa-z/artinchip-firmware/releases/download/firmware-build-4-1/d33x-demo-nand.img>`_

.. end-downloads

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

For `D213ECV <https://github.com/boa-z/rt-thread/tree/d194ab7798a67a42f2c621849d379043ff0d5c98/bsp/artinchip/d213ecv-demo-v4-0>`_
use the native RV64GC/LP64D BSP in boa-z/rt-thread at ``d194ab7798``.
Build from this project with a sibling RT-Thread checkout.

.. code-block:: sh

   export TARGET=d213ecv-demo-v4-0
   export BSP="$PWD/../rt-thread/bsp/artinchip/$TARGET"
   make build

For `D133CCS <https://github.com/boa-z/rt-thread/tree/f5b9fe3eaa23331d1781a38b19f2926995c96372/bsp/artinchip/d133cbs-qfn88-v1-2>`_
use the RV32IMAFDC/ILP32D BSP at ``f5b9fe3eaa``. Set
``TARGET=d133cbs-qfn88-v1-2`` and repeat the steps including the BSP
assignment. D133 remains the default when TARGET is unset.

The first build downloads four SDK files for D133 or three for D213 and checks their SHA-256
digests against ``artinchip_firmware/rtthread.lock.json``. Subsequent builds
reuse the cache. For offline builds set ``SDK`` to the locked
`Luban-Lite tree <https://github.com/boa-z/luban-lite/tree/90a740fe9c1b663ea52ec3f7e1af35acde200aea>`_.
The package includes the unchanged D21x pre-boot program (PBP) and
verifies its digest before use. D213 no longer needs a separate BOOT tree.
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

Board registry
--------------

Run ``aicfw targets`` or filter with ``--os rtthread`` or ``--os linux``.
Each ``artinchip_firmware/boards/<family>/<board>/board.json`` describes
one physical board. Its ``rtthread.json`` and ``linux.json`` files each
declare a distinct firmware target. The D213 board uses the legacy
``d211`` Linux container identifier but belongs to the D21x build family.

To add a target, declare its ordered partitions, component inputs, boot
settings and flashing warning alongside the hardware definition. Preserve
the order of partitions and Linux updaters when editing JSON. Pin the
source revision and inputs in ``rtthread.lock.json`` or ``linux.lock.json``.
Set the corresponding tag in ``downloads.json`` to promote a direct link. Run
``python3 -m artinchip_firmware.release readme`` to refresh the table,
then ``make check``. Inspect the resulting jobs with
``python3 -m artinchip_firmware.release matrix all``.

Build and release checks
------------------------

The `Actions matrix <.github/workflows/ci.yml>`_ covers RT-Thread on
D13x and D21x and Linux on D21x and D33x. All four jobs check the
offline artinchip-flash plan. The RT-Thread jobs build with GCC 10.2.0,
repeat packaging and reproduce complete Luban-Lite reference images.
The reference input for ``mk_image.py -d . -b`` is 4096 bytes of repeated
``firmware`` text with FIT timestamp 1798736113 for D133 and 1798737280
for D213. Both RT-Thread targets cold boot from disposable NAND in QEMU.
CI checks the FIT CRC, board banner, configured devices and available
heap at the MSH prompt. The D133 job adjusts the Demo88 emulator to
16 MiB PSRAM and runs the original PBP. The D213 model provides
initialized DDR. USB flashing and memory training need board tests.

The `Linux build matrix <https://github.com/boa-z/artinchip-linux/actions/workflows/ci.yml>`_
builds the two Linux systems from source. This workflow downloads their
locked release images, checks SHA-256, extracts and repacks the components
and requires identical bytes. Update the producer commit, release tag,
image and upstream manifest digests together when promoting a Linux build.

Independent releases
--------------------

Each OS has a separate input lock, hardware verification history, build
matrix, artifact directory and release tag. Set ``AICFW_OS=linux`` or
``AICFW_OS=rtthread`` to load only that system's profiles and lock.
Leave it unset to work with both. D213 shares a hardware description
across systems. Partition maps and boot checks belong to each target.

On main, a change confined to one OS rebuilds and publishes that OS.
Shared changes start both workflows independently. Each workflow requires
the complete set of targets for its own OS. A failing Linux build does
not block RT-Thread and vice versa. The cross-OS test job runs separately.
Release tags use ``rtthread-build-<run>-<attempt>`` or
``linux-build-<run>-<attempt>``. The repository-wide Latest link remains
on the previous combined release.

Each workflow stages and verifies a complete directory before publishing.
The publish job downloads the draft, compares all bytes and checks that
main has no newer changes affecting this OS. ``release.json`` records source
revisions, image hashes and build checks. ``boards.json`` lists hardware
and partition maps in bytes. ``firmware.json`` links the images and hardware
reports from ``<os>.verification.json``. Reports apply only to a matching
target and digest. Selecting a stable image requires an explicit flag on
a passing hardware record. Without one, ``stable`` is null.

Manual runs default to verification only. Scopes ``rtthread``, ``linux``
and ``all`` stage each selected OS separately and can publish from main
with ``publish=true``. Family and individual target scopes only build and
check images. Actions retains artifacts for seven days. Pull requests
only run checks.

.. code-block:: sh

   gh workflow run ci.yml -f scope=rtthread -f publish=false
   gh workflow run ci.yml -f scope=linux -f publish=false
   gh workflow run ci.yml -f scope=d21x -f publish=false
   gh workflow run ci.yml --ref main -f scope=rtthread -f publish=true

To stage one OS locally, put its checked bundles in separate target
directories under a common root. Each needs the ``checks.json`` produced
by ``release check-build``. Linux also needs the original upstream manifests.

.. code-block:: sh

   AICFW_OS=linux python3 -m artinchip_firmware.release stage linux-release linux-test "$(git rev-parse HEAD)" --os linux --root artifacts/linux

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
`the board profiles <artinchip_firmware/boards>`_. Python producers can use
``PROFILES[target].encode(payloads)`` for the binary format or
``artinchip_firmware.bundle.publish(target, payloads, out)`` for the
validated artifact set. Run ``make check`` for the offline host tests.

Licensing
---------

The host code is MIT licensed. The build reads separately licensed
ArtInChip inputs. The packaged D21x PBP retains its upstream license.
See `NOTICE <NOTICE>`_ for its source and redistribution notices.
