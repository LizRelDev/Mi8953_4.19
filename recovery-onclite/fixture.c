#define _GNU_SOURCE
/* Synthetic data only: this fixture must never target a phone partition. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/io.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/xattr.h>
#include <unistd.h>

static void path(char *out, const char *dir, const char *name)
{
    assert(snprintf(out, 512, "%s/%s", dir, name) < 512);
}

static void fixture(const char *dir, int create)
{
    char name[512], buf[4096], expected[4096], xattr[1000], link[64];
    struct stat st;
    unsigned int i, block;
    int fd;
    if (create)
        assert(mkdir(dir, 0700) == 0);
    assert(stat(dir, &st) == 0);
    printf("INODE %s %lu\n", dir, (unsigned long)st.st_ino);
    path(name, dir, "inline.txt");
    const char *text = "onclite mixed extra attributes: preserve the data offset\n";
    if (create) {
        fd = open(name, O_CREAT | O_WRONLY | O_TRUNC, 0600);
        assert(fd >= 0);
        assert(write(fd, text, strlen(text)) == (ssize_t)strlen(text));
        assert(close(fd) == 0);
        assert(setxattr(name, "user.note", text, strlen(text), 0) == 0);
    }
    fd = open(name, O_RDONLY);
    if (fd < 0) {
        fprintf(stderr, "Cannot open %s: %s\n", name, strerror(errno));
        exit(2);
    }
    assert(read(fd, buf, sizeof(buf)) == (ssize_t)strlen(text));
    assert(memcmp(buf, text, strlen(text)) == 0);
    assert(fstat(fd, &st) == 0);
    printf("INODE %s %lu\n", name, (unsigned long)st.st_ino);
    assert(close(fd) == 0);
    assert(getxattr(name, "user.note", buf, sizeof(buf)) == (ssize_t)strlen(text));
    assert(memcmp(buf, text, strlen(text)) == 0);

    path(name, dir, "large.bin");
    fd = open(name, create ? O_CREAT | O_WRONLY | O_TRUNC : O_RDONLY, 0600);
    assert(fd >= 0);
    for (block = 0; block < 2048; block++) {
        for (i = 0; i < sizeof(expected); i++)
            expected[i] = (char)((i * 17 + block * 13) & 255);
        if (create)
            assert(write(fd, expected, sizeof(expected)) == sizeof(expected));
        else {
            assert(read(fd, buf, sizeof(buf)) == sizeof(buf));
            assert(memcmp(buf, expected, sizeof(buf)) == 0);
        }
    }
    assert(fstat(fd, &st) == 0);
    printf("INODE %s %lu\n", name, (unsigned long)st.st_ino);
    assert(close(fd) == 0);
    memset(xattr, 'X', sizeof(xattr));
    if (create)
        assert(setxattr(name, "user.external", xattr, sizeof(xattr), 0) == 0);
    assert(getxattr(name, "user.external", buf, sizeof(buf)) == sizeof(xattr));
    assert(memcmp(buf, xattr, sizeof(xattr)) == 0);
    path(name, dir, "link");
    if (create)
        assert(symlink("inline.txt", name) == 0);
    assert(readlink(name, link, sizeof(link)) == strlen("inline.txt"));
    assert(memcmp(link, "inline.txt", strlen("inline.txt")) == 0);
    printf("FIXTURE %s %s OK\n", dir, create ? "CREATE" : "READ");
}

int main(int argc, char **argv)
{
    assert(argc == 3);
    if (strcmp(argv[1], "exit") == 0) {
        /* QEMU test-only exit port; never included in the phone recovery. */
        assert(ioperm(0xf4, 4, 1) == 0);
        outl((unsigned int)atoi(argv[2]), 0xf4);
        _exit(3);
    } else if (strcmp(argv[1], "reject36") == 0) {
        char name[512];
        path(name, argv[2], "inline.txt");
        errno = 0;
        assert(open(name, O_RDONLY) == -1 && errno == EUCLEAN);
        puts("BASELINE_36_REJECTED_EXPECTED (EUCLEAN)");
    } else if (strcmp(argv[1], "readonly") == 0) {
        errno = 0;
        int fd = open("/mnt/must-not-exist", O_CREAT | O_WRONLY, 0600);
        assert(fd == -1 && errno == EROFS);
        errno = 0;
        assert(mount(NULL, "/mnt", NULL, MS_REMOUNT, "") == -1);
        assert(errno == EROFS);
        puts("READONLY write and remount rejected OK");
    } else {
        fixture(argv[2], strcmp(argv[1], "create") == 0);
    }
    return 0;
}
