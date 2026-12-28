#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(realpath -m "${OUT:-../out-onclite}")
ld=${LD_LLD:-ld.lld-18}
args=(ARCH=arm64 O="$out" CC=clang-18 LD="$ld" AR=llvm-ar-18 NM=llvm-nm-18 OBJCOPY=llvm-objcopy-18 OBJDUMP=llvm-objdump-18 STRIP=llvm-strip-18 LLVM=1 LLVM_IAS=1 CROSS_COMPILE=aarch64-linux-gnu- CROSS_COMPILE_ARM32=arm-linux-gnueabi- HOSTCC=gcc HOSTCXX=g++)
make "${args[@]}" vendor/onclite_defconfig
for flag in ARCH_SDM632 MACH_XIAOMI_ONCLITE BUILD_ARM64_DT_OVERLAY QPNP_SMB5 QPNP_QG; do
  grep -qx "CONFIG_${flag}=y" "$out/.config"
done
make "${args[@]}" -j"${JOBS:-2}" dtbs Image.gz modules
boot=$out/arch/arm64/boot
dtb=$boot/dts/vendor/qcom/onclite.dtb
python3 - "$boot/Image.gz" "$dtb" <<'PY'
import sys, gzip, struct, pathlib
image, dtb = map(pathlib.Path,sys.argv[1:])
kernel = gzip.decompress(image.read_bytes())
if kernel[56:60] != b'ARM\x64': raise SystemExit('Not an arm64 Image')
data = dtb.read_bytes()
if struct.unpack_from('>II',data) != (0xd00dfeed,len(data)) or b'__symbols__\0' not in data: raise SystemExit('Invalid or non-overlay DTB')
PY
cat "$boot/Image.gz" "$dtb" > "$boot/Image.gz-dtb"
(cd "$boot"; sha256sum Image.gz dts/vendor/qcom/onclite.dtb Image.gz-dtb > SHA256SUMS; sha256sum -c SHA256SUMS)
