# Onclite: recovery diagnostik RO36

**Paket ini boleh diuji sementara lewat `fastboot boot`. Bukan ZIP installer dan
bukan perbaikan yang sudah terbukti membuat Android boot. Jangan flash image ini
ke partisi boot/recovery; jangan wipe, format, Repair Filesystem, atau `fsck -y`.**

## Tujuan dan perubahan

Recovery pengguna memakai kernel `4.9.337-perf-g6b32016a2507`, yang menolak inode
F2FS dengan pesan `corrupted i_extra_isize: 36, max: 24`. Image ini memakai sumber
commit kernel yang sama dan ramdisk OrangeFox R12.0_1 yang banner kernelnya cocok.
Bukan kernel port Android 4.19 yang dipaksakan ke recovery.

- Pembaca menerima extra attribute inode sampai 36 byte, tetap memeriksa alignment,
  checksum, dan sanity check lainnya. Tidak ada pemangkasan atau konversi inode.
- Alokasi inode baru tetap 24 byte. Fitur compression, casefold, verity, dan bit
  fitur yang tidak dikenal ditolak; patch ini bukan implementasi fitur-fitur itu.
- Mode rescue memaksa F2FS read-only, menolak remount rw, checkpoint writes,
  superblock writes, orphan replay, fsync replay, dan checkpoint disabled.
- Disk eMMC ditandai read-only saat probe; raw MMC/RPMB ioctl dan pengubahan
  power-on boot write-protect ditolak. Ini proteksi software pada kernel rescue,
  bukan perubahan permanen write-protect hardware. microSD tidak ikut dikunci.
- `/cache` dialihkan ke RAM. Fstab filesystem internal memakai `ro` serta
  `norecovery` (F2FS) / `noload` (ext4), tanpa `check` atau `formattable` otomatis.
- DTB asli dipertahankan byte-for-byte. Header v0, pagesize 2048, alamat load,
  command line, ramdisk binaries, serta konfigurasi hardware tetap dari image dasar.
  Partisi DTBO/vbmeta tidak disentuh.

Proteksi eMMC/RPMB dapat menyebabkan dekripsi/keymaster gagal. Dukungan inode
36 byte **tidak menjamin** semua metadata sehat, nama file terenkripsi terbaca,
atau PIN/password dari Android 16 didukung recovery ini. Karena replay sengaja
dimatikan, tampilan checkpoint terakhir mungkin belum memuat penulisan terakhir.
Jika recovery lain sebelumnya mengubah filesystem, hasilnya bisa berbeda.

## Uji di HP (bootloader harus sudah unlocked)

**Jangan menjalankan unlock bootloader untuk tes ini:** unlock dapat menghapus data.
Ekstrak `onclite-rescue-ro36-test.zip` di PC. Pada Linux, verifikasi:

```sh
sha256sum -c SHA256SUMS
```

Masuk fastboot (Power + Volume Down), lalu:

```sh
fastboot devices
fastboot boot onclite-rescue-ro36.img
```

Tidak ada perintah `flash` dalam prosedur ini. Jika `fastboot boot` ditolak atau
image tidak tampil, berhenti; jangan menggantinya dengan `fastboot flash`. Tahan
Power untuk restart, lalu Power + Volume Up untuk kembali ke recovery terpasang.

Di OrangeFox uji, jangan install ZIP atau memakai menu repair/wipe. Buka terminal:

```sh
uname -r
cat /sys/block/mmcblk0/ro
```

Harus terlihat `4.9.337-perf-rescue-ro36` dan angka **`1`**. Jika tidak, hentikan
uji; Anda mungkin masih berada di recovery lama. Jika diminta dekripsi, gunakan
PIN/password sendiri lewat UI biasa; jangan format jika dekripsi gagal.

Mount Data lewat UI bila belum terpasang. Kemudian jalankan di PC:

```sh
adb devices
adb shell sh /sbin/onclite-rescue-check
adb pull /tmp/onclite-rescue ./onclite-rescue
```

Atau jalankan `sh /sbin/onclite-rescue-check` di terminal OrangeFox. Hasil ada di
`/tmp/onclite-rescue` (RAM): laporan mount/USB, dmesg, recovery.log, dan salinan
`/data/xgsi/boot.log` / `logcat.log` bila tersedia. Salinan masing-masing log
dibatasi 32 MiB; file asli tidak diubah. Simpan hasil ke PC atau media eksternal
sebelum reboot. Jangan kirim data pribadi, PIN, atau seluruh isi userdata.

Jika ADB tidak muncul, ambil folder hasil lewat File Manager ke microSD/USB OTG
yang sehat, atau kirim foto hasil `uname -r`, angka read-only, dan pesan mount.
Jangan memakai menu repair sebagai pengganti pengambilan log.

**Berhasil untuk tahap ini:** kernel rescue terdeteksi, eMMC `ro=1`, mount `/data`
berstatus `ro`, dan file log di `/data/xgsi` dapat dibaca. Jika masih muncul
`Structure needs cleaning`, simpan dmesg/recovery.log: jangan hapus direktori.
Tes ini tidak mengubah data menjadi kompatibel dengan recovery lama.

## Sumber dan reproduksi di host Linux

- Kernel: `LineageOS/android_kernel_xiaomi_onclite`, commit
  `6b32016a25077005a7f5a5b963ef4361ea0af29f`.
- [Source tar](https://codeload.github.com/LineageOS/android_kernel_xiaomi_onclite/tar.gz/6b32016a25077005a7f5a5b963ef4361ea0af29f),
  SHA256 `bd07d88c6bbb5a5883026a50e93aff95466f92354b660be6227bc9cc3975b41e`.
- [OrangeFox dasar](https://sourceforge.net/projects/naze-release/files/recovery/onc/OrangeFox-R12.0_1-Stable-onclite.img/),
  SHA256 `060aa7ca8581d0a2578ffdabce111cb88c791fb80d3f14ec119b78fd21fac9a8`.
- Referensi layout compression: [Linux v5.10 f2fs_fs.h](https://github.com/torvalds/linux/blob/v5.10/include/linux/f2fs_fs.h).
  Penambahan field layout tidak berarti implementasi compression dibawa ke 4.9.

Butuh Python 3.12+, dependency build kernel, clang/LLVM 18, cross binutils ARM64,
serta `BOT_TOKEN`/`CHAT_ID` di environment untuk pengiriman otomatis. Tidak perlu
root untuk build atau tes QEMU. Gunakan direktori baru agar source lama tidak
tertimpa:

```sh
export RESCUE_WORK=/tmp/opencode/onclite-recovery-research
export RESCUE_BUILD="$HOME/onclite-build/recovery-4.9"
# Hanya pada source tree baru; prepare.py menolak menimpa source yang sudah ada:
python3 -B recovery-onclite/prepare.py
python3 -B test-onclite-rescue.py "$RESCUE_BUILD/android_kernel_xiaomi_onclite-6b32016a25077005a7f5a5b963ef4361ea0af29f"
```

Tes mount memakai disk F2FS **sintetis**, busybox statis, QEMU x86 TCG, kernel host
6.8 beserta dependency modul F2FS, serta source F2FS 4.9 identik dengan recovery.
Adaptasi build x86 disimpan terpisah dalam `x86-test-only-build-fixes.patch`;
tidak dibawa ke kernel ARM64 HP. Lihat `test-vm.py` untuk urutan pengujian.
`mkfs` dan penulisan fixture hanya boleh mengarah ke file sintetis di workdir,
bukan `/dev/...` atau salinan data pengguna.

Pada host referensi Ubuntu 24.04 dengan modul kernel `6.8.0-155-generic` terpasang:

```sh
python3 -B recovery-onclite/prepare-host-tools.py
python3 -B recovery-onclite/test-vm.py
```

Helper pertama hanya melakukan `apt-get download` dan `dpkg-deb -x` ke workdir,
bukan instalasi paket sistem. QEMU memakai TCG tanpa `/dev/kvm`. Port debug-exit
QEMU mengodekan sukses guest sebagai exit code host `1`; laporan tetap memeriksa
`VM_RESULT=0` dari guest. Fixture/program x86 ini tidak dimasukkan ke ramdisk HP.

Setelah tes mount dan audit lolos:

```sh
# Bila linker tidak ada di PATH, set LD_LLD=/path/to/ld.lld
python3 -B recovery-onclite/build.py
```

Build memakai config yang diekstrak dari image dasar; hanya dua opsi compat/rescue,
localversion, localversion_auto, dan debug info yang berubah. Kernel dikemas
dengan DTB asli. Validator membaca kembali image, membandingkan setiap CPIO
member, config, header, checksum dan hasil VM sebelum ZIP dikirim ke Telegram.
ZIP tidak memiliki `META-INF` installer. Kredensial dan respons Telegram lengkap
tidak ditulis ke log. Artifact serta receipt tanpa kredensial ada di builddir.

Hasil tes host bukan bukti boot fisik. Bukti boot/dekripsi tetap harus berasal
dari HP pengguna; image ini menyediakan jalur uji dan pengambilan log tanpa flash.
