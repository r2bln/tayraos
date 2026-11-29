# Build environment of Tayra OS. It is used only as a container: nothing is installed on the host
# and no root is needed there. Pinned by digest so that a rebuild uses the same tool versions.
#
# Inside: the armhf cross toolchain (the C compiler builds the kernels; g++ and the armhf libc build
# the packages made from source) and QEMU for the boot tests; mkfs.f2fs and sload.f2fs
# (f2fs-tools 1.15.0 — the version PyraOS images are built with); e2fsprogs; qemu-user-static
# for resolving armv7h packages offline; xxd/sfdisk for assembling the disk image; git for checking
# the locked source checkouts; cmake, pkg-config and zstd for the packages built from source.
FROM debian:bookworm@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75

# deb.debian.org is reached badly from containers on some hosts; pass a nearer mirror there:
#   echo http://mirror.yandex.ru > .apt-mirror        (or: docker build --build-arg APT_MIRROR=…)
# apt gets short timeouts: an unreachable mirror fails the build in a minute, not in ten.
ARG APT_MIRROR=http://deb.debian.org
RUN sed -i "s|http://deb.debian.org|$APT_MIRROR|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20 -o Acquire::Retries=2 update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        gcc-arm-linux-gnueabihf g++-arm-linux-gnueabihf libc6-dev-armhf-cross \
        gcc libc6-dev make bc bison flex libssl-dev ca-certificates xz-utils cpio file \
        qemu-system-arm qemu-user-static python3-pexpect \
        e2fsprogs f2fs-tools fdisk xxd \
        git cmake pkg-config zstd \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
