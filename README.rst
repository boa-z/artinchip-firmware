ArtInChip firmware
==================

`Download the latest D133 AiBurn image <https://github.com/boa-z/artinchip-firmware/releases/latest/download/d133cbs-qfn88-v1-2.img>`_
or open the `release with checksums <https://github.com/boa-z/artinchip-firmware/releases/latest>`_.
Use the **.img** directly in AiBurn. Flashing replaces the bootloader,
environment and RT-Thread firmware. Check the chip marking first.
This development image requires **D133CCS with 16 MiB PSRAM** and has
only been verified offline.

Build and check SPI NAND images for ArtInChip boards. The Python package
extracts the AIC.FW container, FIT checks and artifact workflow from
`artinchip-linux <https://github.com/boa-z/artinchip-linux/tree/64df077e9ddac8518f64514c7dc1532dfcbe9b9b>`_.
A native RT-Thread build can now use the same packaging step.

* **D133CBS-QFN88-V1-2** packages a native RT-Thread ELF and BIN for the
  **D133CCS with 16 MiB SiP PSRAM**. An 8 MiB D133CBS cannot use this heap.
* **D213ECV Demo128 NAND** assembles the Linux Falcon profile with five
  stock USB components and seven NAND targets. It preserves recovery.
* **D33x Demo NAND** assembles the Linux profile with the factory RAM
  updater, environment, logo and recovery. Recovery is a write target here.

All three profiles use 128 MiB SPI NAND with 2 KiB pages and 128 KiB erase
blocks. Verification runs offline. No command writes to a device.

Build the D133 image
--------------------

Use Python 3.11 or later, Make, curl, dtc, fdtget and dumpimage. On Ubuntu
install the host tools with the following command.

.. code-block:: sh

   sudo apt-get install make curl device-tree-compiler u-boot-tools

Use the `RT-Thread BSP <https://github.com/boa-z/rt-thread/tree/f5b9fe3eaa23331d1781a38b19f2926995c96372/bsp/artinchip/d133cbs-qfn88-v1-2>`_
with SCons, kconfiglib and a bare-metal GCC with RV32IMAFDC/ILP32D Newlib.
Set RTT_EXEC_PATH to the toolchain bin directory. The tool prefix defaults
to riscv64-unknown-elf- and can be set with RTT_CC_PREFIX.

.. code-block:: sh

   export BSP="$PWD/../rt-thread/bsp/artinchip/d133cbs-qfn88-v1-2"
   (cd "$BSP" && scons --pyconfig-silent && scons -j4)
   make image
   make verify

The first build downloads four data files from the pinned
`Luban-Lite revision <https://github.com/boa-z/luban-lite/tree/90a740fe9c1b663ea52ec3f7e1af35acde200aea>`_
and checks their SHA-256 digests against ``artinchip_firmware/inputs.lock.json``.
Later builds reuse the cache. To use a local SDK checkout offline, run
``make image SDK=/path/to/luban-lite``. The build reads the PBP, tinySPL,
PSRAM configuration and environment without running SDK scripts.

The ELF must have one load segment at 0x40000000 with the same bytes as
the BIN. The packager checks the heap limit, generates the PBP private
data and redundant environments, then builds an external-data FIT with
CRC32 and MD5 for tinySPL. The FIT must fit in the 4 MiB OS partition at
0x180000. The optional rodata and data filesystems are omitted.

The output directory ``artifacts/d133cbs-qfn88-v1-2/`` contains the complete
AiBurn image, a JSON manifest, ``d13x_os.itb`` and ``SHA256SUMS``. Set
``OUT`` to use a different directory. With the same input bytes the FIT
timestamp is reproducible via SOURCE_DATE_EPOCH (default 1767225600).
RT-Thread itself can embed a new compilation time in the BIN.

The `CI workflow <.github/workflows/ci.yml>`_ tests the formats and builds
the pinned D133 BSP using GCC 10.2.0. It packages the same build twice
and compares all output digests. A separate check reproduces the reference
image from Luban-Lite's ``mk_image.py -d . -b`` with the same single-segment
ITS, 4096 bytes of repeated ``firmware`` text and FIT timestamp 1798736113.
The reference loader uses load address 0x40400000 and entry 0x40400100.
These follow the demo88-nand bootloader's 8 MiB link window, 0x380000
heap and 0x7ff00 text budget. The RT-Thread payload owns the full 16 MiB
after handoff.

Successful pushes to main publish the checked files to GitHub Releases.
The publish job downloads the assets again and compares each file with
the tested bundle. Each release has its own tag. Manual runs on main
can disable publication and retain just the Actions artifact for seven
days. Pull requests only run checks.

Use the CLI in a downstream build
---------------------------------

Run ``python3 -m artinchip_firmware`` in this checkout or install the project
with ``pip install .`` in a virtual environment to use ``aicfw`` from any
directory. The package has no Python runtime dependencies outside the
standard library.

.. code-block:: sh

   aicfw rtthread --bsp "$BSP" --out out/d133
   aicfw verify d133cbs-qfn88-v1-2 out/d133 --bsp "$BSP"
   aicfw inspect out/d133/d133cbs-qfn88-v1-2.img

Verify a directory to check the manifest, FIT and checksums together.
Verify an image file to check the container and the selected profile.
Pass ``--bsp`` for an independent comparison with the local ELF and BIN.
With artinchip-flash installed, ``--plan`` checks its offline component
selection and CRCs. The two D133 environment entries are optional.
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
