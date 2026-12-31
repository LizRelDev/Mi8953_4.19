#!/usr/bin/env python3
"""Test F2FS inode-size compatibility without mounting or writing a filesystem.

Usage: python3 -B test-onclite-f2fs.py [kernel-output]
The native harness compiles actual source definitions and selected code paths
with small fixtures, not a filesystem emulator or a device integration test.
"""

import pathlib
import re
import subprocess
import sys
import tempfile
import unittest


repo = pathlib.Path(__file__).resolve().parent
output = None


def definition(source, pattern):
    """Return a source block including its matching closing brace."""
    match = re.search(pattern, source, re.MULTILINE)
    if not match:
        raise AssertionError("missing source block: " + pattern)
    start = match.start()
    opening = source.index("{", start)
    depth = 1
    cursor = opening + 1
    while depth and cursor < len(source):
        depth += (source[cursor] == "{") - (source[cursor] == "}")
        cursor += 1
    if depth:
        raise AssertionError("unbalanced source block: " + pattern)
    return source[start:cursor]


def macro(source, name):
    match = re.search(r"^#define " + name + r"\b[^\n]*(?:\\\n[^\n]*)*",
                      source, re.MULTILINE)
    if not match:
        raise AssertionError("missing source macro: " + name)
    # Consume continuations explicitly; do not truncate a multiline definition.
    lines = source[match.start():].splitlines()
    result = []
    for line in lines:
        result.append(line)
        if not line.endswith("\\"):
            break
    return "\n".join(result) + "\n"


class F2fsCompatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.header = (repo / "include/linux/f2fs_fs.h").read_text()
        cls.internal = (repo / "fs/f2fs/f2fs.h").read_text()
        cls.namei = (repo / "fs/f2fs/namei.c").read_text()
        cls.inode = (repo / "fs/f2fs/inode.c").read_text()
        cls.node = (repo / "fs/f2fs/node.c").read_text()

    def harness(self):
        header, internal = self.header, self.internal
        parts = [r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <endian.h>
typedef uint8_t __u8;
typedef uint16_t __le16;
typedef uint32_t __le32;
typedef uint64_t __le64;
#define __packed __attribute__((packed))
#define le16_to_cpu(v) le16toh(v)
#define cpu_to_le16(v) htole16(v)
''', '#include "' + str(repo / "include/linux/kconfig.h") + '"\n']
        for name in ("F2FS_NAME_LEN", "DEF_ADDRS_PER_INODE", "DEF_NIDS_PER_INODE",
                     "F2FS_EXTRA_ATTR"):
            parts.append(macro(header, name))
        for name in ("f2fs_extent", "f2fs_inode"):
            parts.append(definition(header, r"^struct " + name + r" \{") +
                         " __packed;\n")
        for name in ("F2FS_TOTAL_EXTRA_ATTR_SIZE", "F2FS_LEGACY_EXTRA_ATTR_SIZE",
                     "F2FS_OLD_ATTRIBUTE_SIZE", "F2FS_FITS_IN_INODE"):
            parts.append(macro(internal, name))
        parts.append(r'''
struct f2fs_sb_info { bool compression; bool extra_attr; bool need_fsck; };
struct f2fs_inode_info { int i_extra_isize; };
struct inode { struct f2fs_inode_info fi; bool extra_attr; };
#define F2FS_I(inode) (&(inode)->fi)
#define FI_EXTRA_ATTR 0
#define SBI_NEED_FSCK 0
#define f2fs_warn(...) ((void)0)
static inline bool f2fs_sb_has_compression(struct f2fs_sb_info *sbi)
{
    return sbi->compression;
}
static inline bool f2fs_sb_has_extra_attr(struct f2fs_sb_info *sbi)
{
    return sbi->extra_attr;
}
static inline bool f2fs_has_extra_attr(struct inode *inode)
{
    return inode->extra_attr;
}
static inline void set_inode_flag(struct inode *inode, int flag)
{
    assert(flag == FI_EXTRA_ATTR);
    inode->extra_attr = true;
}
static inline void set_sbi_flag(struct f2fs_sb_info *sbi, int flag)
{
    assert(flag == SBI_NEED_FSCK);
    sbi->need_fsck = true;
}
''')
        parts.append(definition(internal,
                                r"^static inline unsigned int f2fs_new_inode_extra_isize\("))
        parts.append(definition(internal, r"^static inline int offset_in_addr\("))
        parts.append(definition(internal,
                                r"^static inline int get_extra_isize\([^;{]*\)\s*\{"))
        create = definition(self.namei, r"\tif \(f2fs_sb_has_extra_attr\(sbi\)\) \{")
        parts.append("static void create_extra(struct f2fs_sb_info *sbi, "
                     "struct inode *inode)\n{\n" + create + "\n}\n")
        read_size = re.search(
            r"fi->i_extra_isize = f2fs_has_extra_attr\(inode\) \?\s*"
            r"le16_to_cpu\(ri->i_extra_isize\) : 0;", self.inode)
        self.assertIsNotNone(read_size)
        parts.append("static void read_size(struct inode *inode, "
                     "struct f2fs_inode *ri)\n{\n"
                     "struct f2fs_inode_info *fi = F2FS_I(inode);\n" +
                     read_size.group() + "\n}\n")
        write_size = re.search(
            r"ri->i_extra_isize = cpu_to_le16\(F2FS_I\(inode\)->i_extra_isize\);",
            self.inode)
        self.assertIsNotNone(write_size)
        parts.append("static void write_size(struct inode *inode, "
                     "struct f2fs_inode *ri)\n{\n" + write_size.group() + "\n}\n")
        recover_size = re.search(r"dst->i_extra_isize = src->i_extra_isize;", self.node)
        self.assertIsNotNone(recover_size)
        parts.append("static void recover_size(struct f2fs_inode *src, "
                     "struct f2fs_inode *dst)\n{\n" + recover_size.group() + "\n}\n")
        sanity = definition(self.inode,
                            r"\tif \(fi->i_extra_isize > F2FS_TOTAL_EXTRA_ATTR_SIZE \|\|")
        parts.append("static bool size_is_sane(struct f2fs_sb_info *sbi, "
                     "struct inode *inode)\n{\n"
                     "struct f2fs_inode_info *fi = F2FS_I(inode);\n" +
                     sanity + "\nreturn true;\n}\n")
        return "\n".join(parts)

    def test_native_policy_and_existing_layouts(self):
        cases = r'''
int main(void)
{
    struct f2fs_sb_info sbi = { 0 };
    struct inode inode = { 0 };
    struct f2fs_inode raw, saved, recovered;
    unsigned int compression, extra, size, i;
    const unsigned int bad_sizes[] = { 1, 2, 22, 25, 35, 37, 40, 65532 };

    _Static_assert(F2FS_TOTAL_EXTRA_ATTR_SIZE == 36, "reader max must stay 36");
    _Static_assert(F2FS_LEGACY_EXTRA_ATTR_SIZE == 24, "legacy prefix must be 24");
    _Static_assert(sizeof(struct f2fs_inode) == 4072, "disk layout changed");

    /* Compression is the on-disk superblock feature, not a file flag or Kconfig. */
    for (compression = 0; compression < 2; compression++) {
        sbi.compression = compression;
        size = IS_ENABLED(CONFIG_F2FS_FS_LEGACY_EXTRA_ATTR) && !compression ? 24 : 36;
        assert(f2fs_new_inode_extra_isize(&sbi) == size);
        for (extra = 0; extra < 2; extra++) {
            sbi.extra_attr = extra;
            memset(&inode, 0, sizeof(inode));
            create_extra(&sbi, &inode);
            assert(inode.extra_attr == (bool)extra);
            assert(inode.fi.i_extra_isize == (extra ? (int)size : 0));
        }
    }

    /* The existing reader still accepts every aligned size up to 36 bytes. */
    for (size = 0; size <= 36; size += 4) {
        inode.extra_attr = true;
        inode.fi.i_extra_isize = size;
        sbi.need_fsck = false;
        assert(size_is_sane(&sbi, &inode));
        assert(!sbi.need_fsck);
    }
    for (i = 0; i < sizeof(bad_sizes) / sizeof(bad_sizes[0]); i++) {
        inode.fi.i_extra_isize = bad_sizes[i];
        sbi.need_fsck = false;
        assert(!size_is_sane(&sbi, &inode));
        assert(sbi.need_fsck);
    }

    /* Existing 24/36-byte layouts and payload bytes survive read/write snippets. */
    for (size = 24; size <= 36; size += 12) {
        memset(&raw, 0xa5, sizeof(raw));
        raw.i_inline = F2FS_EXTRA_ATTR;
        raw.i_extra_isize = cpu_to_le16(size);
        memcpy(&saved, &raw, sizeof(raw));
        inode.extra_attr = true;
        read_size(&inode, &raw);
        assert(inode.fi.i_extra_isize == (int)size);
        assert(get_extra_isize(&inode) == (int)size / 4);
        assert(offset_in_addr(&raw) == (int)size / 4);
        write_size(&inode, &raw);
        assert(memcmp(&raw, &saved, sizeof(raw)) == 0);
        memset(&recovered, 0, sizeof(recovered));
        recover_size(&raw, &recovered);
        assert(le16_to_cpu(recovered.i_extra_isize) == size);
        assert(F2FS_FITS_IN_INODE(&raw, size, i_projid));
        assert(F2FS_FITS_IN_INODE(&raw, size, i_inode_checksum));
        assert(F2FS_FITS_IN_INODE(&raw, size, i_crtime_nsec));
        assert(F2FS_FITS_IN_INODE(&raw, size, i_compress_flag) == (size == 36));
    }
    inode.extra_attr = false;
    read_size(&inode, &raw);
    assert(inode.fi.i_extra_isize == 0);
    raw.i_inline = 0;
    assert(offset_in_addr(&raw) == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="f2fs-compat-", dir="/tmp/opencode") as tmp:
            path = pathlib.Path(tmp)
            (path / "generated").mkdir()
            harness = path / "compat.c"
            harness.write_text(self.harness() + cases)
            for mode in (None, 0, 1):
                with self.subTest(config=mode):
                    config = "" if mode is None else (
                        "#define CONFIG_F2FS_FS_LEGACY_EXTRA_ATTR " + str(mode) + "\n")
                    (path / "generated/autoconf.h").write_text(config)
                    binary = path / "compat"
                    subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                                    "-Wno-sign-compare",
                                    "-fsanitize=undefined", "-fno-sanitize-recover=all",
                                    "-I", str(path), str(harness), "-o", str(binary)],
                                   check=True)
                    subprocess.run([str(binary)], check=True)

    def test_only_new_inode_creation_uses_policy(self):
        self.assertIn("f2fs_new_inode_extra_isize(sbi)", self.namei)
        for source in (self.inode, self.node, (repo / "fs/f2fs/recovery.c").read_text()):
            self.assertNotIn("f2fs_new_inode_extra_isize(", source)
            self.assertNotIn("F2FS_LEGACY_EXTRA_ATTR_SIZE", source)

    def test_option_is_explicit_opt_in(self):
        kconfig = (repo / "fs/f2fs/Kconfig").read_text()
        block = kconfig.split("config F2FS_FS_LEGACY_EXTRA_ATTR\n", 1)[1].split(
            "\nconfig ", 1)[0]
        self.assertIn("depends on F2FS_FS", block)
        self.assertNotIn("default y", block)
        config = (repo / "arch/arm64/configs/vendor/onclite_defconfig").read_text()
        self.assertIn("CONFIG_F2FS_FS_LEGACY_EXTRA_ATTR=y\n", config)

    def test_generated_onclite_config(self):
        if output is None:
            self.skipTest("no kernel output specified")
        config = (output / ".config").read_text().splitlines()
        for flag in ("F2FS_FS", "F2FS_FS_LEGACY_EXTRA_ATTR", "F2FS_FS_SECURITY",
                     "FS_ENCRYPTION", "F2FS_FS_XATTR", "F2FS_FS_POSIX_ACL"):
            self.assertIn("CONFIG_" + flag + "=y", config)
        self.assertIn("# CONFIG_F2FS_FS_COMPRESSION is not set", config)


if __name__ == "__main__":
    if len(sys.argv) > 2:
        sys.exit("usage: test-onclite-f2fs.py [kernel-output]")
    if len(sys.argv) == 2:
        output = pathlib.Path(sys.argv.pop()).resolve()
    unittest.main()
