#!/usr/bin/env python3
"""Turn an ESP app image (.bin, as read from flash) into a minimal ELF for the chip it was built for, Xtensa or
RISC-V, that Ghidra's ELF loader maps with the right addresses, plus a segments.json record.

    python3 tools/esp_image_to_elf.py app.bin out.elf [--strip-app-desc]

Image layout (ESP-IDF app image format): 24-byte esp_image_header_t, then segment_count segments,
each an 8-byte header {load_addr u32, data_len u32} followed by data. The app descriptor
(esp_app_desc_t, 256 bytes) is the first thing in the first segment (offset 32 of the file).
--strip-app-desc zeroes it, which is arm B of the protocol (no version/project/IDF hints).

The header's chip id (offset 12) names the chip. An id the table below does not know is refused: there is no
fallback map, because a wrong map gives wrong segment permissions and a wrong architecture gives a wrong decompile.
"""
import json, struct, sys

EM_XTENSA = 94
EM_RISCV = 243
EF_RISCV_RVC = 0x1  # every ESP RISC-V core implements the C extension (see `isa` below)

# Chip ids are `esp_chip_id_t` in ESP-IDF v5.5, components/bootloader_support/include/esp_app_format.h.
# Each map is (low, high, region, permissions), first match wins. Unless an entry says otherwise its addresses are the
# SOC_*_LOW/HIGH constants of ESP-IDF v5.5, components/soc/<chip>/include/soc/soc.h, and `isa` is the -march of
# ESP-IDF v5.5, tools/cmake/toolchain-<chip>.cmake. On the chips with one flash window (C5 onwards) code and read-only
# data share SOC_IROM == SOC_DROM, and IRAM and DRAM share one SRAM range, so those regions are r-x and rwx.
CHIPS = {
    0: {"name": "ESP32", "arch": "xtensa", "isa": "xtensa-lx6", "map": [
        # ESP32 Technical Reference Manual, ch. 1 (System and Memory); kept exactly as before this table existed.
        (0x3F400000, 0x3F800000, "drom", "r--"), (0x3F800000, 0x3FC00000, "psram", "rw-"),
        (0x3FF80000, 0x3FFFC000, "dram", "rw-"), (0x40000000, 0x40070000, "rom", "r-x"),
        (0x40070000, 0x400C0000, "iram", "rwx"), (0x400C0000, 0x400C2000, "rtc_fast", "rwx"),
        (0x400D0000, 0x40400000, "irom", "r-x"), (0x50000000, 0x50002000, "rtc_slow", "rw-")]},
    2: {"name": "ESP32-S2", "arch": "xtensa", "isa": "xtensa-lx7", "map": [
        # soc.h's SOC_DROM range runs to the dcache top and so covers SOC_EXTRAM_DATA; external RAM is listed first.
        (0x3F500000, 0x3FF80000, "psram", "rw-"), (0x3F000000, 0x3F500000, "drom", "r--"),
        (0x3FF9E000, 0x3FFA0000, "rtc_fast", "rw-"), (0x3FFB0000, 0x40000000, "dram", "rw-"),
        (0x40000000, 0x40020000, "rom", "r-x"), (0x40020000, 0x40070000, "iram", "rwx"),
        (0x40070000, 0x40072000, "rtc_fast", "rwx"), (0x40080000, 0x40800000, "irom", "r-x"),
        (0x50000000, 0x50002000, "rtc_slow", "rw-")]},
    5: {"name": "ESP32-C3", "arch": "riscv", "isa": "rv32imc", "map": [
        (0x3C000000, 0x3C800000, "drom", "r--"), (0x3FC80000, 0x3FCE0000, "dram", "rw-"),
        (0x3FF00000, 0x3FF20000, "rom_data", "r--"), (0x40000000, 0x40060000, "rom", "r-x"),
        (0x4037C000, 0x403E0000, "iram", "rwx"), (0x42000000, 0x42800000, "irom", "r-x"),
        (0x50000000, 0x50002000, "rtc_slow", "rwx")]},
    9: {"name": "ESP32-S3", "arch": "xtensa", "isa": "xtensa-lx7", "map": [
        # ESP32-S3 TRM ch. 4; the same ranges as soc.h. Kept exactly as before this table existed.
        (0x3C000000, 0x3E000000, "drom", "r--"), (0x3FC88000, 0x3FD00000, "dram", "rw-"),
        (0x40000000, 0x40060000, "rom", "r-x"), (0x40370000, 0x403E0000, "iram", "rwx"),
        (0x42000000, 0x44000000, "irom", "r-x"), (0x600FE000, 0x60100000, "rtc_fast", "rwx"),
        (0x50000000, 0x50002000, "rtc_slow", "rw-")]},
    12: {"name": "ESP32-C2", "arch": "riscv", "isa": "rv32imc", "map": [
        (0x3C000000, 0x3C400000, "drom", "r--"), (0x3FCA0000, 0x3FCE0000, "dram", "rw-"),
        (0x3FF00000, 0x3FF50000, "rom_data", "r--"), (0x40000000, 0x40090000, "rom", "r-x"),
        (0x4037C000, 0x403C0000, "iram", "rwx"), (0x42000000, 0x42400000, "irom", "r-x")]},
    13: {"name": "ESP32-C6", "arch": "riscv", "isa": "rv32imac", "map": [
        # SOC_IROM_HIGH is SOC_IROM_LOW + (SOC_MMU_PAGE_SIZE << 8): 16 MiB at the default 64 KiB MMU page.
        (0x40000000, 0x40050000, "rom", "r-x"), (0x40800000, 0x40880000, "sram", "rwx"),
        (0x42000000, 0x43000000, "flash", "r-x"), (0x50000000, 0x50004000, "lp_ram", "rwx")]},
    16: {"name": "ESP32-H2", "arch": "riscv", "isa": "rv32imac", "map": [
        # SOC_IROM_HIGH as for the C6.
        (0x40000000, 0x40020000, "rom", "r-x"), (0x40800000, 0x40850000, "sram", "rwx"),
        (0x42000000, 0x43000000, "flash", "r-x"), (0x50000000, 0x50001000, "lp_ram", "rwx")]},
    18: {"name": "ESP32-P4", "arch": "riscv", "isa": "rv32imafc_xesppie", "map": [
        (0x30100000, 0x30102000, "tcm", "rwx"), (0x40000000, 0x44000000, "flash", "r-x"),
        (0x48000000, 0x4C000000, "psram", "rw-"), (0x4FC00000, 0x4FC20000, "rom", "r-x"),
        (0x4FF00000, 0x4FFC0000, "sram", "rwx"), (0x50108000, 0x50110000, "lp_ram", "rwx")]},
    20: {"name": "ESP32-C61", "arch": "riscv", "isa": "rv32imac", "map": [
        # SOC_EXTRAM_DATA shares the flash window; the window is mapped r-x.
        (0x40000000, 0x40040000, "rom", "r-x"), (0x40800000, 0x40850000, "sram", "rwx"),
        (0x42000000, 0x44000000, "flash", "r-x")]},
    23: {"name": "ESP32-C5", "arch": "riscv", "isa": "rv32imac", "map": [
        (0x40000000, 0x40050000, "rom", "r-x"), (0x40800000, 0x40860000, "sram", "rwx"),
        (0x42000000, 0x44000000, "flash", "r-x"), (0x50000000, 0x50004000, "lp_ram", "rwx")]},
    25: {"name": "ESP32-H21", "arch": "riscv", "isa": "rv32imac", "map": [
        (0x40000000, 0x40020000, "rom", "r-x"), (0x40800000, 0x40850000, "sram", "rwx"),
        (0x42000000, 0x43000000, "flash", "r-x"), (0x50000000, 0x50001000, "lp_ram", "rwx")]},
    28: {"name": "ESP32-H4", "arch": "riscv", "isa": "rv32imafc", "map": [
        (0x40000000, 0x40050000, "rom", "r-x"), (0x40810000, 0x40860000, "sram", "rwx"),
        (0x42000000, 0x44000000, "flash", "r-x"), (0x50000000, 0x50004000, "lp_ram", "rwx")]},
}
MACHINES = {"xtensa": EM_XTENSA, "riscv": EM_RISCV}


def chip(chip_id):
    """The table's entry for `chip_id`; an id it does not know is refused with the id named."""
    if chip_id not in CHIPS:
        known = ", ".join(f"{i} ({c['name']})" for i, c in sorted(CHIPS.items()))
        raise SystemExit(f"unknown ESP chip id {chip_id} (0x{chip_id:04x}) in the image header; "
                         f"this converter maps only {known}")
    return CHIPS[chip_id]

def region(addr, chip_id):
    for lo, hi, name, perm in chip(chip_id)["map"]:
        if lo <= addr < hi:
            return name, perm
    return "other", "rwx"

def parse(buf):
    magic, nseg, spi_mode, spi_sz_sp, entry = struct.unpack_from("<BBBBI", buf, 0)
    if magic != 0xE9:
        raise SystemExit(f"not an ESP image (magic 0x{magic:02x})")
    chip_id, = struct.unpack_from("<H", buf, 12)
    known = chip(chip_id)
    segs, off = [], 24
    for _ in range(nseg):
        load, ln = struct.unpack_from("<II", buf, off); off += 8
        name, perm = region(load, chip_id)
        segs.append({"load_addr": load, "file_off": off, "len": ln, "region": name, "perm": perm})
        off += ln
    return {"entry": entry, "segment_count": nseg, "chip_id": chip_id, "chip": known["name"], "arch": known["arch"],
            "isa": known["isa"], "spi_mode": spi_mode,
            "flash_size_code": spi_sz_sp >> 4, "flash_speed_code": spi_sz_sp & 0xF, "segments": segs}

def write_elf(buf, info, out):
    """Segment-only ELF plus matching section headers so both Ghidra and objdump map it."""
    segs = info["segments"]
    ehsize, phsize, shsize = 52, 32, 40
    data_off = ehsize + phsize * len(segs)
    phdrs, blobs, cur, sec_meta = [], [], data_off, []
    counts = {}
    for s in segs:
        p = s["perm"]; flags = (4 if "r" in p else 0) | (2 if "w" in p else 0) | (1 if "x" in p else 0)
        phdrs.append(struct.pack("<IIIIIIII", 1, cur, s["load_addr"], s["load_addr"], s["len"], s["len"], flags, 4))
        blobs.append(buf[s["file_off"]: s["file_off"] + s["len"]])
        counts[s["region"]] = counts.get(s["region"], 0) + 1
        name = "." + s["region"] + (str(counts[s["region"]]) if counts[s["region"]] > 1 else "")
        sec_meta.append((name, cur, s["load_addr"], s["len"], "x" in p, "w" in p))
        cur += s["len"]
    # section header string table
    names = [""] + [m[0] for m in sec_meta] + [".shstrtab"]
    shstr, offs = b"", {}
    for n in names:
        offs[n] = len(shstr); shstr += n.encode() + b"\0"
    shstr_off = cur; cur += len(shstr)
    shoff = (cur + 3) & ~3
    shdrs = [bytes(shsize)]  # null section
    for name, off, addr, ln, x, w in sec_meta:
        sh_flags = 2 | (4 if x else 0) | (1 if w else 0)  # ALLOC | EXECINSTR | WRITE
        shdrs.append(struct.pack("<IIIIIIIIII", offs[name], 1, sh_flags, addr, off, ln, 0, 0, 4, 0))
    shdrs.append(struct.pack("<IIIIIIIIII", offs[".shstrtab"], 3, 0, 0, shstr_off, len(shstr), 0, 0, 1, 0))
    ident = b"\x7fELF" + bytes([1, 1, 1, 0]) + b"\x00" * 8
    machine = MACHINES[info.get("arch", "xtensa")]
    e_flags = EF_RISCV_RVC if machine == EM_RISCV else 0
    ehdr = ident + struct.pack("<HHIIIIIHHHHHH", 2, machine, 1, info["entry"], ehsize, shoff, e_flags,
                               ehsize, phsize, len(segs), shsize, len(shdrs), len(shdrs) - 1)
    with open(out, "wb") as fh:
        fh.write(ehdr); fh.write(b"".join(phdrs)); fh.write(b"".join(blobs)); fh.write(shstr)
        fh.write(b"\0" * (shoff - (shstr_off + len(shstr)))); fh.write(b"".join(shdrs))

def main():
    a = sys.argv[1:]
    strip = "--strip-app-desc" in a; a = [x for x in a if not x.startswith("--")]
    src, out = a[0], a[1]
    buf = bytearray(open(src, "rb").read())
    if strip:
        buf[32:32 + 256] = b"\x00" * 256
    info = parse(buf)
    write_elf(buf, info, out)
    json.dump(info, open(out + ".segments.json", "w", encoding="utf-8"), indent=1)
    print(f"entry 0x{info['entry']:08x}  chip_id {info['chip_id']} ({info['chip']}, {info['arch']})  {len(info['segments'])} segments -> {out}")
    for s in info["segments"]:
        print(f"  {s['region']:9s} 0x{s['load_addr']:08x} +0x{s['len']:06x} {s['perm']}")

if __name__ == "__main__":
    main()
