#!/usr/bin/env python3
"""Independently inspect both boot images, kernel configs, and every CPIO member."""
import hashlib
import json
import lzma
import os
import pathlib
import re
import stat
import struct
import zlib

here = pathlib.Path(__file__).resolve().parent
work = pathlib.Path(os.environ['RESCUE_WORK']).resolve()
build = pathlib.Path(os.environ['RESCUE_BUILD']).resolve()
source = build / 'android_kernel_xiaomi_onclite-6b32016a25077005a7f5a5b963ef4361ea0af29f'


def unpack(data):
    assert data[:8] == b'ANDROID!'
    size, ramdisk_size, second_size = [struct.unpack_from('<I', data, n)[0] for n in (8, 16, 24)]
    page, version = struct.unpack_from('<II', data, 36)
    assert page == 2048 and version == 0 and second_size == 0
    start = page + (size + page - 1) // page * page
    return data[:page], data[page:page + size], data[start:start + ramdisk_size]


def cpio(data):
    entries, pos = {}, 0
    while data[pos:pos + 6] == b'070701':
        h = [int(data[pos + 6 + n * 8:pos + 14 + n * 8], 16) for n in range(13)]
        pos += 110
        name = data[pos:pos + h[11] - 1].decode()
        pos = (pos + h[11] + 3) & ~3
        content = data[pos:pos + h[6]]
        pos = (pos + h[6] + 3) & ~3
        if name == 'TRAILER!!!':
            return entries
        assert name not in entries, 'Duplicate CPIO name: ' + name
        entries[name] = (h[1], h[2], h[3], content)
    raise AssertionError('Missing CPIO trailer')


def config(raw):
    text = zlib.decompress(raw[raw.index(b'IKCFG_ST') + 8:], 31).decode()
    return dict(re.findall(r'^(CONFIG_\w+)=(.*)$', text, re.MULTILINE))


original = (work / 'OrangeFox-R12.0_1-Stable-onclite.img').read_bytes()
image = (build / 'onclite-rescue-ro36.img').read_bytes()
assert hashlib.sha256(original).hexdigest() == '060aa7ca8581d0a2578ffdabce111cb88c791fb80d3f14ec119b78fd21fac9a8'
old_h, old_k, old_r = unpack(original)
new_h, new_k, new_r = unpack(image)
header_changes = {i for i, (a, b) in enumerate(zip(old_h, new_h)) if a != b}
assert header_changes <= set(range(8, 12)) | set(range(16, 20)) | set(range(576, 608))
identity = hashlib.sha1()
for payload in (new_k, new_r, b''):
    identity.update(payload)
    identity.update(struct.pack('<I', len(payload)))
assert new_h[576:608] == identity.digest() + b'\0' * 12
old_z, new_z = zlib.decompressobj(31), zlib.decompressobj(31)
old_raw, new_raw = old_z.decompress(old_k), new_z.decompress(new_k)
assert old_z.eof and new_z.eof
assert old_z.unused_data == new_z.unused_data == (work / 'original-dtb').read_bytes()
old_cfg, new_cfg = config(old_raw), config(new_raw)
changes = {name: [old_cfg.get(name, 'n'), new_cfg.get(name, 'n')]
           for name in old_cfg.keys() | new_cfg.keys() if old_cfg.get(name, 'n') != new_cfg.get(name, 'n')}
assert changes == {
    'CONFIG_DEBUG_INFO': ['y', 'n'], 'CONFIG_LOCALVERSION': ['"-perf"', '"-perf-rescue-ro36"'],
    'CONFIG_LOCALVERSION_AUTO': ['y', 'n'], 'CONFIG_F2FS_FS_COMPAT_36B': ['n', 'y'],
    'CONFIG_ONCLITE_RESCUE_READONLY': ['n', 'y']}, changes
entries_old, entries_new = cpio(lzma.decompress(old_r)), cpio(lzma.decompress(new_r))
assert set(entries_new) - set(entries_old) == {'sbin/onclite-rescue-check'}
assert not set(entries_old) - set(entries_new)
modified = {name for name in entries_old if entries_old[name] != entries_new[name]}
assert modified == {'system/etc/recovery.fstab', 'system/etc/twrp.flags', 'system/etc/init/hw/init.rc'}
for name in modified:
    assert entries_old[name][:3] == entries_new[name][:3], 'Changed file ownership/mode: ' + name
assert entries_new['sbin/onclite-rescue-check'][3] == (here / 'rescue-check.sh').read_bytes()
assert not any(name.endswith('.ko') for name in entries_new)
fstab = entries_new['system/etc/recovery.fstab'][3].decode()
for line in fstab.splitlines():
    fields = line.split()
    if len(fields) >= 5 and fields[0].startswith('/dev/') and fields[2] in ('f2fs', 'ext4'):
        assert fields[3].startswith('ro,')
        assert 'norecovery' in fields[3] if fields[2] == 'f2fs' else 'noload' in fields[3]
        assert not {'check', 'formattable', 'quota'} & set(fields[4].split(','))
init = entries_new['system/etc/init/hw/init.rc'][3]
assert b'mount tmpfs tmpfs /cache\n' in init and b'symlink /data/cache /cache' not in init
assert len(image) <= len(original)

source_hashes = {}
for path in ('fs/f2fs/f2fs.h', 'fs/f2fs/inode.c', 'fs/f2fs/super.c',
             'fs/f2fs/checkpoint.c', 'include/linux/f2fs_fs.h'):
    source_hashes[path] = hashlib.sha256((source / path).read_bytes()).hexdigest()
vm_results = {}
for phase in ('legacy', 'modern', 'baseline', 'rescue', 'dirty'):
    record = json.loads((work / (phase + '-vm-result.json')).read_text())
    assert record['qemu_returncode'] == 1  # isa-debug-exit: (guest_status << 1) | 1
    if phase in ('baseline', 'rescue', 'dirty'):
        assert record['unchanged'] is True
    if phase in ('rescue', 'dirty'):
        assert record['f2fs_source_sha256'] == source_hashes, 'Guest used different F2FS source'
    vm_results[phase] = record
report = {'passed': True, 'image_sha256': hashlib.sha256(image).hexdigest(), 'image_bytes': len(image),
          'kernel_sha256': hashlib.sha256(new_k).hexdigest(),
          'dtb_sha256': hashlib.sha256(new_z.unused_data).hexdigest(), 'dtb_unchanged': True,
          'config_changes': changes, 'ramdisk_modified': sorted(modified),
          'ramdisk_untouched_entries': len(entries_old) - len(modified),
          'f2fs_source_sha256': source_hashes, 'vm_results': vm_results,
          'device_boot_tested': False, 'data_decryption_tested': False,
          'not_an_android_bootloop_fix': True}
(build / 'rescue-image-audit.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({key: value for key, value in report.items() if key not in ('vm_results',)}, indent=2))
