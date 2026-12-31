#!/usr/bin/env python3
"""Download verified recovery inputs into a NEW build tree; never touch a device."""
import hashlib
import json
import lzma
import os
import pathlib
import struct
import subprocess
import tarfile
import urllib.request
import zlib

here = pathlib.Path(__file__).resolve().parent
work = pathlib.Path(os.environ['RESCUE_WORK']).resolve()
build = pathlib.Path(os.environ['RESCUE_BUILD']).resolve()
commit = '6b32016a25077005a7f5a5b963ef4361ea0af29f'
source = build / ('android_kernel_xiaomi_onclite-' + commit)
if source.exists():
    raise SystemExit('Refusing to overwrite an existing source tree: ' + str(source))
work.mkdir(parents=True, exist_ok=True)
build.mkdir(parents=True, exist_ok=True)


def download(url, target, sha256):
    if not target.exists():
        with urllib.request.urlopen(url, timeout=120) as response, target.open('xb') as output:
            while block := response.read(1024 * 1024):
                output.write(block)
    actual = hashlib.file_digest(target.open('rb'), 'sha256').hexdigest()
    if actual != sha256:
        raise SystemExit('SHA256 mismatch (file retained for inspection): ' + str(target))
    return actual


archive = build / 'source.tar.gz'
source_sha = download('https://codeload.github.com/LineageOS/android_kernel_xiaomi_onclite/tar.gz/' + commit,
                      archive, 'bd07d88c6bbb5a5883026a50e93aff95466f92354b660be6227bc9cc3975b41e')
image = work / 'OrangeFox-R12.0_1-Stable-onclite.img'
image_sha = download('https://downloads.sourceforge.net/project/naze-release/recovery/onc/' + image.name,
                     image, '060aa7ca8581d0a2578ffdabce111cb88c791fb80d3f14ec119b78fd21fac9a8')
with tarfile.open(archive) as tf:
    tf.extractall(build, filter='data')
subprocess.run(['patch', '--batch', '-p1', '-i', str(here / 'kernel-4.9-ro36.patch')],
               cwd=source, check=True)
data = image.read_bytes()
assert data[:8] == b'ANDROID!'
kernel_size, ramdisk_size = struct.unpack_from('<I', data, 8)[0], struct.unpack_from('<I', data, 16)[0]
page = struct.unpack_from('<I', data, 36)[0]
assert page == 2048 and struct.unpack_from('<I', data, 40)[0] == 0
kernel = data[page:page + kernel_size]
ramdisk_start = page + ((kernel_size + page - 1) // page) * page
ramdisk = data[ramdisk_start:ramdisk_start + ramdisk_size]
inflate = zlib.decompressobj(31)
raw = inflate.decompress(kernel)
dtb = inflate.unused_data
assert dtb[:4] == bytes.fromhex('d00dfeed')
config_start = raw.index(b'IKCFG_ST') + 8
config = zlib.decompress(raw[config_start:], 31)
for name, payload in (('original-kernel', kernel), ('original-dtb', dtb),
                      ('original-ramdisk', ramdisk), ('original.config', config),
                      ('original.cpio', lzma.decompress(ramdisk))):
    target = work / name
    if target.exists() and target.read_bytes() != payload:
        raise SystemExit('Refusing to overwrite different input: ' + str(target))
    target.write_bytes(payload)
manifest = {'source_commit': commit, 'source_sha256': source_sha, 'base_image_sha256': image_sha,
            'dtb_sha256': hashlib.sha256(dtb).hexdigest(),
            'patch_sha256': hashlib.sha256((here / 'kernel-4.9-ro36.patch').read_bytes()).hexdigest()}
(work / 'input-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
print(json.dumps(manifest, indent=2))
