# Redmi 7 (onclite) — port eksperimen 4.19.325

Target SDM632 + PMI632. Gunakan direktori output baru untuk setiap target. Dibutuhkan clang-18, llvm-18, LLD 18, GCC/G++, binutils lintas arsitektur aarch64-linux-gnu dan arm-linux-gnueabi, make, flex, bison, bc, header OpenSSL/ELF, Python 3, gzip, zip, unzip, curl dan Telegram bot token/chat id. Skrip mencari `ld.lld` di PATH atau toolchain lokal, atau set `LD_LLD` secara eksplisit.

```sh
export BOT_TOKEN='...' CHAT_ID='...'
OUT="$HOME/onclite-build/out" LD_LLD="$HOME/onclite-build/toolchain/usr/lib/llvm-18/bin/ld.lld" JOBS=2 ./build-onclite.sh
```

Skrip membangun `arch/arm64/boot/{Image.gz,Image.gz-dtb,SHA256SUMS}` dan `arch/arm64/boot/dts/vendor/qcom/onclite.dtb` di bawah OUT. Skrip memeriksa konfigurasi, format arm64, simbol overlay, fstab A-only dan tidak adanya modul `.ko`. Di onclite, `boot_devices` menunjuk ke `soc/7824900.sdhci`; first-stage init memakai fstab ROM untuk `vendor`.

ZIP `onclite-4.19.325-<commit>-<timestamp>.zip` hanya memuat installer AnyKernel3 dan `Image.gz-dtb`. Skrip memeriksa daftar berkas, integritas ZIP dan kesamaan payload dengan hasil build, menyimpan `.sha256`, lalu mengunggah ZIP ke Telegram dengan `BOT_TOKEN` dan `CHAT_ID`.

`split_boot; flash_boot;` memakai `magiskboot -n` saat unpack dan repack agar ramdisk terkompresi disalin apa adanya. Installer mengganti kernel beserta DTB yang menempel, menonaktifkan patch otomatis Magisk dan tidak menulis partisi DTBO atau vbmeta. Ukuran dan checksum boot berubah. Tanda tangan atau hash AVB untuk boot lama tidak dijamin valid setelah repack.

## Pemilihan perangkat keras

- Driver sentuh menunggu nama panel dari MDSS: `CSOT otm1901a` memakai GT1151Q, `boe hx8394f` memakai FocalTech. Pasangan untuk `shenchao ili9881` belum terkonfirmasi. Pembaruan firmware otomatis dan tes pabrik dinonaktifkan.
- Driver sidik jari mengikuti referensi onclite 4.9: `androidboot.fpsensor=fpc` memilih FPC1020; selain itu Goodix. Keduanya berbagi pin, sehingga hanya driver terpilih yang didaftarkan. Periksa `cat /proc/cmdline` dan `cat /proc/hwinfo` saat uji perangkat.
- Wi-Fi Prima dibangun langsung ke kernel (`PRONTO_WLAN` dan `WCNSS_CORE_PRONTO`); firmware dan HAL tetap berasal dari ROM.

## Flash ke perangkat

1. Cold backup partisi `boot` asli sebelum mencoba.
2. Verifikasi ZIP dengan `sha256sum -c nama-zip.zip.sha256` di direktori hasil build. Simulasi repack boot v1/2048 tidak menggantikan pengujian image ROM dan perangkat asli.
3. Flash ZIP AnyKernel3 lewat recovery yang mendukung sideload/install. Pemeriksaan perangkat menerima `onclite`/`onc`.
4. Jika boot gagal, pulihkan backup `boot` asli.

Sumber adaptasi:
- https://github.com/onclitedevelopment/kernel_devicetree-onclite/tree/eb23fbf63f069bce631b19ddc3822fdac2171264 (msm-4.9): DTS papan, panel, power, kamera dan periferal.
- https://github.com/LineageOS/android_kernel_xiaomi_onclite/tree/8aab452e4acd7cb9bcbd173a3db0fec443b35521 (lineage-21): GT1151Q, FocalTech, lct_tp_fm_info, AW87329, node flash PMI632 dan mincpubw. Pembaruan otomatis firmware layar sentuh dimatikan. CPU dump dan CoreSight SDM632 yang tidak memiliki referensi lengkap di tree ini dikecualikan untuk onclite.
- https://github.com/LineageOS/android_device_xiaomi_onclite/blob/lineage-21/BoardConfig.mk : Android 14 memakai Image.gz-dtb, header boot v1, halaman 2048, partisi boot 64 MiB serta DTBO terpisah. Ini bukan jaminan format Android 15–17.

## Sebelum uji perangkat

1. Cocokkan model Redmi 7, build fingerprint, versi ROM dan image asli. Simpan boot dan DTBO asli serta cadangan data. Periksa header/cmdline, ukuran, ramdisk dan metadata AVB. Jangan memakai image ROM lain.
2. Verifikasi setiap overlay DTBO terhadap DTB baru, termasuk pemilihan panel. Periksa modul vendor dan ABI, konfigurasi SELinux/BPF, firmware dan HAL. Modul 4.9 tidak bisa dipakai langsung pada 4.19. SIM tray, IR, sensor dan audio masih perlu validasi.
3. Repack salinan boot asli dengan kernel baru saja, pertahankan ramdisk dan parameter asli. Periksa hasil unpack dan batas partisi. Hanya jika bootloader mendukung dan sudah terbuka, uji sementara dengan `fastboot boot` tanpa menulis partisi. Jika tidak mendukung, berhenti. Jangan ubah DTBO atau vbmeta untuk memaksa boot.
4. Catat per build: boot, log kernel/pstore, layar, sentuhan, sidik jari, suhu, pengisian, penyimpanan, audio, kamera, SIM, Wi-Fi, Bluetooth dan suspend/resume. Bila gagal, kembali ke boot asli. Android 14, 15, 16 dan 17 belum diuji fisik.

## Uji overlay tanpa perangkat (tabel Android v0 tanpa kompresi)

```sh
gcc -shared -fPIC -include limits.h -I scripts/dtc/libfdt scripts/dtc/libfdt/fdt*.c -o "$HOME/onclite-build/libfdt.so"
python3 check-onclite-dtbo.py "$HOME/onclite-build/libfdt.so" "$HOME/onclite-build/out/arch/arm64/boot/dts/vendor/qcom/onclite.dtb" /path/to/dtbo.img
```

Setiap entri diuji terpisah. Hasil OK berarti overlay dapat diterapkan oleh libfdt, bukan bukti bootloader memilih entri yang tepat atau perangkat berfungsi.
