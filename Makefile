PYTHON ?= python3
BUILD_JOBS ?= 8
BUILD_COMMON_PYTHON := $(abspath build-common/python)
export PYTHON BUILD_JOBS
export PYTHONPATH := $(BUILD_COMMON_PYTHON)$(if $(PYTHONPATH),:$(PYTHONPATH))
export PYTHONDONTWRITEBYTECODE := 1

.PHONY: check fetch build verify package-name

check: check-scripts
	shellcheck -s sh tests/init
	$(PYTHON) -m json.tool locks/inputs.json >/dev/null

package-name:
	@$(PYTHON) scripts/inputs.py --package-name

fetch build verify: | out

out:
	mkdir -p out

fetch:
	flock out/build.lock $(PYTHON) scripts/inputs.py

build:
	flock out/build.lock bash scripts/build.sh

verify:
	flock --shared out/build.lock $(PYTHON) scripts/verify.py

check-scripts: export MYPYPATH := $(BUILD_COMMON_PYTHON)$(if $(MYPYPATH),:$(MYPYPATH))
include build-common/mk/check.mk
