#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
repo=$PWD
out=$(realpath -m "${OUT:-../out-onclite}")
ld=${LD_LLD:-}
if [ -z "$ld" ]; then
  for cand in ld.lld-18 ld.lld /usr/lib/llvm-18/bin/ld.lld \
              "$HOME/onclite-build/toolchain/usr/lib/llvm-18/bin/ld.lld"; do
    if command -v "$cand" >/dev/null 2>&1; then
      ld=$cand
      break
    fi
  done
fi
if [ -z "$ld" ] || ! command -v "$ld" >/dev/null 2>&1; then
  echo "ERROR: ld.lld not found; set LD_LLD=/path/to/ld.lld" >&2
  exit 1
fi
jobs=${JOBS:-2}
ak3_src=${AK3_DIR:-$repo/anykernel3}
start=$(date +%s)

export KBUILD_BUILD_USER="${KBUILD_BUILD_USER:-LizRelDev}"
export KBUILD_BUILD_HOST="${KBUILD_BUILD_HOST:-onclite-build}"
export KBUILD_BUILD_TIMESTAMP="${KBUILD_BUILD_TIMESTAMP:-$(date -u '+%a %b %d %H:%M:%S UTC %Y')}"

args=(ARCH=arm64 O="$out" CC=clang-18 LD="$ld" AR=llvm-ar-18 NM=llvm-nm-18
      OBJCOPY=llvm-objcopy-18 OBJDUMP=llvm-objdump-18 STRIP=llvm-strip-18
      LLVM=1 LLVM_IAS=1 CROSS_COMPILE=aarch64-linux-gnu-
      CROSS_COMPILE_ARM32=arm-linux-gnueabi- HOSTCC=gcc HOSTCXX=g++)

make "${args[@]}" vendor/onclite_defconfig
for flag in ARCH_SDM632 MACH_XIAOMI_ONCLITE BUILD_ARM64_DT_OVERLAY \
            QPNP_SMB5 QPNP_QG USB_DWC3_MSM_LEGACY DEVTMPFS CGROUP_DEVICE \
            CGROUP_PIDS SECURITY_SELINUX RMNET_DATA SERIAL_MSM; do
  grep -qx "CONFIG_${flag}=y" "$out/.config"
done
grep -qx '# CONFIG_USB_DWC3_QCOM is not set' "$out/.config"
grep -qx '# CONFIG_MODULE_SIG is not set' "$out/.config"

make "${args[@]}" -j"$jobs" dtbs Image.gz modules

boot=$out/arch/arm64/boot
dtb=$boot/dts/vendor/qcom/onclite.dtb
python3 - "$boot/Image.gz" "$dtb" <<'PY'
import sys, gzip, struct, pathlib
image, dtb = map(pathlib.Path, sys.argv[1:])
kernel = gzip.decompress(image.read_bytes())
if kernel[56:60] != b'ARM\x64':
    raise SystemExit('Not an arm64 Image')
data = dtb.read_bytes()
if struct.unpack_from('>II', data) != (0xd00dfeed, len(data)) or b'__symbols__\0' not in data:
    raise SystemExit('Invalid or non-overlay DTB')
PY
cat "$boot/Image.gz" "$dtb" > "$boot/Image.gz-dtb"
(cd "$boot"; sha256sum Image.gz dts/vendor/qcom/onclite.dtb Image.gz-dtb > SHA256SUMS; sha256sum -c SHA256SUMS)

if [ -s "$out/modules.order" ] && grep -q '\.ko$' "$out/modules.order"; then
  echo "ERROR: unexpected loadable modules in build:" >&2
  cat "$out/modules.order" >&2
  exit 1
fi

# Package the kernel blob with AnyKernel3. split_boot/flash_boot in
# anykernel.sh keeps the stock ramdisk, cmdline, boot header and AVB data;
# only zImage/Image.gz-dtb is replaced and DTBO/vbmeta are never touched.
stage=$out/ak3-stage
rm -rf "$stage"
mkdir -p "$stage"
cp -a "$ak3_src/." "$stage/"
cp "$boot/Image.gz-dtb" "$stage/Image.gz-dtb"
rm -f "$stage/dtbo.img" "$stage/dtb.img" "$stage/zImage"

commit=$(git rev-parse --short=12 HEAD 2>/dev/null || echo unknown)
subject=$(git log -1 --pretty=%s 2>/dev/null || echo unknown)
stamp=$(date -u +%Y%m%d-%H%M%S)
zip_name="onclite-4.19.325-${commit}-${stamp}.zip"
zip_path="$out/$zip_name"
rm -f "$zip_path"
(cd "$stage" && zip -r9 -q "$zip_path" *)
unzip -t "$zip_path" >/dev/null
entries=$(unzip -Z1 "$zip_path")
for entry in anykernel.sh Image.gz-dtb \
             META-INF/com/google/android/update-binary \
             tools/magiskboot tools/ak3-core.sh; do
  if ! printf '%s\n' "$entries" | grep -qx "$entry"; then
    echo "ERROR: missing $entry in $zip_name" >&2
    exit 1
  fi
done
if printf '%s\n' "$entries" | grep -qE '(^|/)dtbo\.img$'; then
  echo "ERROR: dtbo.img must not be included in the flashable zip" >&2
  exit 1
fi
zip_sha=$(sha256sum "$zip_path" | awk '{print $1}')
printf '%s  %s\n' "$zip_sha" "$zip_name" > "$zip_path.sha256"
echo "Flashable zip: $zip_path"
echo "Zip SHA256: $zip_sha"

if [ -z "${BOT_TOKEN:-}" ] || [ -z "${CHAT_ID:-}" ]; then
  echo "ERROR: BOT_TOKEN and CHAT_ID are required for Telegram upload" >&2
  exit 1
fi

duration=$(( $(date +%s) - start ))
caption=$(cat <<CAP
[*BUILDING*] Linux 4.19.325 onclite (experimental)
Commit: ${commit} ${subject}
Built: $(date -u '+%Y-%m-%d %H:%M UTC') | ${duration}s | ${jobs} jobs
Flashable: AnyKernel3 (split_boot/flash_boot, kernel only; no DTBO/vbmeta change)
SHA256: ${zip_sha}
CAP
)

resp_file="$out/telegram-upload.json"
upload_ok=0
for attempt in 1 2 3; do
  if curl -sS --max-time 300 -o "$resp_file" \
      -F "chat_id=$CHAT_ID" \
      --form-string "caption=$caption" \
      -F "document=@$zip_path" \
      "https://api.telegram.org/bot${BOT_TOKEN}/sendDocument"; then
    if python3 - "$resp_file" <<'PY'
import json, sys
try:
    with open(sys.argv[1]) as f:
        data = json.load(f)
except Exception as exc:
    print(f"invalid Telegram response: {exc}", file=sys.stderr)
    sys.exit(1)
if data.get("ok") is True:
    result = data.get("result", {})
    print(f"Telegram upload OK: message_id={result.get('message_id')}")
    sys.exit(0)
print(f"Telegram error: {data.get('description', data)}", file=sys.stderr)
sys.exit(1)
PY
    then
      upload_ok=1
      break
    fi
  fi
  echo "Upload attempt $attempt failed" >&2
  sleep 5
done
if [ "$upload_ok" -ne 1 ]; then
  echo "ERROR: Telegram upload failed after 3 attempts" >&2
  exit 1
fi
echo "Done in $(( $(date +%s) - start ))s"
