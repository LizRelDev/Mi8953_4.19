import gzip
import hashlib
import json
import lzma
import os
import pathlib
import re
import stat
import struct
import zlib

root = pathlib.Path(os.environ['RESCUE_WORK']).resolve()
build = pathlib.Path(os.environ['RESCUE_BUILD']).resolve()
original = (root / 'OrangeFox-R12.0_1-Stable-onclite.img').read_bytes()
kernel_image = build / 'out-arm64/arch/arm64/boot/Image.gz'
kernel = kernel_image.read_bytes() + (root / 'original-dtb').read_bytes()
raw = zlib.decompress(kernel_image.read_bytes(), 31)
banner = re.search(rb'Linux version [^\0\n]+', raw).group().decode()
assert 'rescue-ro36' in banner
config = zlib.decompress(raw[raw.index(b'IKCFG_ST') + 8:], 31).decode()
for name in ('ONCLITE_RESCUE_READONLY', 'F2FS_FS_COMPAT_36B'):
    assert 'CONFIG_' + name + '=y\n' in config
(root / 'rescue-shipped.config').write_text(config)

entries = []
pos = 0
data = (root / 'original.cpio').read_bytes()
changed = []
while data[pos:pos + 6] == b'070701':
    fields = [int(data[pos + 6 + i * 8:pos + 14 + i * 8], 16) for i in range(13)]
    pos += 110
    name = data[pos:pos + fields[11] - 1].decode()
    pos = (pos + fields[11] + 3) & ~3
    content = data[pos:pos + fields[6]]
    pos = (pos + fields[6] + 3) & ~3
    if name == 'TRAILER!!!':
        break
    previous = content
    if name == 'system/etc/recovery.fstab':
        lines = []
        for line in content.decode().splitlines():
            if line.startswith('/dev/'):
                words = line.split()
                if len(words) >= 5 and words[2] in ('f2fs', 'ext4'):
                    words[3] = 'ro,nosuid,nodev,noatime'
                    words[3] += ',norecovery,background_gc=off' if words[2] == 'f2fs' else ',noload'
                    words[4] = ','.join(flag for flag in words[4].split(',')
                                        if flag not in ('check', 'formattable', 'quota', 'discard'))
                    line = ' '.join(words)
            lines.append(line)
        content = ('\n'.join(lines) + '\n').encode()
    elif name == 'system/etc/twrp.flags':
        lines = []
        for line in content.decode().splitlines():
            if line.startswith('/') and '/dev/block/' in line and 'mmcblk1' not in line and '/dev/block/sda' not in line:
                line = line.replace('fsflags="discard"', 'fsflags="ro,noload"')
                if line.startswith('/persist '):
                    line = line.replace('fsflags="ro"', 'fsflags="ro,noload"')
                line = line.replace('flashimg=1', 'flashimg=0')
                line = line.replace(';wipeingui', '').replace(';wipeduringfactoryreset', '')
                if line.startswith('/cache'):
                    line = '# Rescue cache is RAM-backed; no cache partition mount.'
            lines.append(line)
        content = ('\n'.join(lines) + '\n').encode()
    elif name == 'system/etc/init/hw/init.rc':
        text = content.decode()
        assert '    symlink /data/cache /cache\n' in text
        text = text.replace('    symlink /data/cache /cache\n',
                            '    mkdir /cache\n    mount tmpfs tmpfs /cache\n')
        content = text.encode()
    if previous != content:
        changed.append(name)
    entries.append((name, fields, content))

fields = [len(entries) + 1, stat.S_IFREG | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0]
entries.append(('sbin/onclite-rescue-check', fields,
                (pathlib.Path(__file__).resolve().parent / 'rescue-check.sh').read_bytes()))
changed.append('sbin/onclite-rescue-check')
entries.append(('TRAILER!!!', [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0], b''))
cpio = bytearray()
for name, fields, content in entries:
    encoded = name.encode() + b'\0'
    fields[6], fields[11] = len(content), len(encoded)
    cpio.extend(b'070701' + ''.join('%08x' % x for x in fields).encode() + encoded)
    cpio.extend(b'\0' * (-len(cpio) % 4))
    cpio.extend(content)
    cpio.extend(b'\0' * (-len(cpio) % 4))
(root / 'rescue.cpio').write_bytes(cpio)
ramdisk = lzma.compress(cpio, format=lzma.FORMAT_ALONE, preset=6)
assert len(ramdisk) < 20 * 1024 * 1024
assert lzma.decompress(ramdisk) == cpio
header = bytearray(original[:2048])
assert struct.unpack_from('<I', header, 40)[0] == 0
assert struct.unpack_from('<I', header, 36)[0] == 2048
assert struct.unpack_from('<I', header, 24)[0] == 0, 'Unexpected second-stage payload'
struct.pack_into('<I', header, 8, len(kernel))
struct.pack_into('<I', header, 16, len(ramdisk))
identity = hashlib.sha1()
for payload in (kernel, ramdisk, b''):
    identity.update(payload)
    identity.update(struct.pack('<I', len(payload)))
header[576:608] = identity.digest() + b'\0' * 12

def align(payload):
    return payload + b'\0' * (-len(payload) % 2048)

packed = bytes(header) + align(kernel) + align(ramdisk)
image_path = build / 'onclite-rescue-ro36.img'
image_path.write_bytes(packed)
report = {
    'base_url': 'https://sourceforge.net/projects/naze-release/files/recovery/onc/OrangeFox-R12.0_1-Stable-onclite.img/',
    'base_sha256': hashlib.sha256(original).hexdigest(), 'header_version': 0, 'pagesize': 2048,
    'output': str(image_path), 'output_bytes': len(packed),
    'output_sha256': hashlib.sha256(packed).hexdigest(), 'kernel_banner': banner,
    'base_dtb_sha256': hashlib.sha256((root / 'original-dtb').read_bytes()).hexdigest(),
    'base_dtb_unchanged': True, 'ramdisk_modified_files': changed,
    'ramdisk_compression': 'lzma (same format as original)', 'ramdisk_bytes': len(ramdisk),
    'cpio_entries': len(entries) - 1, 'usage': 'fastboot boot only; do not flash',
    'limits': ['No device boot or FBE key-unlock test', 'No guarantee all filesystem metadata is healthy',
               'No filesystem conversion or repair', 'eMMC write protection can prevent keymaster/RPMB operations',
               'A clean checkpoint view can omit unreplayed last writes']
}
(build / 'rescue-image-validation.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
