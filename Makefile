# Tayra OS: build, test and flash the SD image for the DragonBox Pyra.
#
#   make env       build the container image from docker/Dockerfile (the only place tools are installed)
#   make fetch     download the pinned inputs into downloads/ and verify them against the lock
#   make image     build both images into out/ (main: f2fs root + ext4 /boot; backup: single ext4)
#   make kernels   cross-compile the two vanilla test kernels for the QEMU boot tests
#   make test      boot the images in QEMU and run the checks (t1…t7)
#   make lint      shellcheck over the shell scripts, byte-compile the Python
#   make manifests copy the file-tree manifests of the last build and the checksums of the built
#                  packages into manifests/ (committed: a rebuild that changes anything shows up as
#                  a diff in review)
#   make overlay   render overlay/ with the secrets from secrets/pyra.env into out/overlay
#   make apply     render and push the overlay onto the running Pyra over ssh
#   make packages  cross-compile what the Arch ARM repositories lack (the Pyra input daemon:
#                  funkeymonkey + pyrainput) from the locked sources into pacman packages in out/packages
#   make install   push out/packages/*.pkg.tar.zst onto the running Pyra and install them (pacman -U)
#   make test-uart  run the serial-console protocol test on an emulated console
#   make test-input on the running Pyra itself: an emulated nub through the input daemon to the X pointer
#   make verify    inputs against the lock, images against out/SHA256SUMS, trees and contents
#                  against manifests/
#   make clean     remove out/        make distclean   also remove downloads/
#
# The host needs only git, make, python3 and docker (membership of the docker group is enough;
# no root). Everything else runs inside the container with the repository mounted at /w.
SHELL := /bin/bash
.DEFAULT_GOAL := image
PWD := $(shell pwd)
IMAGE ?= tayraos-build
BUILD_ID ?= $(shell git describe --always --dirty 2>/dev/null || echo local)-$(shell date +%F)
UID_GID := -e HOST_UID=$(shell id -u) -e HOST_GID=$(shell id -g)
# $(RUN) comes before the extra options of a target and the image name: $(RUN) -e MODE=f2fs $(IMAGE) bash …
RUN := docker run --rm -v $(PWD):/w -e BUILD_ID=$(BUILD_ID) $(UID_GID)
APT_MIRROR ?= $(shell test -f .apt-mirror && cat .apt-mirror 2>/dev/null)
# The default Debian mirror is not reached from containers on some hosts (apt then waits out its
# timeouts): put a working one into the git-ignored file .apt-mirror once —
#   echo http://mirror.yandex.ru > .apt-mirror

.PHONY: env fetch image manifests kernels test test-uart test-input overlay apply packages install lint verify clean distclean

env:
	docker build -f docker/Dockerfile -t $(IMAGE) $(if $(APT_MIRROR),--build-arg APT_MIRROR=$(APT_MIRROR),) docker

fetch:
	python3 build/fetch.py

# One layout at a time, and the partition images of a layout are removed as soon as its disk
# image is assembled: a hosted CI runner has about 20 GB free, and keeping everything needs 24.
# KEEP_IMAGES=0 (meant for CI, which only publishes checksums and manifests) removes each disk
# image right after its sha256 is taken.
MODES ?= f2fs ext4
KEEP_IMAGES ?= 1
image: env fetch
	@mkdir -p out
	@# a failed build leaves root-owned files behind: hand them back before removing
	@$(RUN) $(IMAGE) chown -R $(shell id -u):$(shell id -g) /w/out 2>/dev/null || true
	@rm -rf out/build out/*.img out/*.img.sha256 out/SHA256SUMS
	@set -e; for m in $(MODES); do \
		echo "=== $$m: rootfs"; $(RUN) -e MODE=$$m $(IMAGE) bash /w/build/build-rootfs.sh; \
		echo "=== $$m: disk image"; $(RUN) $(IMAGE) bash /w/build/make-disk.sh $$m; \
		rm -f out/build/$$m/rootfs.f2fs out/build/$$m/rootfs.ext4 out/build/$$m/boot.ext4; \
		[ "$(KEEP_IMAGES)" = 1 ] || rm -f out/tayraos-$(BUILD_ID)-$$m.img; \
		echo "=== $$m: done, free space on the build disk:"; df -h out | tail -1; \
	done
	cd out && cat tayraos-*.img.sha256 > SHA256SUMS && cat SHA256SUMS

manifests: image packages
	@mkdir -p manifests/f2fs manifests/ext4
	@for m in f2fs ext4; do for f in rootfs-tree.txt boot-tree.txt rootfs-sha256.txt boot-sha256.txt; do \
			[ -f out/build/$$m/$$f ] && cp out/build/$$m/$$f manifests/$$m/; done; done
	@cp out/packages/SHA256SUMS manifests/packages.sha256
	@wc -l manifests/*/*.txt
	@git status --short manifests/ | sed 's/^/   /'

kernels: env fetch
	$(RUN) $(IMAGE) bash /w/test/qemu/build-kernel.sh

test: kernels image
	$(RUN) $(IMAGE) bash /w/test/qemu/run-tests.sh

lint:
	docker run --rm -v $(PWD):/mnt -w /mnt koalaman/shellcheck:stable -x -S warning \
		-e SC2034,SC2148,SC1091 $(wildcard build/*.sh test/qemu/*.sh device/*.sh build.sh)
	python3 -m compileall -q build tools uart test/qemu test/input
	WIFI_SSID=lint WIFI_PSK=lint python3 tools/render-overlay.py --check
	python3 tools/leak-check.py
	@# systemd заменяет в Exec*= спецификаторы %N сам: незакэскейпленный — ошибка (нужно %%N)
	@if grep -nE '^Exec[A-Za-z]*=.*(^|[^%])%[a-zA-Z]' overlay/etc/systemd/system/*.service; then \
		echo "!! в юните незакэскейпленный %N — systemd подставит его сам"; exit 1; fi

# After `make image`: inputs against the lock, images against out/SHA256SUMS, and the file trees
# and content checksums of this build against the committed manifests/ (refresh them with
# `make manifests` when a change is intended). The build-info file carries the build date.
# After `make packages`: the packages against manifests/packages.sha256 — the same sources in the
# same container give the same bytes, so a difference means a changed toolchain.
verify:
	python3 build/fetch.py --verify
	@# images that the build kept (KEEP_IMAGES=0 drops them after checksumming)
	@if [ -f out/SHA256SUMS ]; then cd out && while read -r sum file; do \
		if [ -f "$$file" ]; then echo "$$sum  $$file" | sha256sum -c --strict -; \
		else echo "$$file: образ не сохранён (KEEP_IMAGES=0), сверка пропущена"; fi; \
	done < SHA256SUMS; else echo "образы не собраны — сверка пропущена"; fi
	@for m in $(MODES); do for f in rootfs-tree.txt boot-tree.txt rootfs-sha256.txt boot-sha256.txt; do \
		if [ -f manifests/$$m/$$f ] && [ -f out/build/$$m/$$f ]; then \
			python3 tools/compare-trees.py manifests/$$m/$$f out/build/$$m/$$f \
				--ignore '(pyra-arch|tayraos)-build-info$$' || exit 1; \
			echo "   $$m/$$f: as in manifests/"; \
		fi; done; done
	@if ls out/packages/*.pkg.tar.zst >/dev/null 2>&1; then \
		cd out/packages && sha256sum -c --strict ../../manifests/packages.sha256 && echo "   packages: as in manifests/"; \
	else echo "пакеты не собраны (make packages) — сверка пропущена"; fi

clean:
	-@docker run --rm -v $(PWD):/w $(IMAGE) chown -R $(shell id -u):$(shell id -g) /w/out 2>/dev/null
	rm -rf out

distclean: clean
	rm -rf downloads

overlay:
	python3 tools/render-overlay.py

apply: overlay
	python3 tools/apply-overlay.py --no-render

# The packages are built from the checkouts in downloads/ pinned by commit; the same sources and the
# same container give the same bytes (the package date is the commit time).
packages: env fetch
	$(RUN) $(IMAGE) bash /w/build/build-packages.sh

install: packages
	python3 tools/install-packages.py

test-uart:
	python3 uart/emu-test.py

test-input:
	python3 test/input/test-on-device.py
