#!/usr/bin/env python3
"""Exercise the boot checker against a built DTB and in-memory regressions.

Usage: python3 -B test-onclite-boot.py /path/to/kernel-output
No DTB, image or partition is modified by these tests.
"""

import copy
import importlib.util
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location(
    "bootcheck", pathlib.Path(__file__).with_name("check-onclite-boot.py"))
bootcheck = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootcheck)


class BootCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dts = subprocess.check_output(
            [str(output / "scripts/dtc/dtc"), "-q", "-I", "dtb", "-O", "dts",
             str(output / "arch/arm64/boot/dts/vendor/qcom/onclite.dtb")], text=True)
        cls.nodes = bootcheck.parse_dts(dts)

    def test_built_dtb(self):
        bootcheck.check_tree(self.nodes)

    def test_reject_regressions(self):
        emmc = "/soc/sdhci@7824900"
        cases = [
            (emmc, "status", '"disabled"'),
            ("/soc", "status", '"disabled"'),
            (emmc, "vdd-supply", None),
            (emmc, "vdd-supply", "<0x0>"),
            (emmc, "vdd-supply", self.nodes[emmc]["vdd-io-supply"]),
            (emmc, "vdd-io-supply", None),
            (emmc, "qcom,vdd-voltage-level", "<1800000 1800000>"),
            (emmc, "qcom,vdd-current-level", None),
            (emmc, "qcom,clk-rates", None),
            (emmc, "qcom,clk-rates", "<400000 20000000>"),
            (emmc, "qcom,bus-speed-mode", None),
            (emmc, "qcom,bus-width", "<4>"),
            (emmc, "qcom,nonremovable", None),
            (emmc, "pinctrl-0", None),
            (emmc, "pinctrl-0", self.nodes[emmc]["pinctrl-1"]),
            (emmc, "pinctrl-1", None),
            (emmc, "pinctrl-names", None),
            (emmc, "qcom,vdd-io-always-on", None),
            (emmc, "compatible", '"qcom,wrong"'),
            ("/aliases", "sdhc1", '"/soc/wrong"'),
            ("/firmware/android/fstab/vendor", "fsmgr_flags", '"wait,slotselect,avb"'),
            ("/firmware/android/fstab/vendor", "status", '"okay"'),
            ("/firmware/android", "boot_devices", '"wrong"'),
        ]
        for path, key, value in cases:
            with self.subTest(path=path, key=key, value=value):
                nodes = copy.deepcopy(self.nodes)
                if value is None:
                    nodes[path].pop(key, None)
                else:
                    nodes[path][key] = value
                with self.assertRaises(ValueError):
                    bootcheck.check_tree(nodes)

    def test_reject_disabled_regulator_or_parent(self):
        ref = bootcheck.cells(self.nodes["/soc/sdhci@7824900"]["vdd-supply"])
        provider = next(path for path, props in self.nodes.items()
                        if props.get("phandle") and
                        bootcheck.cells(props["phandle"]) == ref)
        for path in (provider, provider.rpartition("/")[0]):
            with self.subTest(path=path):
                nodes = copy.deepcopy(self.nodes)
                nodes[path]["status"] = '"disabled"'
                with self.assertRaises(ValueError):
                    bootcheck.check_tree(nodes)

    def test_reject_missing_ramoops(self):
        nodes = copy.deepcopy(self.nodes)
        del nodes["/reserved-memory/ramoops@91400000"]
        with self.assertRaises(ValueError):
            bootcheck.check_tree(nodes)

    def test_reject_ramoops_regressions(self):
        ramoops = "/reserved-memory/ramoops@91400000"
        cases = [
            (ramoops, "status", '"disabled"'),
            ("/reserved-memory", "status", '"disabled"'),
            ("/reserved-memory", "#address-cells", "<1>"),
            ("/reserved-memory", "ranges", "<0 0 0 0x400000>"),
            (ramoops, "compatible", '"not-ramoops"'),
            (ramoops, "reg", "<0 0x91600000 0 0x400000>"),
            (ramoops, "reg", "<0 0x91400000 0 0x200000>"),
            (ramoops, "reg", None),
            (ramoops, "console-size", None),
            (ramoops, "console-size", "<0x100000>"),
            (ramoops, "pmsg-size", None),
            (ramoops, "pmsg-size", "<0x100000>"),
            (ramoops, "record-size", "<0x100000>"),
            (ramoops, "ftrace-size", "<0x100000>"),
            (ramoops, "ecc-size", "<16>"),
            (ramoops, "unbuffered", None),
            (ramoops, "reusable", None),
        ]
        for path, key, value in cases:
            with self.subTest(path=path, key=key, value=value):
                nodes = copy.deepcopy(self.nodes)
                if value is None and key not in ("unbuffered", "reusable"):
                    nodes[path].pop(key, None)
                else:
                    nodes[path][key] = value
                with self.assertRaises(ValueError):
                    bootcheck.check_tree(nodes)
        nodes = copy.deepcopy(self.nodes)
        nodes["/reserved-memory/another-ramoops"] = copy.deepcopy(nodes[ramoops])
        with self.assertRaises(ValueError):
            bootcheck.check_tree(nodes)

    def test_reject_ramoops_overlap(self):
        cases = [
            "<0 0x91400000 0 0x1000>",
            "<0 0x913ff000 0 0x2000>",
            "<0 0x917ff000 0 0x2000>",
            "<0 0x91000000 0 0x1000000>",
            "<0 0x90000000 0 0x1000 0 0x91400000 0 0x1000>",
        ]
        for reg in cases:
            with self.subTest(reg=reg):
                nodes = copy.deepcopy(self.nodes)
                nodes["/reserved-memory/test-region"] = {"reg": reg}
                with self.assertRaises(ValueError):
                    bootcheck.check_tree(nodes)

    def test_accept_adjacent_or_disabled_reserved_region(self):
        cases = [
            {"reg": "<0 0x913ff000 0 0x1000>"},
            {"reg": "<0 0x91800000 0 0x1000>"},
            {"reg": "<0 0x91400000 0 0x1000>", "status": '"disabled"'},
        ]
        for props in cases:
            with self.subTest(props=props):
                nodes = copy.deepcopy(self.nodes)
                nodes["/reserved-memory/test-region"] = props
                bootcheck.check_tree(nodes)

    def test_reject_adc_and_usb_regressions(self):
        pmic = "/soc/qcom,spmi@200f000/qcom,pmi632@2"
        adc, tm = pmic + "/vadc@3100", pmic + "/adc_tm@3500"
        channel, tm_channel = adc + "/chan@53", tm + "/chan@53"
        usb, charger = "/soc/ssusb@7000000", pmic + "/qcom,qpnp-smb5"
        cases = [
            (adc, "status", '"disabled"'),
            (pmic, "status", '"disabled"'),
            (adc, "compatible", '"qcom,spmi-vadc"'),
            (adc, "#io-channel-cells", "<2>"),
            (adc, "#address-cells", "<2>"),
            (adc, "pinctrl-0", None),
            (channel, "status", '"disabled"'),
            (channel, "reg", None),
            (channel, "reg", "<0x52>"),
            (channel, "reg", "<0x54>"),
            (channel, "reg", "<0x100>"),
            (channel, "reg", "<0x53 0>"),
            (channel, "qcom,pre-scaling", None),
            (channel, "qcom,pre-scaling", "<1 3>"),
            (channel, "qcom,ratiometric", None),
            (channel, "qcom,hw-settle-time", "<0>"),
            (adc + "/usb_in_v_div_16", "reg", None),
            (adc + "/usb_in_v_div_16", "reg", "<0x53>"),
            (tm, "status", '"disabled"'),
            (tm, "io-channels", None),
            (tm, "io-channels", self.nodes[adc]["phandle"]),
            (tm, "io-channels", "<0 0x53>"),
            (tm, "#thermal-sensor-cells", "<0>"),
            (tm_channel, "reg", None),
            (tm_channel, "reg", "<0x52>"),
            (tm_channel, "reg", "<0x54>"),
            (tm_channel, "qcom,ratiometric", None),
            (tm_channel, "qcom,hw-settle-time", "<200>"),
            (charger, "status", '"disabled"'),
            (charger, "io-channels", None),
            (charger, "io-channel-names", '"wrong"'),
            (pmic + "/qpnp,qg", "io-channels", "<0 0x4a 0 0x4b>"),
            ("/soc/thermal-zones/backlight-therm-adc", "thermal-sensors", "<0 0x53>"),
            (usb, "status", '"disabled"'),
            (usb, "qcom,connector-type-uAB", None),
            (usb, "interrupts", "<0 136 4 0 220 4 0 134 4>"),
            (usb, "interrupts", "<0 136 0 0 220 0 0 134 0>"),
            (usb, "interrupt-names", '"wrong"'),
            (usb, "extcon", "<0 0 0 0 0>"),
        ]
        for path, key, value in cases:
            with self.subTest(path=path, key=key, value=value):
                nodes = copy.deepcopy(self.nodes)
                if value is None:
                    nodes[path].pop(key, None)
                else:
                    nodes[path][key] = value
                with self.assertRaises(ValueError):
                    bootcheck.check_tree(nodes)

    def test_reject_extra_incomplete_or_duplicate_adc_children(self):
        pmic = "/soc/qcom,spmi@200f000/qcom,pmi632@2"
        for parent in (pmic + "/vadc@3100", pmic + "/adc_tm@3500"):
            for props in ({"label": '"regression"'}, self.nodes[parent + "/chan@53"]):
                with self.subTest(parent=parent, props=props):
                    nodes = copy.deepcopy(self.nodes)
                    nodes[parent + "/regression"] = copy.deepcopy(props)
                    with self.assertRaises(ValueError):
                        bootcheck.check_tree(nodes)

    def test_disabled_adc_child_is_skipped_but_tm_child_is_not(self):
        pmic = "/soc/qcom,spmi@200f000/qcom,pmi632@2"
        nodes = copy.deepcopy(self.nodes)
        nodes[pmic + "/vadc@3100/unused"] = {"status": '"disabled"'}
        bootcheck.check_tree(nodes)
        nodes[pmic + "/adc_tm@3500/unused"] = {"status": '"disabled"'}
        with self.assertRaises(ValueError):
            bootcheck.check_tree(nodes)

    def test_usb_preflight_precedes_child_population(self):
        source = (pathlib.Path(__file__).parent /
                  "drivers/usb/dwc3/dwc3-msm_legacy.c").read_text()
        probe = source.split("static int dwc3_msm_probe(", 1)[1].split(
            "static int dwc3_msm_remove(", 1)[0]
        ready = probe.index("ret = dwc3_msm_extcon_ready(")
        self.assertLess(ready, probe.index("alloc_ordered_workqueue("))
        self.assertLess(ready, probe.index("of_platform_populate("))
        self.assertIn("if (ret)\n\t\tgoto put_psy;", probe[ready:])
        self.assertLess(probe.index("of_platform_populate("),
                        probe.index("ret = dwc3_msm_extcon_register("))
        self.assertIn("put_psy:\n\tif (mdwc->usb_psy)\n"
                      "\t\tpower_supply_put(mdwc->usb_psy);", probe)

    def test_usb_extcon_preflight_native(self):
        # Execute the actual C helper with mocked extcon lookups, not a Python
        # reimplementation. This does not emulate controller hardware/probing.
        source = (pathlib.Path(__file__).parent /
                  "drivers/usb/dwc3/dwc3-msm_legacy.c").read_text()
        start = source.index("static int dwc3_msm_extcon_ready(")
        end = source.index("static int dwc3_msm_extcon_register(", start)
        helper = source[start:end]
        prelude = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
#include <stddef.h>
#define EPROBE_DEFER 517
#define ARRAY_SIZE(a) ((int)(sizeof(a) / sizeof((a)[0])))
#define ERR_PTR(e) ((void *)(intptr_t)(e))
#define PTR_ERR(p) ((intptr_t)(p))
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
struct device_node { bool present; int count; int errors[5]; int seen[5]; };
struct device { struct device_node *of_node; };
struct extcon_dev { int unused; };
static struct extcon_dev provider;
static bool of_property_read_bool(struct device_node *node, const char *key)
{
    assert(strcmp(key, "extcon") == 0);
    return node->present;
}
static int of_count_phandle_with_args(struct device_node *node,
                                     const char *key, const char *cells)
{
    assert(strcmp(key, "extcon") == 0 && !cells);
    return node->count;
}
static struct extcon_dev *extcon_get_edev_by_phandle(struct device *dev, int index)
{
    assert(index >= 0 && index < dev->of_node->count && index < 5);
    dev->of_node->seen[index]++;
    return dev->of_node->errors[index] ?
        ERR_PTR(dev->of_node->errors[index]) : &provider;
}
'''
        cases = r'''
int main(void)
{
    struct device_node node = { .present = false, .count = -EINVAL };
    struct device dev = { .of_node = &node };
    int layout, fail, i;

    assert(dwc3_msm_extcon_ready(&dev, 0) == 0);
    node.present = true;
    assert(dwc3_msm_extcon_ready(&dev, 0) == -EINVAL);

    for (layout = 0; layout <= 3; layout += 3) {
        for (fail = 0; fail < 3; fail++) {
            int indices[] = { layout, layout + 1, 2 };
            memset(&node, 0, sizeof(node));
            node.present = true;
            node.count = 5;
            node.errors[indices[fail]] = -EPROBE_DEFER;
            assert(dwc3_msm_extcon_ready(&dev, layout) == -EPROBE_DEFER);
            assert(node.seen[indices[fail]] == 1);
            for (i = fail + 1; i < 3; i++)
                assert(node.seen[indices[i]] == 0);
        }
        memset(&node, 0, sizeof(node));
        node.present = true;
        node.count = 5;
        node.errors[2] = -ENODEV; /* null EUD phandle */
        node.errors[layout ? 0 : 3] = -EPROBE_DEFER; /* unused layout */
        assert(dwc3_msm_extcon_ready(&dev, layout) == 0);
        assert(node.seen[layout] == 1 && node.seen[layout + 1] == 1);
        assert(node.seen[2] == 1);

        node.errors[layout] = -EINVAL;
        assert(dwc3_msm_extcon_ready(&dev, layout) == -EINVAL);
    }
    memset(&node, 0, sizeof(node));
    node.present = true;
    node.count = 1; /* single type-C connector, no ID/EUD */
    assert(dwc3_msm_extcon_ready(&dev, 0) == 0);
    assert(node.seen[0] == 1);
    node.errors[0] = -ENODEV;
    assert(dwc3_msm_extcon_ready(&dev, 0) == 0);
    node.count = 4; /* micro-USB without optional ID */
    assert(dwc3_msm_extcon_ready(&dev, 3) == 0);
    assert(node.seen[3] == 1 && node.seen[4] == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="usb-preflight-test-", dir=output) as tmp:
            path = pathlib.Path(tmp)
            harness = path / "preflight.c"
            harness.write_text(prelude + helper + cases)
            subprocess.run(["gcc", "-std=gnu89", "-Wall", "-Wextra", "-Werror",
                            str(harness), "-o", str(path / "preflight")], check=True)
            subprocess.run([str(path / "preflight")], check=True)

    def test_parser_paths_and_properties(self):
        nodes = bootcheck.parse_dts('''/dts-v1/;
/ {
    first = "quoted { braces }";
    child {
        flag;
        grandchild {
            data = <0x1 0x2>;
        };
        after = "child";
    };
};
''')
        self.assertEqual(nodes["/"]["first"], '"quoted { braces }"')
        self.assertIsNone(nodes["/child"]["flag"])
        self.assertEqual(nodes["/child"]["after"], '"child"')
        self.assertEqual(bootcheck.cells(nodes["/child/grandchild"]["data"]), [1, 2])

    def test_reject_unbalanced_or_duplicate_nodes(self):
        for dts in ("};", "/ {\n child {\n };",
                    "/ {\n a {\n };\n a {\n };\n};"):
            with self.subTest(dts=dts), self.assertRaises(ValueError):
                bootcheck.parse_dts(dts)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: test-onclite-boot.py /path/to/kernel-output")
    output = pathlib.Path(sys.argv.pop()).resolve()
    unittest.main()
