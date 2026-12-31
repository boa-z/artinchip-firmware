# SPDX-License-Identifier: MIT
PYTHON ?= python3
TARGET ?= d133cbs-qfn88-v1-2
OUT ?= artifacts/$(TARGET)
JOBS ?= 4
RT_TARGETS := d133cbs-qfn88-v1-2 d213ecv-demo-v4-0
.PHONY: check build image verify

check:
	$(PYTHON) -m unittest discover -s tests -v

build:
	@test -n "$(BSP)" && test "$(notdir $(abspath $(BSP)))" = "$(TARGET)" || { echo "Set BSP to the RT-Thread directory for $(TARGET)"; exit 2; }
	@test -n "$(filter $(RT_TARGETS),$(TARGET))" || { echo "Expected an RT-Thread target"; exit 2; }
	cd "$(BSP)" && scons --pyconfig-silent && scons -j$(JOBS)
	$(MAKE) image verify

image:
ifneq ($(filter $(RT_TARGETS),$(TARGET)),)
	@test -n "$(BSP)" || { echo "Set BSP to the compiled RT-Thread BSP directory"; exit 2; }
	$(PYTHON) -m artinchip_firmware rtthread "$(TARGET)" --bsp "$(BSP)" $(if $(SDK),--sdk "$(SDK)") $(if $(BOOT),--boot "$(BOOT)") --out "$(OUT)"
else
	@test -n "$(COMPONENTS)" || { echo "Set COMPONENTS to the Linux component directory"; exit 2; }
	$(PYTHON) -m artinchip_firmware assemble "$(TARGET)" --components "$(COMPONENTS)" --out "$(OUT)"
endif

verify:
	$(PYTHON) -m artinchip_firmware verify "$(TARGET)" "$(OUT)" $(if $(BSP),--bsp "$(BSP)") $(if $(filter 1,$(PLAN)),--plan)
