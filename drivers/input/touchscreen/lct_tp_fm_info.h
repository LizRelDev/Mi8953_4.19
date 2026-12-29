
#ifndef LCT_TP_FM_INFO_H
#define LCT_TP_FM_INFO_H

#include <linux/compiler.h>
#include <linux/errno.h>
#include <linux/string.h>

/* The two touch controllers share GPIOs. Wait for MDSS to select a panel. */
extern const char *onclite_panel_name;

static inline int onclite_match_panel(const char *name)
{
	const char *panel = READ_ONCE(onclite_panel_name);

	if (!panel)
		return -EPROBE_DEFER;
	return strstr(panel, name) ? 0 : -ENODEV;
}

#define SUPPORT_READ_TP_VERSION //*#87# can read tp version

extern int init_tp_fm_info(u16 version_info_num, char* version_info_str, char *name);
extern void update_tp_fm_info(char  *version_info_str);
#if 1 //remove tpselect 
extern int lct_tp_register_flag;//add different tp detected by likang @20171116
#endif 
#endif
