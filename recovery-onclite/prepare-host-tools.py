#!/usr/bin/env python3
"""Ubuntu 24.04 rootless test tooling; downloads/extracts packages, never installs."""
import hashlib
import json
import os
import pathlib
import subprocess

work = pathlib.Path(os.environ['RESCUE_WORK']).resolve()
tools = work / 'host-tools'
tools.mkdir(parents=True, exist_ok=True)
packages = ['qemu-system-x86', 'qemu-system-common', 'qemu-system-data', 'seabios',
            'f2fs-tools', 'libaio1t64', 'libfdt1', 'libibverbs1', 'librdmacm1t64',
            'libslirp0', 'liburing2', 'libpmem1', 'libndctl6', 'libdaxctl1',
            'linux-image-6.8.0-155-generic']
missing = [package for package in packages if not list(work.glob(package + '_*.deb'))]
if missing:
    subprocess.run(['apt-get', 'download'] + missing, cwd=work, check=True)
manifest = []
for package in packages:
    matches = list(work.glob(package + '_*.deb'))
    assert len(matches) == 1, 'Ambiguous package versions for ' + package
    archive = matches[0]
    subprocess.run(['dpkg-deb', '-x', str(archive), str(tools)], check=True)
    with archive.open('rb') as handle:
        manifest.append({'package': package, 'file': archive.name,
                         'sha256': hashlib.file_digest(handle, 'sha256').hexdigest()})
modules = work / 'host-kernel-modules'
modules.mkdir(exist_ok=True)
# The matching modules must already be present on this reference host.
deps = subprocess.check_output(['modprobe', '-S', '6.8.0-155-generic',
                                '--show-depends', 'f2fs'], text=True).splitlines()
for line in deps:
    assert line.startswith('insmod '), line
    path = pathlib.Path(line.split()[1])
    assert path.suffix == '.zst'
    target = modules / path.name.removesuffix('.zst')
    with target.open('wb') as output:
        subprocess.run(['zstd', '-dq', '-c', str(path)], stdout=output, check=True)
(work / 'host-tools-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
env = os.environ.copy()
env['LD_LIBRARY_PATH'] = str(tools / 'usr/lib/x86_64-linux-gnu')
env['QEMU_MODULE_DIR'] = str(tools / 'usr/lib/x86_64-linux-gnu/qemu')
subprocess.run([str(tools / 'usr/bin/qemu-system-x86_64'), '--version'], env=env, check=True)
print('Host tools extracted without root or system package installation.')
