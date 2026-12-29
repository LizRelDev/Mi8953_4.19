/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef XIAOMI_FP_SENSOR_H
#define XIAOMI_FP_SENSOR_H

#include <linux/init.h>
#include <linux/string.h>
#if IS_ENABLED(CONFIG_MACH_XIAOMI_YSL)
#include <xiaomi-msm8953/mach.h>
#endif

/* Shared reset/IRQ: follow the bootloader selection before requesting pins. */
static inline bool fp_uses_fpc(void)
{
#if IS_ENABLED(CONFIG_MACH_XIAOMI_YSL)
	/* Other boards in the unified build have their own Goodix driver. */
	if (xiaomi_msm8953_mach_get() != XIAOMI_MSM8953_MACH_YSL)
		return true;
#endif
	return strstr(saved_command_line, "androidboot.fpsensor=fpc") != NULL;
}

#endif
