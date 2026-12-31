# SPDX-License-Identifier: MIT
PYTHON ?= python3
TARGET ?= d133cbs-qfn88-v1-2
OUT ?= artifacts/$(TARGET)
.PHONY: check image verify

check:
	$(PYTHON) -m unittest discover -s tests -v

image:
ifeq ($(TARGET),d133cbs-qfn88-v1-2)
	@test -n "$(BSP)" || { echo "Set BSP to the compiled D133 BSP directory"; exit 2; }
	$(PYTHON) -m artinchip_firmware rtthread --bsp "$(BSP)" $(if $(SDK),--sdk "$(SDK)") --out "$(OUT)"
else
	@test -n "$(COMPONENTS)" || { echo "Set COMPONENTS to the Linux component directory"; exit 2; }
	$(PYTHON) -m artinchip_firmware assemble "$(TARGET)" --components "$(COMPONENTS)" --out "$(OUT)"
endif

verify:
	$(PYTHON) -m artinchip_firmware verify "$(TARGET)" "$(OUT)" $(if $(BSP),--bsp "$(BSP)") $(if $(filter 1,$(PLAN)),--plan)
