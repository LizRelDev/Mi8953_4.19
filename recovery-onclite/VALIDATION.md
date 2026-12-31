# Hasil build/uji 29 Desember 2026

Artifact terkirim otomatis ke Telegram, pesan **66**:

| Berkas | Ukuran | SHA-256 |
|---|---:|---|
| `onclite-rescue-ro36.img` | 39.815.168 byte | `518537ff5ae4f63577ca8977a04d282aa538ed781334a1046f38392d73635916` |
| `onclite-rescue-ro36-test.zip` | 36.491.862 byte | `a24100bc4adb8d8cad948e1102f0bebada3d93ff486f60d17656b03ea61522f3` |

Banner: `4.9.337-perf-rescue-ro36`, build `#1`/`onclite-rescue-ro`.
Ikuti [README](README.md): **ekstrak ZIP di PC, lalu `fastboot boot`; jangan flash**.

## Bukti host

- Dua metode tes native rescue lulus pada tiga konfigurasi: baseline, compat,
  compat+read-only. Layout inode tetap 4072 byte; alokasi baru 24; maksimum reader
  opt-in 36. Ukuran invalid, fitur unsupported, mount/remount/checkpoint serta
  eMMC/SD/raw ioctl diperiksa dari potongan sumber sebenarnya.
- Enam fase VM QEMU TCG lulus: `legacy`, `modern`, `baseline`, `rescue`,
  `dirty-create`, `dirty`. Fixture sepenuhnya sintetis.
- Kernel 4.9 membuat direktori/file dengan extra 24; kernel 6.8 menambahkan
  direktori/file extra 36. `dump.f2fs` independen mengonfirmasi kedua ukuran,
  inline data/dentry dan xattr.
- Baseline membaca file 24 tetapi menolak direktori 36 dengan `EUCLEAN`.
- Rescue membaca kedua jenis inode: inline file, file 8 MiB, symlink dan
  inline/external xattr. Mount yang diminta rw menjadi ro; create/remount rw ditolak.
- Hash image bersih sebelum/sesudah rescue identik:
  `eb1dc6ae72435d420cd16128efbe99ea369a4042f3034049092b5a13394c05c8`.
- Checkpoint kotor benar-benar memiliki `orphan_inodes sudden-power-off`, tanpa
  flag clean unmount. Rescue membaca file yang sama dan hash image tetap:
  `b1438306ad40007a79185234e487c9e8829bc4a7731ca56ca846b2c56f2a9ccf`.
- Image akhir dibaca ulang: DTB asli identik, header/alamat/cmdline dipertahankan,
  hanya lima pengaturan kernel berubah, 3.959 entri ramdisk identik, tiga berkas
  konfigurasi dimodifikasi dan satu helper ditambahkan. Tidak ada modul/installer.
- Roundtrip patch kernel dan adaptasi x86 lulus. Adaptasi x86 tidak mengubah
  source ARM64. Checkpatch kernel rescue, syntax Python/shell dan `git diff --check`
  lulus; 18 tes port Android sebelumnya juga lulus kembali.

Rincian/checksum/hasil VM disertakan dalam ZIP, dan tersedia di builddir
`/home/lizreldev/onclite-build/recovery-4.9/` serta workdir
`/tmp/opencode/onclite-recovery-research/`. Exit code QEMU `1` berarti guest sukses
untuk perangkat `isa-debug-exit`; runner juga mewajibkan `VM_RESULT=0`.

## Yang belum terbukti

Belum diuji boot pada HP, eMMC read-only fisik, dekripsi/FBE, ADB/USB atau boot
Android. Source F2FS di VM identik dengan source yang dibangun untuk ARM64, tetapi
VM bukan pengganti pengujian hardware. Proteksi eMMC/RPMB dapat menghalangi
keymaster; dukungan ukuran inode tidak menjamin seluruh metadata sehat.
