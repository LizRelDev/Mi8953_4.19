#!/usr/bin/env python3
"""Check the built onclite Image and base DTB, not just their source files.

This is a static board check, not a boot test or a check of the ROM's DTBO.
Use dtc's canonical DTS output to resolve paths and phandles without Python
libfdt dependencies.
"""

import gzip
import pathlib
import struct
import subprocess
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def parse_dts(dts):
    """Read nodes/properties from canonical `dtc -I dtb -O dts` output."""
    nodes = {}
    stack = []
    for line in dts.splitlines():
        line = line.strip()
        if line.endswith(" {"):
            name = line[:-2]
            stack.append("" if name == "/" else name)
            path = "/" + "/".join(stack[1:])
            require(path not in nodes, "Duplicate DT path: " + path)
            nodes[path] = {}
        elif line == "};":
            require(stack, "Unbalanced DTS node")
            stack.pop()
        elif stack and line.endswith(";"):
            key, separator, value = line[:-1].partition(" = ")
            path = "/" + "/".join(stack[1:])
            nodes[path][key] = value if separator else None
    require(not stack and "/" in nodes, "Incomplete DTS tree")
    return nodes


def cells(value):
    require(isinstance(value, str) and value.startswith("<") and
            value.endswith(">"), "Expected DT cells, got " + str(value))
    return [int(v, 0) for v in value[1:-1].split()]


def check_tree(nodes):
    def node(path):
        require(path in nodes, "Missing DT node: " + path)
        return nodes[path]

    def enabled(path):
        # A disabled ancestor also prevents platform-device creation.
        while path:
            require(node(path).get("status", '"okay"') in ('"okay"', '"ok"'),
                    "Disabled DT node: " + path)
            path = path.rpartition("/")[0]

    def referenced(props, key):
        refs = cells(props.get(key))
        paths = []
        for ref in refs:
            matches = [p for p, data in nodes.items()
                       if data.get("phandle") is not None and
                       cells(data["phandle"]) == [ref]]
            require(ref not in (0, 0xffffffff) and len(matches) == 1,
                    "Invalid phandle in " + key)
            enabled(matches[0])
            paths.append(matches[0])
        require(paths, "Empty phandle list: " + key)
        return paths

    symbols = node("/__symbols__")
    android = node("/firmware/android")
    vendor = node("/firmware/android/fstab/vendor")
    require(android.get("boot_devices") == '"soc/7824900.sdhci"' and
            vendor.get("fsmgr_flags") == '"wait,avb"' and
            vendor.get("status") == '"disabled"',
            "Expected A-only eMMC boot device and ROM-managed vendor fstab")

    path = "/soc/sdhci@7824900"
    emmc = node(path)
    enabled(path)
    require(emmc.get("compatible") == '"qcom,sdhci-msm"',
            "Unexpected eMMC controller binding")
    require(node("/aliases").get("sdhc1") == '"' + path + '"',
            "Missing eMMC sdhc1 alias")
    require(cells(emmc.get("qcom,bus-width")) == [8] and
            "qcom,nonremovable" in emmc, "Expected nonremovable 8-bit eMMC")

    for supply, symbol, voltage, current in (
            ("vdd", "pm8953_l8", 2900000, [200, 570000]),
            ("vdd-io", "pm8953_l5", 1800000, [200, 325000])):
        refs = referenced(emmc, supply + "-supply")
        require(len(refs) == 1 and symbols.get(symbol) == '"' + refs[0] + '"',
                "Wrong eMMC regulator: " + supply)
        require(cells(emmc.get("qcom," + supply + "-voltage-level")) ==
                [voltage, voltage], "Wrong eMMC voltage: " + supply)
        require(cells(emmc.get("qcom," + supply + "-current-level")) == current,
                "Wrong eMMC load: " + supply)
    require("qcom,vdd-io-always-on" in emmc and "qcom,vdd-io-lpm-sup" in emmc,
            "Missing eMMC VCCQ power policy")

    require(emmc.get("pinctrl-names") == '"active", "sleep"',
            "Missing eMMC pinctrl states")
    for state, suffix in ((0, "on"), (1, "off")):
        refs = referenced(emmc, "pinctrl-" + str(state))
        expected = [symbols.get("sdc1_" + pin + "_" + suffix)
                    for pin in ("clk", "cmd", "data", "rclk")]
        require(['"' + p + '"' for p in refs] == expected,
                "Wrong eMMC pinctrl state: " + str(state))

    require(cells(emmc.get("qcom,clk-rates")) ==
            [400000, 20000000, 25000000, 50000000, 100000000, 192000000, 384000000],
            "Missing or unexpected eMMC clock table")
    require(emmc.get("qcom,bus-speed-mode") ==
            '"HS400_1p8v", "HS200_1p8v", "DDR_1p8v"',
            "Missing eMMC bus-speed modes")

    # One malformed ADC child prevents the entire provider from registering,
    # including the channels required by SMB5 and the battery gauge.
    pmic = "/soc/qcom,spmi@200f000/qcom,pmi632@2"
    adc_path, tm_path = pmic + "/vadc@3100", pmic + "/adc_tm@3500"
    adc, tm = node(adc_path), node(tm_path)
    enabled(adc_path)
    enabled(tm_path)
    require(adc.get("compatible") == '"qcom,spmi-adc5-lite"' and
            tm.get("compatible") == '"qcom,adc-tm5"',
            "Wrong PMI632 ADC/thermal monitor binding")
    for path in (adc_path, tm_path):
        require(cells(node(path).get("#address-cells")) == [1] and
                cells(node(path).get("#size-cells")) == [0],
                "Wrong ADC channel address cells: " + path)
    require(cells(adc.get("#io-channel-cells")) == [1] and
            cells(tm.get("#thermal-sensor-cells")) == [1],
            "Wrong ADC IIO or thermal sensor cells")
    adc_ref = cells(adc.get("phandle"))
    require(len(adc_ref) == 1 and
            referenced({"adc": adc["phandle"]}, "adc") == [adc_path],
            "Invalid ADC provider phandle")
    adc_channels = set()
    for path, props in nodes.items():
        if (path.rpartition("/")[0] != adc_path or
                props.get("status", '"okay"') not in ('"okay"', '"ok"')):
            continue
        require("reg" in props, "Missing ADC channel reg: " + path)
        channel = cells(props.get("reg"))
        require(len(channel) == 1 and 0 <= channel[0] <= 0xb5 and
                channel[0] not in adc_channels,
                "Invalid or duplicate ADC channel: " + path)
        adc_channels.add(channel[0])
        require(cells(props.get("qcom,pre-scaling")) in
                ([1, 1], [1, 3], [1, 4], [1, 6], [1, 20], [1, 8],
                 [10, 81], [1, 10], [1, 16]),
                "Invalid ADC pre-scaling: " + path)
    require(adc_channels, "No enabled ADC channels")

    backlight = node(adc_path + "/chan@53")
    enabled(adc_path + "/chan@53")
    require(cells(backlight.get("reg")) == [0x53] and
            cells(backlight.get("qcom,pre-scaling")) == [1, 1] and
            "qcom,ratiometric" in backlight and
            cells(backlight.get("qcom,hw-settle-time")) == [15],
            "Incomplete onclite backlight thermistor ADC channel")
    refs = referenced(adc, "pinctrl-0")
    require(adc.get("pinctrl-names") == '"default"' and
            [symbols.get(name) for name in
             ("backlight_therm_default", "smb_therm_default")] ==
            ['"' + path + '"' for path in refs],
            "Wrong PMI632 thermistor pinctrl")
    require(node(refs[0]).get("pins") == '"gpio3"' and
            "bias-high-impedance" in node(refs[0]),
            "Backlight thermistor must use PMI632 GPIO3 as an ADC input")

    # adc-tm iterates all children, so a disabled/incomplete child is not safe.
    tm_channels = []
    for path, props in nodes.items():
        if path.rpartition("/")[0] != tm_path:
            continue
        channel = cells(props.get("reg"))
        require(len(channel) == 1 and channel[0] in adc_channels and
                channel[0] not in tm_channels,
                "Invalid or duplicate ADC thermal monitor channel: " + path)
        tm_channels.append(channel[0])
    require(tm_channels == [0x53] and
            cells(tm.get("io-channels")) == adc_ref + [0x53],
            "ADC thermal monitor must reference its backlight IIO channel")
    tm_backlight = node(tm_path + "/chan@53")
    require("qcom,ratiometric" in tm_backlight and
            cells(tm_backlight.get("qcom,hw-settle-time")) == [15],
            "Wrong backlight thermal monitor calibration")
    zone = node("/soc/thermal-zones/backlight-therm-adc")
    enabled("/soc/thermal-zones/backlight-therm-adc")
    require(cells(zone.get("thermal-sensors")) ==
            cells(tm.get("phandle")) + [0x53],
            "Backlight thermal zone must use the ADC thermal monitor")

    for path, channels, names in (
            (pmic + "/qcom,qpnp-smb5", [8, 7, 9, 6],
             '"usb_in_voltage", "usb_in_current", "chg_temp", "die_temp"'),
            (pmic + "/qpnp,qg", [0x4a, 0x4b], '"batt-therm", "batt-id"')):
        props = node(path)
        enabled(path)
        expected = [cell for channel in channels for cell in adc_ref + [channel]]
        require(set(channels) <= adc_channels and
                cells(props.get("io-channels")) == expected and
                props.get("io-channel-names") == names,
                "Incomplete charger/gauge ADC dependencies: " + path)

    usb = node("/soc/ssusb@7000000")
    enabled("/soc/ssusb@7000000")
    require(usb.get("compatible") == '"qcom,dwc-usb3-msm"' and
            usb.get("interrupt-names") ==
            '"hs_phy_irq", "ss_phy_irq", "pwr_event_irq"' and
            cells(usb.get("interrupts")) == [0, 136, 1, 0, 220, 4, 0, 134, 1],
            "USB IRQ triggers must match dwc3-msm_legacy requests")
    require("qcom,connector-type-uAB" in usb,
            "Expected onclite micro-USB connector")
    charger = node(pmic + "/qcom,qpnp-smb5")
    charger_ref = cells(charger.get("phandle"))
    require(len(charger_ref) == 1 and
            referenced({"charger": charger["phandle"]}, "charger") ==
            [pmic + "/qcom,qpnp-smb5"] and
            cells(usb.get("extcon")) ==
            charger_ref * 2 + [0] + charger_ref * 2,
            "Wrong onclite USB charger/extcon dependencies")

    # Recovery logs from this device and the onclite 4.9 ramoops code agree:
    # console starts at the base, followed by pmsg, without dump/ECC space.
    path = "/reserved-memory/ramoops@91400000"
    ramoops = node(path)
    enabled(path)
    require([p for p, data in nodes.items()
             if '"ramoops"' in data.get("compatible", "")] == [path],
            "Expected exactly one ramoops backend")
    reserved = node("/reserved-memory")
    require(cells(reserved.get("#address-cells")) == [2] and
            cells(reserved.get("#size-cells")) == [2] and
            "ranges" in reserved and reserved["ranges"] is None,
            "Expected untranslated 64-bit reserved-memory addresses")
    require(ramoops.get("compatible") == '"ramoops"' and
            cells(ramoops.get("reg")) == [0, 0x91400000, 0, 0x400000],
            "Wrong recovery-compatible ramoops region")
    for key, expected in (("console-size", 0x200000), ("pmsg-size", 0x200000),
                          ("record-size", 0), ("ftrace-size", 0), ("ecc-size", 0)):
        require(cells(ramoops.get(key, "<0>")) == [expected],
                "Wrong recovery-compatible ramoops " + key)
    require("unbuffered" not in ramoops and "reusable" not in ramoops,
            "Ramoops must retain the recovery's default memory type and stay reserved")

    # Static reservations are processed before size-only CMA allocations.
    # Reject a future board edit that makes a fixed carveout share this RAM.
    start, end = 0x91400000, 0x91800000
    for other, props in nodes.items():
        if (other == path or other.rpartition("/")[0] != "/reserved-memory" or
                props.get("status", '"okay"') not in ('"okay"', '"ok"') or
                "reg" not in props):
            continue
        values = cells(props["reg"])
        require(len(values) % 4 == 0, "Invalid reserved-memory reg: " + other)
        for offset in range(0, len(values), 4):
            address = (values[offset] << 32) | values[offset + 1]
            size = (values[offset + 2] << 32) | values[offset + 3]
            require(not size or address >= end or address + size <= start,
                    "Reserved-memory region overlaps ramoops: " + other)


def main():
    if len(sys.argv) != 4:
        sys.exit("usage: check-onclite-boot.py Image.gz onclite.dtb dtc")
    image, dtb, dtc = map(pathlib.Path, sys.argv[1:])
    kernel = gzip.decompress(image.read_bytes())
    require(kernel[56:60] == b"ARM\x64", "Not an arm64 Image")
    data = dtb.read_bytes()
    require(len(data) >= 40 and struct.unpack_from(">II", data) ==
            (0xd00dfeed, len(data)), "Invalid DTB header/size")
    dts = subprocess.check_output(
        [str(dtc), "-q", "-I", "dtb", "-O", "dts", str(dtb)], text=True)
    check_tree(parse_dts(dts))
    print("onclite: arm64, overlay symbols, A-only fstab, eMMC, ADC/thermal, USB IRQs and ramoops OK")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit("onclite boot check failed: " + str(exc))
