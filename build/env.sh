# Shared parameters of the image build: the single source for build-rootfs.sh, make-disk.sh, the QEMU
# boot tests and write-card.sh. Paths are relative to the repository root (W); inside the build
# container the repository is mounted at /w.
W="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Image file names carry the git state and the date, so two builds never share a name.
BUILD_ID="${BUILD_ID:-$(git -C "$W" describe --always --dirty 2>/dev/null || echo local)-$(date +%F)}"

# Identifiers baked into the images. PARTUUID is what the kernel understands without an initramfs;
# UUID= would hang on "Waiting for root device" (confirmed by test t6).
UUID="bbeb90da-ec86-427a-9841-efcd41d6a37e"        # root of the main image (f2fs)
UUID_BOOT="ff281bdb-3bb2-4af0-bd8c-f9c11b520170"    # /boot of the main image (ext4)
UUID_EXT4="3c722afd-4b7b-485a-ba11-3a69f99c2dc0"    # root of the backup image (ext4)
DISK_ID="50595241"                                  # 0x50595241 = "PYRA": main image, PARTUUID 50595241-01 / -02
DISK_ID_EXT4="50595242"                             # backup image, PARTUUID 50595242-01

DOWNLOADS="$W/downloads"                            # inputs fetched by build/fetch.py (git-ignored)
BUILD_OUT="$W/out/build"                            # filesystem images and build logs per layout
IMG_F2FS="$W/out/tayraos-$BUILD_ID-f2fs.img"        # main: partition 1 ext4 /boot, partition 2 f2fs /
IMG_EXT4="$W/out/tayraos-$BUILD_ID-ext4.img"        # backup: single ext4 partition
IMG_SIZE=6442450944                                 # exactly 6 GiB = 6144 MiB
BOOT_MIB=512                                        # partition 1 of the main image
