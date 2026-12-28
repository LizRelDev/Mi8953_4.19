### AnyKernel3 Ramdisk Mod Script
## onclite (Redmi 7) Linux 4.19.325 experimental port

properties() { '
kernel.string=Linux 4.19.325 onclite (experimental) by LizRelDev
do.devicecheck=1
do.modules=0
do.systemless=0
do.cleanup=1
do.cleanuponabort=0
device.name1=onclite
device.name2=onc
device.name3=
device.name4=
device.name5=
supported.versions=
supported.patchlevels=
supported.vendorpatchlevels=
'; } # end properties

# boot shell variables
# Only the kernel blob is replaced: split_boot/flash_boot keep the stock
# ramdisk, cmdline, boot header and AVB data intact.
BLOCK=boot;
IS_SLOT_DEVICE=0;
RAMDISK_COMPRESSION=auto;
PATCH_VBMETA_FLAG=auto;

# import functions/variables and setup patching
. tools/ak3-core.sh;

split_boot;
flash_boot;

ui_print " ";
ui_print "----------------------------------------";
ui_print "  Linux 4.19.325 for Redmi 7 (onclite)";
ui_print "  Experimental port - kernel only";
ui_print "  DTBO / vbmeta were NOT touched";
ui_print "----------------------------------------";
ui_print " ";
ui_print "Reboot to test. Keep stock boot backup!";
