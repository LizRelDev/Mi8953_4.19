import gzip
import hashlib
import json
import os
import pathlib
import shutil
import stat
import struct
import subprocess
import sys

root = pathlib.Path(os.environ['RESCUE_WORK']).resolve()
phase = sys.argv[1]
tools = root / 'host-tools'
image = root / 'mixed-inodes.f2fs'


def cpio(entries):
    out = bytearray()
    for index, (name, data, mode) in enumerate(entries + [('TRAILER!!!', b'', 0)]):
        encoded = name.encode() + b'\0'
        fields = [index + 1, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(encoded), 0]
        out.extend(b'070701' + ''.join('%08x' % x for x in fields).encode())
        out.extend(encoded)
        out.extend(b'\0' * (-len(out) % 4))
        out.extend(data)
        out.extend(b'\0' * (-len(out) % 4))
    return bytes(out)


module_cmd = ''
entries = [('bin', b'', stat.S_IFDIR | 0o755), ('dev', b'', stat.S_IFDIR | 0o755),
           ('proc', b'', stat.S_IFDIR | 0o755), ('sys', b'', stat.S_IFDIR | 0o755),
           ('mnt', b'', stat.S_IFDIR | 0o755), ('tmp', b'', stat.S_IFDIR | 0o1777),
           ('bin/busybox', pathlib.Path('/bin/busybox').read_bytes(), stat.S_IFREG | 0o755),
           ('fixture', (root / 'fixture').read_bytes(), stat.S_IFREG | 0o755),
           ('bin/sh', b'busybox', stat.S_IFLNK | 0o777)]
if phase in ('modern', 'dirty-create'):
    kernel = tools / 'boot/vmlinuz-6.8.0-155-generic'
    deps = subprocess.check_output(['modprobe', '-S', '6.8.0-155-generic',
                                    '--show-depends', 'f2fs'], text=True).splitlines()
    for line in deps:
        name = pathlib.Path(line.split()[1]).name.removesuffix('.zst')
        entries.append((name, (root / 'host-kernel-modules' / name).read_bytes(), stat.S_IFREG | 0o644))
        module_cmd += '/bin/busybox insmod /' + name + '\n'
else:
    kernel = root / ('baseline-bzImage' if phase in ('legacy', 'baseline') else 'rescue-bzImage')

common = '''#!/bin/sh
export PATH=/bin
/bin/busybox --install -s /bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
echo VM_PHASE={phase}
{modules}
'''.format(phase=phase, modules=module_cmd)
if phase == 'legacy':
    body = '''mount -t f2fs -o inline_xattr,inline_data,inline_dentry /dev/vda /mnt &&
/fixture create /mnt/legacy && sync && umount /mnt
'''
elif phase == 'modern':
    body = '''mount -t f2fs -o inline_xattr,inline_data,inline_dentry /dev/vda /mnt &&
/fixture verify /mnt/legacy && /fixture create /mnt/modern &&
/fixture verify /mnt/modern && sync && umount /mnt
'''
elif phase == 'baseline':
    body = '''mount -t f2fs -o ro,norecovery /dev/vda /mnt &&
/fixture verify /mnt/legacy &&
/fixture reject36 /mnt/modern && umount /mnt
'''
elif phase in ('rescue', 'dirty'):
    body = '''mount -t f2fs -o rw /dev/vda /mnt &&
grep ' /mnt ' /proc/mounts &&
/fixture verify /mnt/legacy && /fixture verify /mnt/modern &&
/fixture readonly /mnt && umount /mnt
'''
elif phase == 'dirty-create':
    body = '''mount -t f2fs -o inline_xattr,inline_data,inline_dentry /dev/vda /mnt &&
/fixture verify /mnt/legacy && /fixture verify /mnt/modern &&
echo orphan-test > /mnt/orphan-held-open &&
exec 3</mnt/orphan-held-open && rm /mnt/orphan-held-open && sync &&
echo DIRTY_CHECKPOINT_WITH_ORPHAN_CREATED_NO_UNMOUNT
'''
else:
    raise SystemExit('phase must be legacy, modern, baseline or rescue')
script = common + body + '''
result=$?
echo VM_RESULT=$result
/fixture exit "$result"
poweroff -f
'''
entries.append(('init', script.encode(), stat.S_IFREG | 0o755))
initrd = root / (phase + '-initramfs.gz')
initrd.write_bytes(gzip.compress(cpio(entries), mtime=0))
with image.open('rb') as handle:
    before = hashlib.file_digest(handle, 'sha256').hexdigest()
env = os.environ.copy()
env['LD_LIBRARY_PATH'] = str(tools / 'usr/lib/x86_64-linux-gnu')
env['QEMU_MODULE_DIR'] = str(tools / 'usr/lib/x86_64-linux-gnu/qemu')
args = [str(tools / 'usr/bin/qemu-system-x86_64'), '-accel', 'tcg', '-m', '768',
        '-smp', '2', '-nographic', '-no-reboot', '-nic', 'none', '-vga', 'none',
        '-device', 'isa-debug-exit,iobase=0xf4,iosize=0x04',
        '-L', str(tools / 'usr/share/qemu'), '-bios', str(tools / 'usr/share/seabios/bios-256k.bin'),
        '-kernel', str(kernel), '-initrd', str(initrd), '-append',
        'console=ttyS0 rdinit=/init panic=1 nokaslr quiet', '-drive',
        'file=' + str(image) + ',format=raw,if=virtio,cache=writeback']
result = subprocess.run(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        timeout=180)
log = result.stdout.decode(errors='replace')
(root / (phase + '-vm.log')).write_text(log)
print(log[-16000:])
assert result.returncode == 1, result.returncode  # isa-debug-exit encodes guest success as 1
assert 'VM_RESULT=0' in log, 'Guest test failed'
with image.open('rb') as handle:
    after = hashlib.file_digest(handle, 'sha256').hexdigest()
if phase in ('baseline', 'rescue', 'dirty'):
    assert before == after, 'Read-only test changed the filesystem image'
record = {'phase': phase, 'qemu_returncode': result.returncode, 'image_sha256_before': before,
          'image_sha256_after': after, 'unchanged': before == after,
          'kernel_sha256': hashlib.sha256(kernel.read_bytes()).hexdigest()}
if phase in ('rescue', 'dirty'):
    source = pathlib.Path(os.environ['RESCUE_BUILD']) / 'android_kernel_xiaomi_onclite-6b32016a25077005a7f5a5b963ef4361ea0af29f'
    record['f2fs_source_sha256'] = {
        path: hashlib.sha256((source / path).read_bytes()).hexdigest()
        for path in ('fs/f2fs/f2fs.h', 'fs/f2fs/inode.c', 'fs/f2fs/super.c',
                     'fs/f2fs/checkpoint.c', 'include/linux/f2fs_fs.h')}
(root / (phase + '-vm-result.json')).write_text(json.dumps(record, indent=2) + '\n')
print(json.dumps(record, indent=2))
