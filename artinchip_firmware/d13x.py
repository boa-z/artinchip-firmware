# SPDX-License-Identifier: MIT
"""Compatibility imports for existing D133 packagers."""
from .rtthread import (BASE, OS_LIMIT, PAGE, SPL_BASE, boot_block, boot_files,
                       environment, fit, mtd, private_data, read_bsp, resources, verify_fit)
from .profiles import D133, PROFILES

BOARD = PROFILES[D133]
SPL_ENTRY = SPL_BASE + 256
__all__ = ['BASE', 'BOARD', 'OS_LIMIT', 'PAGE', 'SPL_BASE', 'SPL_ENTRY',
           'boot_block', 'boot_files', 'environment', 'fit', 'mtd', 'private_data',
           'read_bsp', 'resources', 'verify_fit']
