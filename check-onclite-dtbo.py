#!/usr/bin/env python3
"""Check Android DT table entries independently without modifying the inputs."""
import ctypes as c
import pathlib, struct, sys
if len(sys.argv) != 4:
    sys.exit('usage: check-onclite-dtbo.py libfdt.so onclite.dtb dtbo.img')
lib = c.CDLL(str(pathlib.Path(sys.argv[1]).resolve()))
lib.fdt_strerror.restype = c.c_char_p
base, table = [pathlib.Path(p).read_bytes() for p in sys.argv[2:]]
magic, size, hdr, entry, count, start, page, version = struct.unpack_from('>8I', table)
if not (magic == 0xd7b7ab1e and version == 0 and 32 <= hdr <= start and entry >= 32 and 0 < count <= 4096 and start+entry*count <= size <= len(table)):
    sys.exit('Invalid or unsupported Android DT table (requires uncompressed v0)')
def valid(buf):
    return len(buf) >= 40 and struct.unpack_from('>II',buf) == (0xd00dfeed, len(buf)) and lib.fdt_check_header(buf) == 0
if not valid(base): sys.exit('Invalid base DTB')
failed = False
for i in range(count):
    n, off, ident, rev = struct.unpack_from('>4I', table, start+i*entry)
    overlay = table[off:off+n]
    if off < start+count*entry or off+n > size or not valid(overlay): sys.exit('Invalid overlay %d'%i)
    dst = c.create_string_buffer(len(base)+n+65536)
    rc = lib.fdt_open_into(base,dst,len(dst))
    if not rc: rc = lib.fdt_overlay_apply(dst,c.create_string_buffer(overlay))
    print(i,hex(ident),hex(rev),lib.fdt_strerror(rc).decode() if rc else 'OK')
    failed |= bool(rc)
sys.exit(int(failed))
