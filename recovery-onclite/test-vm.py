#!/usr/bin/env python3
"""Run synthetic mixed-inode mount tests in rootless QEMU, not on phone storage.

Host prerequisites live in $RESCUE_WORK/host-tools. Download/extract Debian/Ubuntu
QEMU, SeaBIOS, f2fs-tools and their runtime dependencies without installing them.
The modern kernel/module reference used here is Ubuntu 6.8.0-155-generic.
"""
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

here = pathlib.Path(__file__).resolve().parent
work = pathlib.Path(os.environ['RESCUE_WORK']).resolve()
build = pathlib.Path(os.environ['RESCUE_BUILD']).resolve()
source = build / 'android_kernel_xiaomi_onclite-6b32016a25077005a7f5a5b963ef4361ea0af29f'
test = build / 'x86-test-source'
out = build / 'out-x86'
tools = work / 'host-tools'
f2fs_files = ('fs/f2fs/Kconfig', 'fs/f2fs/f2fs.h', 'fs/f2fs/inode.c',
              'fs/f2fs/super.c', 'fs/f2fs/checkpoint.c', 'include/linux/f2fs_fs.h')
if not test.exists():
    # Save disk space, but break every hardlink that the x86-only patch will edit.
    shutil.copytree(source, test, copy_function=os.link)
    patch = here / 'x86-test-only-build-fixes.patch'
    for name in re.findall(r'^--- a/(.*)$', patch.read_text(), re.MULTILINE):
        target = test / name
        temporary = target.with_suffix('.x86-private')
        shutil.copyfile(target, temporary)
        os.replace(temporary, target)
    subprocess.run(['patch', '--batch', '-p1', '-i', str(patch)], cwd=test, check=True)
for name in f2fs_files:
    assert (source / name).read_bytes() == (test / name).read_bytes(), name
out.mkdir(exist_ok=True)
shutil.copyfile(here / 'x86-baseline.config', out / '.config')
args = ['make', 'ARCH=x86_64', 'O=' + str(out), 'CC=gcc', 'HOSTCC=gcc',
        'KCFLAGS=-Wno-error=use-after-free -Wno-error=implicit-function-declaration']


def compile_kernel(mode):
    with (build / ('build-vm-' + mode + '.log')).open('w') as log:
        subprocess.run(args + ['olddefconfig'], cwd=test, stdout=log,
                       stderr=subprocess.STDOUT, check=True)
        subprocess.run(args + ['-j' + os.environ.get('JOBS', '2'), 'bzImage'], cwd=test,
                       stdout=log, stderr=subprocess.STDOUT, check=True)
    shutil.copyfile(out / 'arch/x86/boot/bzImage', work / (mode + '-bzImage'))
    shutil.copyfile(out / '.config', work / (mode + '-vm.config'))


def vm(phase):
    subprocess.run([sys.executable, '-B', str(here / 'run-vm.py'), phase], check=True)


compile_kernel('baseline')
subprocess.run(['gcc', '-static', '-O2', '-Wall', '-Wextra', '-Werror',
                str(here / 'fixture.c'), '-o', str(work / 'fixture')], check=True)
image = work / 'mixed-inodes.f2fs'
marker = work / 'SYNTHETIC-FIXTURE-ONLY'
if image.exists() and (not marker.exists() or marker.read_text() != 'onclite-ro36-synthetic\n'):
    raise SystemExit('Refusing to replace an unmarked existing filesystem image: ' + str(image))
assert image.parent == work and not image.is_symlink()
marker.write_text('onclite-ro36-synthetic\n')
with image.open('wb') as handle:
    handle.truncate(256 * 1024 * 1024)
subprocess.run([str(tools / 'sbin/mkfs.f2fs'), '-f', '-t', '0', '-O',
                'extra_attr,inode_checksum,flexible_inline_xattr,inode_crtime', str(image)], check=True)
vm('legacy')
vm('modern')
vm('baseline')
subprocess.run([str(test / 'scripts/config'), '--file', str(out / '.config'),
                '--enable', 'ONCLITE_RESCUE_READONLY', '--set-str', 'LOCALVERSION',
                '-f2fs-rescue36'], check=True)
compile_kernel('rescue')
vm('rescue')

# Read back the real on-disk inode sizes using an independent userspace reader.
records = []
for phase, expected in (('legacy', 24), ('modern', 36)):
    text = (work / (phase + '-vm.log')).read_text()
    matches = re.findall(r'INODE (/mnt/' + phase + r'(?:/[^\s]+)?) (\d+)', text)
    assert len(matches) >= 3
    for path, ino in dict(matches).items():
        result = subprocess.run([str(tools / 'sbin/dump.f2fs'), '-i', ino, str(image)],
                                cwd=work, input='n\n', text=True, capture_output=True, check=True)
        dump = result.stdout + result.stderr
        (work / ('dump-' + phase + '-' + ino + '.log')).write_text(dump)
        size = int(re.search(r'i_extra_isize\s+\[0x\s*([0-9a-f]+)', dump)[1], 16)
        assert size == expected, (path, size)
        inline = int(re.search(r'i_inline\s+\[0x\s*([0-9a-f]+)', dump)[1], 16)
        if path.endswith('/inline.txt'):
            assert inline & 2, 'Inline-data fixture was not inline'
        if path == '/mnt/' + phase:
            assert inline & 4, 'Inline-dentry fixture was not inline'
        records.append({'path': path, 'ino': int(ino), 'extra_isize': size, 'i_inline': inline})
(work / 'fixture-inode-verification.json').write_text(json.dumps(records, indent=2) + '\n')

# A checkpoint containing an open-unlinked orphan must also remain unchanged.
vm('dirty-create')
dirty_dump = subprocess.run([str(tools / 'sbin/dump.f2fs'), '-i', '3', str(image)],
                            cwd=work, input='n\n', text=True, capture_output=True, check=True)
dirty_text = dirty_dump.stdout + dirty_dump.stderr
(work / 'dirty-checkpoint-dump.log').write_text(dirty_text)
state = re.search(r'Info: checkpoint state = ([^\n]+)', dirty_text)[1]
assert 'orphan' in state.lower() and 'unmount' not in state.lower(), state
vm('dirty')
manifest = {'passed': True, 'fixture_is_synthetic': True, 'phone_tested': False,
            'phases': ['legacy', 'modern', 'baseline', 'rescue', 'dirty-create', 'dirty'],
            'inode_records': records,
            'dirty_checkpoint_state': state,
            'x86_only_patch_sha256': hashlib.sha256((here / 'x86-test-only-build-fixes.patch').read_bytes()).hexdigest(),
            'f2fs_source_sha256': {name: hashlib.sha256((source / name).read_bytes()).hexdigest()
                                  for name in f2fs_files}}
(work / 'vm-test-summary.json').write_text(json.dumps(manifest, indent=2) + '\n')
print('All synthetic F2FS mount tests passed; no phone boot/decryption claim.')
