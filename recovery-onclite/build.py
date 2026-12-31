#!/usr/bin/env python3
"""Build, validate, package, and upload the diagnostic recovery (never flash it)."""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile

here = pathlib.Path(__file__).resolve().parent
repo = here.parent
work = pathlib.Path(os.environ['RESCUE_WORK']).resolve()
build = pathlib.Path(os.environ['RESCUE_BUILD']).resolve()
source = build / 'android_kernel_xiaomi_onclite-6b32016a25077005a7f5a5b963ef4361ea0af29f'
out = build / 'out-arm64'
out.mkdir(exist_ok=True)
for name in ('BOT_TOKEN', 'CHAT_ID'):
    if not os.environ.get(name):
        raise SystemExit(name + ' is required; no successful device build is left unshipped')
env = os.environ.copy()
env.update(KBUILD_BUILD_USER='LizRelDev', KBUILD_BUILD_HOST='onclite-rescue-ro',
           KBUILD_BUILD_VERSION='1',
           KBUILD_BUILD_TIMESTAMP='Tue Dec 29 13:00:00 UTC 2026')
build_env = {key: value for key, value in env.items() if key not in ('BOT_TOKEN', 'CHAT_ID')}
shutil.copyfile(work / 'original.config', out / '.config')
subprocess.run([str(source / 'scripts/config'), '--file', str(out / '.config'),
                '--enable', 'ONCLITE_RESCUE_READONLY', '--disable', 'DEBUG_INFO',
                '--disable', 'LOCALVERSION_AUTO', '--set-str', 'LOCALVERSION',
                '-perf-rescue-ro36'], check=True)
ld = os.environ.get('LD_LLD', 'ld.lld-18')
args = ['make', 'ARCH=arm64', 'O=' + str(out), 'LLVM=1', 'CC=clang-18', 'LD=' + ld,
        'AR=llvm-ar-18', 'NM=llvm-nm-18', 'OBJCOPY=llvm-objcopy-18', 'OBJDUMP=llvm-objdump-18',
        'STRIP=llvm-strip-18', 'CLANG_TRIPLE=aarch64-linux-gnu-', 'CROSS_COMPILE=aarch64-linux-gnu-',
        'CROSS_COMPILE_ARM32=arm-linux-gnueabi-', 'HOSTCC=gcc', 'HOSTCXX=g++']
subprocess.run(args + ['olddefconfig'], cwd=source, env=build_env, check=True)
subprocess.run([sys.executable, '-B', str(repo / 'test-onclite-rescue.py'), str(source)],
               env=build_env, check=True)
subprocess.run(args + ['-j' + os.environ.get('JOBS', '2'), 'Image.gz'],
               cwd=source, env=build_env, check=True)
subprocess.run([sys.executable, '-B', str(here / 'pack-rescue.py')], env=build_env, check=True)
subprocess.run([sys.executable, '-B', str(here / 'validate-image.py')], env=build_env, check=True)

image = build / 'onclite-rescue-ro36.img'
sha = hashlib.sha256(image.read_bytes()).hexdigest()
(build / 'onclite-rescue-ro36.img.sha256').write_text(sha + '  ' + image.name + '\n')
bundle = build / 'onclite-rescue-ro36-test.zip'
files = [(image, image.name), (build / 'onclite-rescue-ro36.img.sha256', 'SHA256SUMS'),
         (here / 'README.md', 'BACA-DULU.md'),
         (build / 'rescue-image-validation.json', 'rescue-image-validation.json'),
         (build / 'rescue-image-audit.json', 'rescue-image-audit.json'),
         (here / 'kernel-4.9-ro36.patch', 'kernel-4.9-ro36.patch'),
         (here / 'rescue-check.sh', 'rescue-check.sh')]
for name in ('legacy', 'modern', 'baseline', 'rescue', 'dirty-create', 'dirty'):
    for suffix in ('-vm.log', '-vm-result.json'):
        path = work / (name + suffix)
        if path.exists():
            files.append((path, 'tests/' + path.name))
for name in ('input-manifest.json', 'vm-test-summary.json', 'fixture-inode-verification.json'):
    files.append((work / name, 'tests/' + name))
with zipfile.ZipFile(bundle, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as output:
    for path, name in files:
        output.write(path, name)
with zipfile.ZipFile(bundle) as output:
    assert output.testzip() is None
    assert not any(n.startswith('META-INF/') for n in output.namelist())
    assert hashlib.sha256(output.read(image.name)).hexdigest() == sha
caption = ('Onclite recovery diagnostik RO36 (basis OrangeFox R12.0_1/kernel 4.9.337).\n'
           'Ekstrak ZIP di PC; BUKAN ZIP installer. Uji: fastboot boot onclite-rescue-ro36.img\n'
           'JANGAN flash/wipe/repair. eMMC read-only; DTB asli, DTBO/vbmeta tidak disentuh.\n'
           'Tujuan: baca inode 24/36 byte & ambil log /data/xgsi. Bukan jaminan boot Android/dekripsi.\n'
           'SHA256 IMG: ' + sha)
# Keep credentials and complete Telegram responses out of command arguments/logs.
boundary = '----onclite-rescue-upload-20261229'
body = bytearray()
for name, value in (('chat_id', env['CHAT_ID']), ('caption', caption)):
    body.extend(('--' + boundary + '\r\nContent-Disposition: form-data; name="' + name +
                 '"\r\n\r\n' + value + '\r\n').encode())
body.extend(('--' + boundary + '\r\nContent-Disposition: form-data; name="document"; filename="' +
             bundle.name + '"\r\nContent-Type: application/zip\r\n\r\n').encode())
body.extend(bundle.read_bytes())
body.extend(('\r\n--' + boundary + '--\r\n').encode())
request = urllib.request.Request('https://api.telegram.org/bot' + env['BOT_TOKEN'] + '/sendDocument',
                                 data=bytes(body), headers={'Content-Type':
                                 'multipart/form-data; boundary=' + boundary}, method='POST')
try:
    with urllib.request.urlopen(request, timeout=300) as response:
        result = json.load(response)
except (urllib.error.URLError, TimeoutError):
    raise SystemExit('Telegram upload failed; local bundle retained. No credentials were logged.') from None
if result.get('ok') is not True:
    raise SystemExit('Telegram rejected the upload; local bundle retained')
receipt = {'ok': True, 'message_id': result['result']['message_id'],
           'bundle': bundle.name, 'bundle_bytes': bundle.stat().st_size,
           'bundle_sha256': hashlib.sha256(bundle.read_bytes()).hexdigest(), 'image_sha256': sha}
(build / 'telegram-rescue-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
print(json.dumps(receipt, indent=2))
