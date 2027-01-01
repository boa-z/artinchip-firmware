# SPDX-License-Identifier: MIT
PYTHON ?= python3
TARGET ?= d133cbs-qfn88-v1-2
OUT ?= artifacts/$(TARGET)
JOBS ?= 4
ifneq ($(AICFW_OS),linux)
RT_TARGETS := $(shell $(PYTHON) -m artinchip_firmware targets --os rtthread)
endif
.PHONY: check build image verify

check:
ifeq ($(AICFW_OS),)
	$(PYTHON) -m unittest discover -s tests -v
else
	$(PYTHON) -m unittest discover -s tests -p '$(if $(filter linux,$(AICFW_OS)),test_bundle.py,test_d*.py)' -v
	$(PYTHON) -m unittest discover -s tests -p test_staging.py -v
endif

build:
	@test -n "$(BSP)" && test "$(notdir $(abspath $(BSP)))" = "$(TARGET)" || { echo "Set BSP to the RT-Thread directory for $(TARGET)"; exit 2; }
	@test -n "$(filter $(RT_TARGETS),$(TARGET))" || { echo "Expected an RT-Thread target"; exit 2; }
	cd "$(BSP)" && scons --pyconfig-silent && scons -j$(JOBS)
	$(MAKE) image verify

image:
ifneq ($(filter $(RT_TARGETS),$(TARGET)),)
	@test -n "$(BSP)" || { echo "Set BSP to the compiled RT-Thread BSP directory"; exit 2; }
	$(PYTHON) -m artinchip_firmware rtthread "$(TARGET)" --bsp "$(BSP)" $(if $(SDK),--sdk "$(SDK)") --out "$(OUT)"
else
	@test -n "$(COMPONENTS)" || { echo "Set COMPONENTS to the Linux component directory"; exit 2; }
	$(PYTHON) -m artinchip_firmware assemble "$(TARGET)" --components "$(COMPONENTS)" --out "$(OUT)"
endif

verify:
	$(PYTHON) -m artinchip_firmware verify "$(TARGET)" "$(OUT)" $(if $(BSP),--bsp "$(BSP)") $(if $(filter 1,$(PLAN)),--plan)
