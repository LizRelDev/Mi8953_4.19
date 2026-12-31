#!/usr/bin/env python3
"""Compile real helpers from the separate, patched 4.9 rescue source tree.

Usage: python3 -B test-onclite-rescue.py /path/to/patched-4.9-source
No filesystem or block device is mounted or modified by this suite.
"""
import importlib.util
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

repo = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("f2fs_tests", repo / "test-onclite-f2fs.py")
helpers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helpers)
definition, macro = helpers.definition, helpers.macro
source = None


class RescueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.disk = (source / "include/linux/f2fs_fs.h").read_text()
        cls.header = (source / "fs/f2fs/f2fs.h").read_text()
        cls.inode = (source / "fs/f2fs/inode.c").read_text()
        cls.super = (source / "fs/f2fs/super.c").read_text()
        cls.mmc = (source / "drivers/mmc/card/block.c").read_text()
        cls.checkpoint = (source / "fs/f2fs/checkpoint.c").read_text()

    def test_real_native_layout_and_guards(self):
        parts = [r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <errno.h>
typedef uint8_t __u8;
typedef uint16_t __le16;
typedef uint32_t __le32;
typedef uint64_t __le64;
#define __packed __attribute__((packed))
#define le16_to_cpu(v) (v)
#define le32_to_cpu(v) (v)
''', '#include "' + str(source / "include/linux/kconfig.h") + '"\n']
        for name in ("F2FS_NAME_LEN", "DEF_ADDRS_PER_INODE", "DEF_NIDS_PER_INODE",
                     "F2FS_EXTRA_ATTR"):
            parts.append(macro(self.disk, name))
        for name in ("f2fs_extent", "f2fs_inode"):
            parts.append(definition(self.disk, r"^struct " + name + r" \{") + " __packed;\n")
        for name in ("F2FS_TOTAL_EXTRA_ATTR_SIZE", "F2FS_MAX_EXTRA_ATTR_SIZE",
                     "F2FS_OLD_ATTRIBUTE_SIZE", "F2FS_FITS_IN_INODE",
                     "F2FS_COMPAT_SUPPORTED_FEATURES"):
            parts.append(macro(self.header, name))
        parts += [line for line in self.header.splitlines()
                  if re.match(r"#define F2FS_FEATURE_\w+\s+0x", line)]
        parts.append(r'''
struct f2fs_inode_info { int i_extra_isize; };
struct inode { struct f2fs_inode_info fi; };
struct f2fs_sb_info { bool fsck; };
#define F2FS_I(inode) (&(inode)->fi)
#define SBI_NEED_FSCK 1
#define f2fs_warn(...) ((void)0)
#define f2fs_err(...) ((void)0)
#define set_sbi_flag(sbi, flag) ((sbi)->fsck = true)
''')
        parts.append(definition(self.header, r"^static inline int offset_in_addr\("))
        sanity = definition(self.inode,
                            r"\tif \(fi->i_extra_isize > F2FS_MAX_EXTRA_ATTR_SIZE \|\|")
        parts.append("static bool sane(struct f2fs_sb_info *sbi, struct inode *inode)\n{\n"
                     "struct f2fs_inode_info *fi = F2FS_I(inode);\n" + sanity +
                     "\nreturn true;\n}\n")
        features = definition(self.super,
                              r"\tif \(IS_ENABLED\(CONFIG_F2FS_FS_COMPAT_36B\) &&")
        parts.append("struct f2fs_super_block { __le32 feature; };\n"
                     "static int feature_check(struct f2fs_super_block *raw_super)\n{\n" +
                     features + "\nreturn 0;\n}\n")
        parts.append(r'''
#define MS_RDONLY 1
struct file_system_type { int unused; };
struct dentry { int flags; };
static int f2fs_fill_super;
static struct dentry result;
static struct dentry *mount_bdev(struct file_system_type *fs_type, int flags,
    const char *dev_name, void *data, int unused)
{
    (void)fs_type; (void)dev_name; (void)data; (void)unused;
    result.flags = flags;
    return &result;
}
''')
        parts.append(definition(self.super, r"^static struct dentry \*f2fs_mount\("))
        remount = re.search(
            r"if \(IS_ENABLED\(CONFIG_ONCLITE_RESCUE_READONLY\) && !\(\*flags & MS_RDONLY\)\)\s*"
            r"return -EROFS;", self.super)
        self.assertIsNotNone(remount)
        parts.append("static int remount(int *flags)\n{\n" + remount.group() +
                     "\nreturn 0;\n}\n")
        mmc = re.search(
            r"md->read_only = mmc_blk_readonly\(card\);\s*"
            r"if \(IS_ENABLED\(CONFIG_ONCLITE_RESCUE_READONLY\) && mmc_card_mmc\(card\)\)\s*"
            r"md->read_only = true;", self.mmc)
        self.assertIsNotNone(mmc)
        parts.append("struct card { bool mmc, hw_ro; };\nstruct md { bool read_only; };\n"
                     "#define mmc_card_mmc(card) ((card)->mmc)\n"
                     "#define mmc_blk_readonly(card) ((card)->hw_ro)\n"
                     "static void readonly(struct md *md, struct card *card)\n{\n" +
                     mmc.group() + "\n}\n")
        parts.append(r'''
#define __user
struct mmc_ioc_cmd { int unused; };
struct mmc_ioc_rpmb { int unused; };
struct mmc_ioc_multi_cmd { int unused; };
struct mmc_blk_data { struct { struct card *card; } queue; };
struct gendisk { struct mmc_blk_data *private_data; };
struct block_device { struct gendisk *bd_disk; };
typedef unsigned int fmode_t;
#define MMC_IOC_CMD 1
#define MMC_IOC_RPMB_CMD 2
#define MMC_IOC_MULTI_CMD 3
#define mmc_blk_ioctl_cmd(bdev, ptr) 11
#define mmc_blk_ioctl_rpmb_cmd(bdev, ptr) 12
#define mmc_blk_ioctl_multi_cmd(bdev, ptr) 13
''')
        parts.append(definition(self.mmc, r"^static int mmc_blk_ioctl\("))
        checkpoint = re.search(
            r"if \(IS_ENABLED\(CONFIG_ONCLITE_RESCUE_READONLY\) \|\|\s*"
            r"f2fs_readonly\(sbi->sb\) \|\| f2fs_hw_is_readonly\(sbi\)\)\s*"
            r"return -EROFS;", self.checkpoint)
        self.assertIsNotNone(checkpoint)
        parts.append("#define f2fs_readonly(sb) fs_ro\n"
                     "#define f2fs_hw_is_readonly(sbi) disk_ro\n"
                     "static int checkpoint(bool fs_ro, bool disk_ro)\n{\n" +
                     checkpoint.group() + "\nreturn 0;\n}\n")
        parts.append(r'''
int main(void)
{
    struct f2fs_sb_info sbi = { 0 };
    struct inode inode = { 0 };
    struct f2fs_inode disk = { 0 };
    struct f2fs_super_block sb = { 0 };
    struct md md = { 0 };
    struct card card = { 0 };
    struct mmc_blk_data block_data = { .queue.card = &card };
    struct gendisk disk_dev = { .private_data = &block_data };
    struct block_device bdev = { .bd_disk = &disk_dev };
    unsigned int size, bit, ro, mmc;
    int flags;
    _Static_assert(sizeof(struct f2fs_inode) == 4072, "inode layout changed");
    _Static_assert(F2FS_TOTAL_EXTRA_ATTR_SIZE == 24, "new inodes must stay 24");
    _Static_assert(offsetof(struct f2fs_inode, i_compr_blocks) -
        offsetof(struct f2fs_inode, i_extra_isize) == 24, "prefix changed");
    for (size = 0; size <= 80; size++) {
        unsigned int max = IS_ENABLED(CONFIG_F2FS_FS_COMPAT_36B) ? 36 : 24;
        inode.fi.i_extra_isize = size;
        sbi.fsck = false;
        assert(sane(&sbi, &inode) == (size <= max && size % 4 == 0));
        assert(sbi.fsck == !(size <= max && size % 4 == 0));
    }
    for (size = 24; size <= 36; size += 12) {
        disk.i_inline = F2FS_EXTRA_ATTR;
        disk.i_extra_isize = size;
        assert(offset_in_addr(&disk) == (int)size / 4);
        assert(F2FS_FITS_IN_INODE(&disk, size, i_crtime_nsec));
        assert(F2FS_FITS_IN_INODE(&disk, size, i_compress_flag) == (size == 36));
    }
    for (bit = 0; bit < 32; bit++) {
        sb.feature = 1U << bit;
        bool supported = !IS_ENABLED(CONFIG_F2FS_FS_COMPAT_36B) ||
            !!(sb.feature & F2FS_COMPAT_SUPPORTED_FEATURES);
        assert((feature_check(&sb) == 0) == supported);
    }
    sb.feature = F2FS_COMPAT_SUPPORTED_FEATURES;
    assert(feature_check(&sb) == 0);
    for (ro = 0; ro < 2; ro++) {
        flags = ro ? MS_RDONLY : 0;
        assert(!!(f2fs_mount(NULL, flags, "fixture", NULL)->flags & MS_RDONLY) ==
            (IS_ENABLED(CONFIG_ONCLITE_RESCUE_READONLY) || ro));
        assert((remount(&flags) == -EROFS) ==
            (IS_ENABLED(CONFIG_ONCLITE_RESCUE_READONLY) && !ro));
        for (mmc = 0; mmc < 2; mmc++) {
            card.mmc = mmc; card.hw_ro = ro;
            readonly(&md, &card);
            assert(md.read_only == (ro ||
                (IS_ENABLED(CONFIG_ONCLITE_RESCUE_READONLY) && mmc)));
            assert((checkpoint(ro, mmc) == -EROFS) ==
                (IS_ENABLED(CONFIG_ONCLITE_RESCUE_READONLY) || ro || mmc));
            for (unsigned int cmd = 1; cmd <= 3; cmd++)
                assert(mmc_blk_ioctl(&bdev, 0, cmd, 0) ==
                    ((IS_ENABLED(CONFIG_ONCLITE_RESCUE_READONLY) && mmc) ?
                     -EROFS : (int)cmd + 10));
        }
    }
    return 0;
}
''')
        with tempfile.TemporaryDirectory(dir="/tmp/opencode", prefix="rescue-test-") as tmp:
            path = pathlib.Path(tmp)
            (path / "generated").mkdir()
            (path / "native.c").write_text("\n".join(parts))
            for compat, rescue in ((0, 0), (1, 0), (1, 1)):
                with self.subTest(compat=compat, rescue=rescue):
                    (path / "generated/autoconf.h").write_text(
                        f"#define CONFIG_F2FS_FS_COMPAT_36B {compat}\n"
                        f"#define CONFIG_ONCLITE_RESCUE_READONLY {rescue}\n")
                    subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                                    "-Wno-sign-compare", "-Wno-unused-parameter", "-fsanitize=undefined",
                                    "-fno-sanitize-recover=all", "-I", str(path),
                                    str(path / "native.c"), "-o", str(path / "native")], check=True)
                    subprocess.run([str(path / "native")], check=True)

    def test_replay_disabled_before_writable_paths(self):
        self.assertIn("err = IS_ENABLED(CONFIG_ONCLITE_RESCUE_READONLY) ? 0 :\n"
                      "\t\tf2fs_recover_orphan_inodes(sbi);", self.super)
        body = definition(self.super,
                          r"\tif \(IS_ENABLED\(CONFIG_ONCLITE_RESCUE_READONLY\)\) \{\n"
                          r"\t\tf2fs_info")
        self.assertIn("goto reset_checkpoint;", body)
        self.assertLess(self.super.index(body), self.super.index("/* recover fsynced data */"))
        self.assertIn("Read-only rescue rejects disabled checkpoint", self.super)
        self.assertIn("clear_opt(sbi, DISCARD)", self.super)
        self.assertIn("if ((mode & FMODE_WRITE) && md->read_only)", self.mmc)
        self.assertIn("set || md->read_only", self.mmc)
        self.assertIn("Raw commands can write even through a read-only file descriptor", self.mmc)
        commit = definition(self.super, r"^static int __f2fs_commit_super\(")
        self.assertLess(commit.index("return -EROFS;"), commit.index("lock_buffer(bh)"))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    source = pathlib.Path(sys.argv.pop()).resolve()
    unittest.main()
