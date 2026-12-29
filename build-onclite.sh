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
            CGROUP_PIDS SECURITY_SELINUX RMNET_DATA SERIAL_MSM PRONTO_WLAN \
            WCNSS_CORE_PRONTO FINGERPRINT_FPC GOODIX_FINGERPRINT; do
  grep -qx "CONFIG_${flag}=y" "$out/.config" || { echo "Missing CONFIG_${flag}=y" >&2; exit 1; }
done
for flag in USB_DWC3_QCOM MODULE_SIG FINGERPRINT_FPC1020 FINGERPRINT_GOODIX_GF3208; do
  grep -qx "# CONFIG_${flag} is not set" "$out/.config" || { echo "Unexpected CONFIG_$flag" >&2; exit 1; }
done

make "${args[@]}" -j"$jobs" dtbs Image.gz modules

boot=$out/arch/arm64/boot
dtb=$boot/dts/vendor/qcom/onclite.dtb
python3 - "$boot/Image.gz" "$dtb" "$out/scripts/dtc/dtc" <<'PY'
import sys, gzip, struct, pathlib, subprocess
image, dtb, dtc = map(pathlib.Path, sys.argv[1:])
kernel = gzip.decompress(image.read_bytes())
if kernel[56:60] != b'ARM\x64':
    raise SystemExit('Not an arm64 Image')
data = dtb.read_bytes()
if struct.unpack_from('>II', data) != (0xd00dfeed, len(data)) or b'__symbols__\0' not in data:
    raise SystemExit('Invalid or non-overlay DTB')
dts = subprocess.check_output([dtc, '-q', '-I', 'dtb', '-O', 'dts', dtb], text=True)
vendor = dts.partition('compatible = "android,vendor";')[2].partition('};')[0]
if ('boot_devices = "soc/7824900.sdhci";' not in dts or
        'fsmgr_flags = "wait,avb";' not in vendor or 'status = "disabled";' not in vendor):
    raise SystemExit('Expected A-only eMMC boot device and ROM-managed vendor fstab')
print('onclite: arm64, overlay symbols and A-only vendor fstab OK')
PY
cat "$boot/Image.gz" "$dtb" > "$boot/Image.gz-dtb"
(cd "$boot"; sha256sum Image.gz dts/vendor/qcom/onclite.dtb Image.gz-dtb > SHA256SUMS; sha256sum -c SHA256SUMS)

if [ -s "$out/modules.order" ] && grep -q '\.ko$' "$out/modules.order"; then
  echo "ERROR: unexpected loadable modules in build:" >&2
  cat "$out/modules.order" >&2
  exit 1
fi

# Stage only the installer and the combined kernel/DTB, never extra images.
stage=$out/ak3-stage
rm -rf "$stage"
installer=(anykernel.sh LICENSE META-INF/com/google/android/{update-binary,updater-script}
           tools/{ak3-core.sh,busybox,fec,httools_static,lptools_static,magiskboot,magiskpolicy,snapshotupdater_static})
mkdir -p "$stage"/{META-INF/com/google/android,tools}
for entry in "${installer[@]}"; do
  cp -p "$ak3_src/$entry" "$stage/$entry"
done
for setting in BLOCK=boot IS_SLOT_DEVICE=0 RAMDISK_COMPRESSION=preserve \
               PATCH_VBMETA_FLAG=0 NO_MAGISK_CHECK=1 NO_VBMETA_PARTITION_PATCH=1; do
  grep -Fxq "$setting;" "$stage/anykernel.sh" || { echo "Missing AnyKernel3 setting: $setting" >&2; exit 1; }
done
cp "$boot/Image.gz-dtb" "$stage/Image.gz-dtb"

commit=$(git rev-parse --short=12 HEAD 2>/dev/null || echo unknown)
subject=$(git log -1 --pretty=%s 2>/dev/null || echo unknown)
stamp=$(date -u +%Y%m%d-%H%M%S)
zip_name="onclite-4.19.325-${commit}-${stamp}.zip"
zip_path="$out/$zip_name"
rm -f "$zip_path"
(cd "$stage" && zip -9 -q "$zip_path" Image.gz-dtb "${installer[@]}")
unzip -t "$zip_path" >/dev/null
diff -u <(printf '%s\n' Image.gz-dtb "${installer[@]}" | sort) <(unzip -Z1 "$zip_path" | sort)
unzip -p "$zip_path" Image.gz-dtb | cmp - "$boot/Image.gz-dtb"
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
Linux 4.19.325 onclite (experimental)
Commit: ${commit} ${subject}
Built: $(date -u '+%Y-%m-%d %H:%M UTC') | ${duration}s | ${jobs} jobs
Flashable: AnyKernel3 (boot: Image.gz-dtb; DTBO/vbmeta partitions untouched)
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
