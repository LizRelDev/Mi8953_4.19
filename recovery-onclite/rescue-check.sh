#!/system/bin/sh
# Read-only diagnostics. Output and copied Android logs go to RAM, not /data.
export PATH=/system/bin:/sbin
mkdir -p /tmp/onclite-rescue
report=/tmp/onclite-rescue/report.txt
{
    echo "ONCLITE RESCUE RO36 -- diagnostics only, no filesystem repair"
    uname -a
    echo "=== eMMC write protection (must be 1) ==="
    cat /sys/block/mmcblk0/ro
    for p in /sys/block/mmcblk0/mmcblk0p*/ro; do
        [ -f "$p" ] && echo "$p: $(cat "$p")"
    done
    echo "=== mounted filesystems ==="
    cat /proc/mounts
    echo "=== USB state ==="
    getprop sys.usb.config
    getprop sys.usb.state
    getprop sys.usb.controller
    ls /sys/class/udc
    for p in /sys/class/udc/*/state; do
        [ -f "$p" ] && echo "$p: $(cat "$p")"
    done
    echo "=== data log directory ==="
    ls -ld /data /data/xgsi
    ls -l /data/xgsi/boot.log /data/xgsi/logcat.log
    echo "=== F2FS messages ==="
    dmesg | grep -i -E 'f2fs|extra_isize|corrupt|read.only|I/O error'
} > "$report" 2>&1
dmesg > /tmp/onclite-rescue/dmesg.txt
cp /tmp/recovery.log /tmp/onclite-rescue/recovery.log 2>/dev/null
for name in boot.log logcat.log; do
    if [ -f "/data/xgsi/$name" ]; then
        # Logs larger than 32 MiB are truncated in the RAM copy only.
        head -c 33554432 "/data/xgsi/$name" > "/tmp/onclite-rescue/xgsi-$name"
    fi
done
echo "Kernel: $(uname -r)"
echo "eMMC ro=$(cat /sys/block/mmcblk0/ro 2>/dev/null) (harus 1)"
grep ' /data ' /proc/mounts
ls -l /tmp/onclite-rescue
echo "Hasil di /tmp/onclite-rescue (RAM; hilang saat reboot)."
echo "Salin ke PC/media eksternal yang sehat sebelum keluar."
