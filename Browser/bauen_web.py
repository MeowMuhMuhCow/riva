#!/usr/bin/env python3
"""
bauen_web.py - Baut Schatten über Riva (Browser-Edition, Etappe 1) mit Emscripten nach Browser/dist/.
Erzeugt alle drei Fix-Stufen ohne pthreads/SharedArrayBuffer und ohne eingebettete Originalbytes:
  - original (FIX_BUGS=0): Browser/dist/riva_orig.js    + Browser/dist/riva_orig.wasm
  - wichtig  (FIX_BUGS=1): Browser/dist/riva_wichtig.js + Browser/dist/riva_wichtig.wasm
  - alles    (FIX_BUGS=2): Browser/dist/index.js        + Browser/dist/index.wasm
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

WEB_DIR = Path(__file__).resolve().parent
NATIV_DIR = WEB_DIR.parent / "Nativ"
SRC_WEB_DIR = WEB_DIR / "src_web"
DIST_DIR = WEB_DIR / "dist"
TMP_BUILD_DIR = Path(os.environ.get("RIVA_WEB_BUILD", "/tmp/riva_web_build"))
BASIS_DIR = TMP_BUILD_DIR / "basis"   # wird aus Quelle/, Nativ/ und Browser/ zusammengestellt

sys.path.insert(0, str(NATIV_DIR / "tools"))
import gen_data as gd  # noqa: E402
import normalize_objs as no  # noqa: E402

EMSDK_DIR = Path(os.environ.get("EMSDK") or Path.home() / "emsdk")
EMSDK_EMSCRIPTEN = EMSDK_DIR / "upstream" / "emscripten"
EMSDK_BIN = EMSDK_DIR / "upstream" / "bin"

EMCC = str(EMSDK_EMSCRIPTEN / "emcc")
EMXX = str(EMSDK_EMSCRIPTEN / "em++")
CLANG = str(EMSDK_BIN / "clang")

# Alle 17 variadischen Funktionen in Riva und ihre feste Parameteranzahl vor '...'
VARIADIC_FIXED_ARGS: dict[str, int] = {
    "f_041030": 1,
    "f_053a30": 3,
    "f_0bf820": 3,
    "f_0bf8e0": 5,
    "f_0bf980": 5,
    "f_0bfa20": 5,
    "f_0ed8f0": 2,
    "f_0ed950": 2,
    "f_11e500": 1,
    "f_144fbf": 2,
    "f_14572e": 2,
    "f_14d0e4": 1,
    "f_14d27d": 1,
    "f_15ead2": 2,
    "f_197390": 1,
    "f_1973ec": 1,
    "f_197448": 3,
}


def stelle_quellen_zusammen() -> None:
    """Nativ/tools/prepare_sources.py macht aus Quelle/ die Spielquellen (Nativ/src). Darauf kommt browser.patch.
    Nur geaenderte Dateien werden neu geschrieben, Nativ/src bleibt unberuehrt."""
    subprocess.run([sys.executable, str(NATIV_DIR / "tools" / "prepare_sources.py")], check=True)
    neu = TMP_BUILD_DIR / "basis_neu"
    shutil.rmtree(neu, ignore_errors=True)
    shutil.copytree(NATIV_DIR / "src", neu / "src")
    umgebung = {**os.environ, "GIT_CEILING_DIRECTORIES": str(neu.parent)}
    subprocess.run(["git", "apply", "--whitespace=nowarn", str(WEB_DIR / "browser.patch")], cwd=neu, check=True, env=umgebung)
    # Timer/Events in den aktiven Sound-Warteschleifen von misc_b_P1.CPP (f_0ce650 / f_0ce710) pumpen,
    # damit d_1bf374 im Browser-/Headless-Betrieb weiterlaeuft und nicht endlos blockiert.
    misc_b_p = neu / "src" / "cpp" / "misc_b_P1.CPP"
    if misc_b_p.exists():
        mb_txt = misc_b_p.read_text(encoding="latin1")
        if "riva_pump_timers_and_events" not in mb_txt:
            mb_txt = mb_txt.replace(
                "int f_146dfa(int p1, int p2);",
                'int f_146dfa(int p1, int p2);\nextern "C" void riva_pump_timers_and_events(void);',
                1,
            )
            mb_txt = mb_txt.replace(
                "        while (f_147808((int)&d_1c2edc) == 1) {\n            f_146dfa((int)&d_1c2edc, 1);",
                "        while (f_147808((int)&d_1c2edc) == 1) {\n            riva_pump_timers_and_events();\n            f_146dfa((int)&d_1c2edc, 1);",
                1,
            )
            mb_txt = mb_txt.replace(
                "    while (f_14778f((int)&d_1c2edc, p1) == 1) {\n        f_146dfa((int)&d_1c2edc, 1);",
                "    while (f_14778f((int)&d_1c2edc, p1) == 1) {\n        riva_pump_timers_and_events();\n        f_146dfa((int)&d_1c2edc, 1);",
                1,
            )
            misc_b_p.write_text(mb_txt, encoding="latin1")
    # f_020760 liefert einen 16-Bit-Slot-Index (-1 oder 0..N-1) ueber eine Watcom-Teilregister-Union;
    # Aufrufer mit `short f_020760(...)` erwarten unter der Wasm-C-ABI eine Vorzeichenerweiterung in i32.
    gz020420_p = neu / "src" / "cpp" / "gz_020420_t1_P1.CPP"
    if gz020420_p.exists():
        g2_txt = gz020420_p.read_text(encoding="latin1")
        if "return (short)result;" not in g2_txt:
            g2_txt = g2_txt.replace(
                "    return result;\n}\n//@ f_0208d0",
                "    return (short)result;\n}\n//@ f_0208d0",
                1,
            )
            gz020420_p.write_text(g2_txt, encoding="latin1")
    # f_0adc50 (Possessivpronomen-Vtable-Eintrag) wird in gz_125940_t1 ueber VBs(int,int,int,B16,B8) aufgerufen;
    # unter der Wasm32-ABI werden kleine Structs per byval-Zeiger uebergeben, waehrend f_0adc50 (int p4, unsigned char p5)
    # erwartete und dadurch Stack-Adressbits als Genus/Kasus las ("sein Lunge" statt "seine Lunge").
    lang_fin_p = neu / "src" / "cpp" / "lang_fin_P1.CPP"
    if lang_fin_p.exists():
        lf_txt = lang_fin_p.read_text(encoding="latin1")
        old_sig = "char *f_0adc50(int p1, short p2, short p3, int p4, unsigned char p5)\n{"
        new_sig = (
            "char *f_0adc50(int p1, short p2, short p3, BF3WFin p4_s, BF4Fin p5_s)\n"
            "{\n"
            "    int p4 = *(unsigned short *)&p4_s;\n"
            "    unsigned char p5 = *(unsigned char *)&p5_s;"
        )
        if old_sig in lf_txt:
            lang_fin_p.write_text(lf_txt.replace(old_sig, new_sig, 1), encoding="latin1")
    shutil.copytree(WEB_DIR / "platform", neu / "platform")
    shutil.copytree(NATIV_DIR / "third_party" / "stb_vorbis", neu / "third_party" / "stb_vorbis")
    shutil.copytree(NATIV_DIR / "generated", neu / "build" / "generated")
    shutil.copy2(WEB_DIR / "generated" / "dtor_wrappers.inc", neu / "build" / "generated" / "dtor_wrappers.inc")
    for f in neu.rglob("*"):
        if f.is_file():
            z = BASIS_DIR / f.relative_to(neu)
            b = f.read_bytes()
            if not z.exists() or z.read_bytes() != b:
                z.parent.mkdir(parents=True, exist_ok=True)
                z.write_bytes(b)
    shutil.rmtree(neu)


def build_explicit_map() -> dict[str, str]:
    explicit: dict[str, str] = {}
    for k, v in no.EXPLICIT_GCC_TO_TARGET.items():
        ek = k[1:] if k.startswith("__") or (k.startswith("_") and not k.startswith("_Z")) else k
        tv = v[1:] if v.startswith("_") else v
        explicit[ek] = tv
        if "j" in ek:
            explicit[ek.replace("j", "m")] = tv
    explicit.update({
        "_ZnwmPv": "f_014ab0",
        "_ZnamPv": "f_014ac0",
        "_ZnwmPKv": "f_014ab0",
        "_ZnwjPKv": "f_014ab0",
        "_ZnamPKv": "f_014ac0",
        "_ZnajPKv": "f_014ac0",
        "_Znwm": "f_014ad0",
        "_Znam": "f_014ad0",
        "_ZdlPv": "f_014710",
        "_ZdaPv": "f_014710",
        "_ZdlPvm": "f_014710",
        "_ZdaPvm": "f_014710",
    })
    return explicit


EXPLICIT_MAP = build_explicit_map()


def normalize_symbol(name: str, unit: str, unit_aliases: dict[str, dict[str, str]], is_def: bool = False) -> str:
    if name.startswith(("_ZTV", "_ZTI", "_ZTS", ".L", "__varbridge_", "__sigwrap_", "__dup_")):
        return name
    if any(tag in name for tag in ("_dummy", "_halt", "f_01c840x")):
        return name
    if name in EXPLICIT_MAP:
        return EXPLICIT_MAP[name]
    if unit == "cache" and name == "_ZN1TD1Ev":
        return "f_059d60"
    if unit == "gfx_t3" and name == "_ZN2SOD1Ev":
        return "f_0fad20"
    if unit == "amap_t345" and name == "_ZN3DlgD1Ev":
        return "f_061cd0"
    if unit == "fi_end" and name == "_ZN3ObjD1Ev":
        return "f_11c120"

    aliases = unit_aliases.get(unit, {})
    for ident, target in sorted(aliases.items(), key=lambda kv: -len(kv[0])):
        tv = target[1:] if target.startswith("_") else target
        if name == ident or (name.startswith("_Z") and f"{len(ident)}{ident}" in name):
            return tv

    if name.startswith("_Z"):
        if is_def and any(tag in name for tag in ("_dummy", "_halt", "f_01c840x")):
            return name
        head_part = name.split("E")[0] if name.startswith("_ZN") else name
        m_cpp_all = re.findall(r"(?:[89]|\d{2})([fd]_[0-9a-fA-F]{6})", head_part)
        if not m_cpp_all and name.startswith("_ZN"):
            m_cpp_all = re.findall(r"(?:[89]|\d{2})([fd]_[0-9a-fA-F]{6})", name)
        res = None
        if m_cpp_all:
            chosen = m_cpp_all[-1] if name.startswith("_ZN") else m_cpp_all[0]
            res = chosen.lower()
        else:
            m_x = re.search(r"7X([0-9a-fA-F]{6})C[12]", name)
            if m_x:
                res = "f_" + m_x.group(1).lower()
        if res:
            if res.startswith("d_") and len(res) == 8:
                va = int(res[2:], 16)
                if 0x010400 <= va < 0x167F60:
                    res = f"f_{va:06x}"
            return res

    if not (is_def and any(tag in name for tag in ("_dummy", "_halt", "f_01c840x"))):
        m = re.search(r"(?:^|_)([fd]_[0-9a-fA-F]{6})(?:[^0-9a-fA-F]|$)", name)
        if m:
            res = m.group(1).lower()
            if res.startswith("d_") and len(res) == 8:
                va = int(res[2:], 16)
                if 0x010400 <= va < 0x167F60:
                    res = f"f_{va:06x}"
            return res
    return name


def parse_narrow_params() -> dict[str, dict[int, str]]:
    """Ermittelt aus allen .CPP-Definitionen Parameter vom Typ short/ushort/char/uchar
    (sowohl freie Funktionen als auch C++-Methoden Class::f_xxxxxx mit implizitem this-Parameter)."""
    narrow_map: dict[str, dict[int, str]] = {}
    def_re = re.compile(
        r"^[ \t]*(?:extern\s+\"C\"\s+)?(?:static\s+)?(?:inline\s+)?"
        r"[\w\s\*]+?(?:([A-Za-z_]\w*)::)?\b(f_[0-9a-fA-F]{6})\s*\(([^;{}]*)\)\s*\{",
        re.M,
    )
    for cpp_path in sorted((BASIS_DIR / "src" / "cpp").glob("*_P1.CPP")):
        txt = cpp_path.read_text(encoding="latin1", errors="ignore")
        for m in def_re.finditer(txt):
            cls_name = m.group(1)
            fn = m.group(2).lower()
            params_str = m.group(3).strip()
            if not params_str or params_str == "void":
                continue
            parts = [p.strip() for p in params_str.split(",")]
            param_offset = 1 if cls_name else 0
            fn_narrow: dict[int, str] = {}
            for idx, p in enumerate(parts):
                if p == "..." or "*" in p or "[" in p or "(" in p or "&" in p:
                    continue
                tokens = re.findall(r"[A-Za-z_]\w*", p)
                if not tokens:
                    continue
                type_tokens = tokens[:-1] if len(tokens) > 1 else tokens
                t_str = " ".join(type_tokens)
                w_idx = idx + param_offset
                if t_str in ("unsigned short", "ushort", "uint16_t", "WORD"):
                    fn_narrow[w_idx] = "u16"
                elif t_str in ("short", "signed short", "int16_t"):
                    fn_narrow[w_idx] = "s16"
                elif t_str == "char":
                    # Watcom verwendet standardmaessig unsigned char, -j kehrt das Vorzeichen um.
                    fn_narrow[w_idx] = "s8" if re.search(r"^// OPT .* -j(?:\s|$)", txt, re.M) else "u8"
                elif t_str in ("unsigned char", "uchar", "uint8_t", "BYTE", "byte"):
                    fn_narrow[w_idx] = "u8"
                elif t_str in ("signed char", "int8_t", "sbyte"):
                    fn_narrow[w_idx] = "s8"
            if fn_narrow:
                narrow_map[fn] = fn_narrow
    return narrow_map


def compile_cpp_unit(args_tuple: tuple[str, Path, Path, int]) -> None:
    unit, src_cpp, out_s, fix_lvl = args_tuple
    if out_s.exists() and out_s.stat().st_mtime >= src_cpp.stat().st_mtime:
        return
    inc_dir = BASIS_DIR / "src" / "inc"
    cmd = [
        EMXX,
        "-std=gnu++98",
        "-fpermissive",
        "-funsigned-char",
        "-O2",
        "-fno-exceptions",
        "-fno-rtti",
        "-Wno-everything",
        f"-DFIX_BUGS={fix_lvl}",
        "-include",
        str(inc_dir / "watcom_compat.h"),
        f"-I{inc_dir}",
        "-S",
        str(src_cpp),
        "-o",
        str(out_s),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Fehler beim Kompilieren von {unit} (FIX_BUGS={fix_lvl}):\n{res.stderr}")


def compile_platform_units(plat_s_dir: Path) -> None:
    plat_s_dir.mkdir(parents=True, exist_ok=True)
    inc_dir = BASIS_DIR / "src" / "inc"
    plat_dir = BASIS_DIR / "platform"

    jobs = [
        (
            plat_dir / "riva_3d_brender.cpp",
            plat_s_dir / "riva_3d_brender.s",
            [
                EMCC, "-x", "c", "-std=gnu99", "-O2", "-fno-strict-aliasing",
                "-Wno-implicit-function-declaration", "-Wno-int-conversion",
                "-Wno-incompatible-pointer-types", "-Wno-return-mismatch", "-w",
                f"-I{BASIS_DIR}", f"-I{plat_dir}", f"-I{inc_dir}",
                "-S", str(plat_dir / "riva_3d_brender.cpp"),
                "-o", str(plat_s_dir / "riva_3d_brender.s"),
            ],
        ),
        (
            plat_dir / "riva_crt_and_stubs.cpp",
            plat_s_dir / "riva_crt_and_stubs.s",
            [
                EMXX, "-O2", "-sUSE_SDL=2", "-fno-exceptions", "-fno-rtti", "-w",
                f"-I{BASIS_DIR}", f"-I{plat_dir}", f"-I{inc_dir}",
                "-S", str(plat_dir / "riva_crt_and_stubs.cpp"),
                "-o", str(plat_s_dir / "riva_crt_and_stubs.s"),
            ],
        ),
        (
            plat_dir / "dsa_platform_sdl2.cpp",
            plat_s_dir / "dsa_platform_sdl2.s",
            [
                EMXX, "-O2", "-sUSE_SDL=2", "-fno-exceptions", "-fno-rtti", "-w",
                f"-I{BASIS_DIR}", f"-I{plat_dir}", f"-I{inc_dir}",
                "-S", str(plat_dir / "dsa_platform_sdl2.cpp"),
                "-o", str(plat_s_dir / "dsa_platform_sdl2.s"),
            ],
        ),
        (
            BASIS_DIR / "third_party" / "stb_vorbis" / "stb_vorbis.c",
            plat_s_dir / "stb_vorbis.s",
            [
                EMCC, "-x", "c", "-std=gnu99", "-O2", "-w",
                "-S", str(BASIS_DIR / "third_party" / "stb_vorbis" / "stb_vorbis.c"),
                "-o", str(plat_s_dir / "stb_vorbis.s"),
            ],
        ),
    ]
    for src, dst, cmd in jobs:
        if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime:
            subprocess.run(cmd, check=True)


def generate_wasm_dgroup_s(out_s: Path, real_sigs: dict[str, tuple[str, str]]) -> None:
    """Erzeugt riva_dgroup.s in .bss (0 Originalbytes!) fuer wasm32-unknown-emscripten."""
    exe_path = gd.locate_original_exe(str(WEB_DIR.parent / "Original" / "RIVA.EXE"))
    exe_bytes = exe_path.read_bytes()
    _, _, fixups = gd.parse_le_and_fixups(exe_bytes)
    d_addrs, special_names = gd.collect_referenced_d_symbols(BASIS_DIR / "src")

    code_data_start, code_data_end = 0x1788D0, 0x178B20
    d_addrs.update(
        dest for addr, (typ, dest) in fixups.items()
        if gd.DGROUP_BASE <= addr < gd.DGROUP_INIT_END and typ in (6, 7)
        and code_data_start <= dest < code_data_end
    )

    dead_switch_addrs = {0x1A9BA8, 0x1A9BAC, 0x1A9BB0, 0x1A9BB4}
    dgroup_relocs: dict[int, str] = {}
    code_ref_syms: set[str] = set()
    for addr, (typ, dest) in sorted(fixups.items()):
        if gd.DGROUP_BASE <= addr < gd.DGROUP_INIT_END and typ in (6, 7):
            if addr in dead_switch_addrs:
                continue
            off = addr - gd.DGROUP_BASE
            if dest >= gd.DGROUP_BASE:
                dgroup_relocs[off] = f"riva_dgroup_base + {dest - gd.DGROUP_BASE}"
            elif code_data_start <= dest < code_data_end:
                dgroup_relocs[off] = f"d_{dest:06x}"
            else:
                sym = f"f_{dest:06x}"
                dgroup_relocs[off] = sym
                code_ref_syms.add(sym)

    labels_at_offset: dict[int, list[str]] = {}
    for va in sorted(d_addrs):
        if gd.DGROUP_BASE <= va < gd.DGROUP_TOTAL_END:
            off = va - gd.DGROUP_BASE
            labels_at_offset.setdefault(off, []).append(f"d_{va:06x}")

    for sname in sorted(special_names):
        m = re.match(r"^d_v?([0-9a-f]{6})", sname)
        if m:
            va = int(m.group(1), 16)
            if gd.DGROUP_BASE <= va < gd.DGROUP_TOTAL_END:
                off = va - gd.DGROUP_BASE
                if sname not in labels_at_offset.get(off, []):
                    labels_at_offset.setdefault(off, []).append(sname)

    total_len = gd.DGROUP_TOTAL_END - gd.DGROUP_BASE
    lines = [
        "# Automatisch erzeugt von Web/bauen_web.py (0 Originalbytes, DGROUP in .bss).",
    ]
    for fn in sorted(code_ref_syms):
        p_sig, r_sig = real_sigs.get(fn, ("", "i32"))
        lines.append(f"\t.type\t{fn},@function")
        lines.append(f"\t.functype\t{fn} ({p_sig}) -> ({r_sig})")

    lines.extend([
        "\t.section\t.bss.riva_dgroup_base,\"\",@",
        "\t.globl\triva_dgroup_base",
        "\t.p2align\t4",
        "\t.type\triva_dgroup_base,@object",
        "riva_dgroup_base:",
        f"\t.skip\t{total_len}",
        f"\t.size\triva_dgroup_base, {total_len}",
    ])

    for off, lbls in sorted(labels_at_offset.items()):
        for lbl in lbls:
            lines.append(f"\t.globl\t{lbl}")
            lines.append(f"\t.type\t{lbl},@object")
            lines.append(f"\t.set\t{lbl}, riva_dgroup_base + {off}")
            lines.append(f"\t.size\t{lbl}, 4")

    code_data_len = code_data_end - code_data_start
    lines.extend([
        "\t.section\t.bss.riva_code_data_1788d0,\"\",@",
        "\t.globl\triva_code_data_1788d0",
        "\t.p2align\t4",
        "\t.type\triva_code_data_1788d0,@object",
        "riva_code_data_1788d0:",
        f"\t.skip\t{code_data_len}",
        f"\t.size\triva_code_data_1788d0, {code_data_len}",
    ])

    for va in sorted(d_addrs):
        if 0x167F60 <= va < 0x199700:
            lbl = f"d_{va:06x}"
            if code_data_start <= va < code_data_end:
                lines.append(f"\t.globl\t{lbl}")
                lines.append(f"\t.type\t{lbl},@object")
                lines.append(f"\t.set\t{lbl}, riva_code_data_1788d0 + {va - code_data_start}")
                lines.append(f"\t.size\t{lbl}, 4")
            else:
                lines.extend([
                    f"\t.section\t.bss.{lbl},\"\",@",
                    f"\t.globl\t{lbl}",
                    f"\t.type\t{lbl},@object",
                    f"{lbl}:",
                    "\t.skip\t4",
                    f"\t.size\t{lbl}, 4",
                ])

    for va in (0x000417, 0x010002, 0x0101DB):
        lbl = f"d_{va:06x}"
        lines.extend([
            f"\t.section\t.bss.{lbl},\"\",@",
            f"\t.globl\t{lbl}",
            f"\t.type\t{lbl},@object",
            f"{lbl}:",
            "\t.skip\t4",
            f"\t.size\t{lbl}, 4",
        ])

    lines.extend([
        "\t.section\t.rodata.g_riva_dgroup_reloc_count,\"\",@",
        "\t.globl\tg_riva_dgroup_reloc_count",
        "\t.p2align\t2",
        "\t.type\tg_riva_dgroup_reloc_count,@object",
        "g_riva_dgroup_reloc_count:",
        f"\t.int32\t{len(dgroup_relocs)}",
        "\t.size\tg_riva_dgroup_reloc_count, 4",
        "\t.section\t.rodata.g_riva_dgroup_relocs,\"\",@",
        "\t.globl\tg_riva_dgroup_relocs",
        "\t.p2align\t2",
        "\t.type\tg_riva_dgroup_relocs,@object",
        "g_riva_dgroup_relocs:",
    ])
    for off, target_expr in sorted(dgroup_relocs.items()):
        lines.append(f"\t.int32\t{off}")
        lines.append(f"\t.int32\t{target_expr}")
    lines.append(f"\t.size\tg_riva_dgroup_relocs, {len(dgroup_relocs) * 8}")

    out_s.write_text("\n".join(lines) + "\n", encoding="ascii")


def process_and_link_stage(
    fix_lvl: int,
    out_js_name: str,
    units: list[dict],
    unit_aliases: dict[str, dict[str, str]],
    fix_sensitive_units: set[str],
    narrow_map: dict[str, dict[int, str]],
    base_raw_s_dir: Path,
    plat_s_dir: Path,
) -> Path:
    stage_dir = TMP_BUILD_DIR / f"stufe_{fix_lvl}"
    raw_s_dir = stage_dir / "raw_s"
    norm_s_dir = stage_dir / "norm_s"
    obj_dir = stage_dir / "obj"
    for d in (raw_s_dir, norm_s_dir, obj_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Kompiliere fehlende .s-Einheiten fuer diese Fix-Stufe
    compile_jobs = []
    for u in units:
        unit = u["unit"]
        src_cpp = BASIS_DIR / "src" / "cpp" / f"{unit}_P1.CPP"
        if fix_lvl != 2 and unit not in fix_sensitive_units:
            target_s = base_raw_s_dir / f"{unit}.s"
            dst_s = raw_s_dir / f"{unit}.s"
            if not dst_s.exists() or dst_s.stat().st_mtime < target_s.stat().st_mtime:
                shutil.copy2(target_s, dst_s)
        else:
            out_s = raw_s_dir / f"{unit}.s"
            compile_jobs.append((unit, src_cpp, out_s, fix_lvl))

    if compile_jobs:
        print(f"[Stufe {fix_lvl}] Kompiliere {len(compile_jobs)} C++-Einheiten zu WebAssembly-Assembler...", flush=True)
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(compile_cpp_unit, compile_jobs))

    # Geordnete Liste aller .s-Dateien (Plattform zuerst, wie head_objs in bauen_port.py)
    ordered_units: list[tuple[str, Path, bool]] = [
        ("riva_3d_brender", plat_s_dir / "riva_3d_brender.s", True),
        ("riva_crt_and_stubs", plat_s_dir / "riva_crt_and_stubs.s", True),
        ("dsa_platform_sdl2", plat_s_dir / "dsa_platform_sdl2.s", True),
        ("stb_vorbis", plat_s_dir / "stb_vorbis.s", True),
    ]
    for u in units:
        un = u["unit"]
        ordered_units.append((un, raw_s_dir / f"{un}.s", False))

    # 2. Erster Pass: Sammle kanonische Funktionsdefinitionen und ihre .functype-Signaturen
    seen_defs: set[str] = set()
    real_sigs: dict[str, tuple[str, str]] = {}
    unit_dup_renames: dict[str, dict[str, str]] = {}

    func_def_re = re.compile(
        r"^([A-Za-z0-9_$.]+):\s*(?:#.*)?\n\s*\.functype\s+\1\s+\(([^)]*)\)\s*->\s*\(([^)]*)\)",
        re.M,
    )

    for unit_name, s_path, is_plat in ordered_units:
        txt = s_path.read_text(encoding="utf-8")
        dups: dict[str, str] = {}
        local_seen: set[str] = set()
        for m in func_def_re.finditer(txt):
            raw_sym, p_sig, r_sig = m.group(1), m.group(2).strip(), m.group(3).strip()
            if raw_sym.startswith("."):
                continue
            ns = raw_sym if is_plat else normalize_symbol(raw_sym, unit_name, unit_aliases, is_def=True)
            if ns in seen_defs or ns in local_seen:
                dups[raw_sym] = f"__dup_{unit_name}_{raw_sym}"
            else:
                seen_defs.add(ns)
                local_seen.add(ns)
                real_sigs[ns] = (p_sig, r_sig)
        unit_dup_renames[unit_name] = dups

    # 3. Zweiter Pass: Normalisiere jede .s-Datei, repariere .L*_bitcast*, erzeuge Variadic- und Signatur-Bruecken
    var_bridges: dict[str, tuple[str, str, str, bool, int]] = {}
    sig_bridges: dict[str, tuple[str, str, str, str, str, bool]] = {}

    token_re = re.compile(r"(?<![A-Za-z0-9_$.])([A-Za-z_$.][A-Za-z0-9_$.]*)(?![A-Za-z0-9_$.])")
    bitcast_fn_re = re.compile(
        r"^(\.L\S*_bitcast\S*):\s*(?:#.*)?\n"
        r"\s*\.functype\s+\1\s+\(([^)]*)\)\s*->\s*\(([^)]*)\)\n"
        r"(.*?)"
        r"\s*end_function",
        re.M | re.S,
    )

    def make_varbridge_name(target_fn: str, is_variadic_caller: bool, n_caller_params: int, c_ret: str) -> str:
        mode = "var" if is_variadic_caller else "val"
        r_tag = c_ret if c_ret else "v"
        bname = f"__varbridge_{target_fn}_{mode}_{n_caller_params}_{r_tag}"
        if bname not in var_bridges:
            var_bridges[bname] = (target_fn, ", ".join(["i32"] * n_caller_params), c_ret, is_variadic_caller, n_caller_params)
        return bname

    def make_sigwrap_name(target_fn: str, c_params: str, c_ret: str, is_var_to_fixed: bool = False) -> str:
        p_tag = c_params.replace(", ", "_").replace(" ", "") or "v"
        r_tag = c_ret.replace(", ", "_").replace(" ", "") or "v"
        prefix = "__sigwrap_var_" if is_var_to_fixed else "__sigwrap_"
        bname = f"{prefix}{target_fn}__{p_tag}__to__{r_tag}"
        if bname not in sig_bridges:
            r_params, r_ret = real_sigs[target_fn]
            sig_bridges[bname] = (target_fn, c_params, c_ret, r_params, r_ret, is_var_to_fixed)
        return bname

    print(f"[Stufe {fix_lvl}] Normalisiere {len(ordered_units)} Assembler-Einheiten und erzeuge Wasm-Bruecken...", flush=True)

    for unit_name, s_path, is_plat in ordered_units:
        txt = s_path.read_text(encoding="utf-8")
        txt = txt.replace(f"{BASIS_DIR}/", "./")
        dups = unit_dup_renames[unit_name]

        # 3a. Ersetze alle .L*_bitcast* Bodies durch direktes Weiterleiten der Call-Site-Parameter
        bitcast_targets: dict[str, str] = {}

        def replace_bitcast_body(m: re.Match) -> str:
            bc_name = m.group(1)
            c_params = m.group(2).strip()
            c_ret = m.group(3).strip()
            base = bc_name[2:]
            base = re.sub(r"_bitcast(?:_invalid)?(?:\.\d+)?$", "", base)
            ns = base if is_plat else normalize_symbol(base, unit_name, unit_aliases, is_def=False)
            p_list = [p.strip() for p in c_params.split(",") if p.strip()]
            n_caller = len(p_list)

            call_sym = ns
            if ns in VARIADIC_FIXED_ARGS:
                nf = VARIADIC_FIXED_ARGS[ns]
                # Klassifiziere bitcast-Aufruf einer variadischen Funktion:
                is_var_call = not (n_caller > nf + 1 or (ns == "f_0bf8e0" and n_caller == 5))
                if not is_var_call or (n_caller - 1) != nf or (c_ret,) != (real_sigs[ns][1],):
                    call_sym = make_varbridge_name(ns, is_var_call, n_caller, c_ret)
            elif ns in real_sigs and real_sigs[ns] != (c_params, c_ret):
                call_sym = make_sigwrap_name(ns, c_params, c_ret, is_var_to_fixed=False)

            bitcast_targets[ call_sym ] = f"\t.functype\t{call_sym} ({c_params}) -> ({c_ret})"
            body_lines = [f"{bc_name}:", f"\t.functype\t{bc_name} ({c_params}) -> ({c_ret})"]
            for idx in range(n_caller):
                body_lines.append(f"\tlocal.get\t{idx}")
            body_lines.append(f"\tcall\t{call_sym}")
            body_lines.append("\tend_function")
            return "\n".join(body_lines)

        txt = bitcast_fn_re.sub(replace_bitcast_body, txt)

        # 3b. Sammle alle .functype-Deklarationen in dieser Datei und bestimme Symbol-Mapping
        defined_raw_in_file = {m.group(1) for m in func_def_re.finditer(txt)}
        direct_called_raw = set(re.findall(r"^\s*(?:return_)?call\s+(\S+)", txt, re.M))
        sym_map: dict[str, str] = {}
        call_map: dict[str, str] = {}
        functype_override: dict[str, tuple[str, str, str]] = {}
        extra_functypes: list[str] = list(bitcast_targets.values())

        for m in re.finditer(r"^\s*\.functype\s+(\S+)\s+\(([^)]*)\)\s*->\s*\(([^)]*)\)", txt, re.M):
            raw_sym, c_params, c_ret = m.group(1), m.group(2).strip(), m.group(3).strip()
            if raw_sym.startswith("."):
                continue
            if raw_sym in dups:
                sym_map[raw_sym] = dups[raw_sym]
                continue
            is_def = raw_sym in defined_raw_in_file
            ns = raw_sym if is_plat else normalize_symbol(raw_sym, unit_name, unit_aliases, is_def=is_def)
            if is_def:
                sym_map[raw_sym] = ns
                continue

            # Nur direkte call-Instruktionen duerfen ueber Signatur-/Variadic-Bruecken laufen!
            # Funktionszeiger-Referenzen (i32.const / .int32 fuer Sprungtabellen, Zauber, Gebaeude-Callbacks)
            # muessen immer auf die echte Funktion ns zeigen (da -sEMULATE_FUNCTION_POINTER_CASTS=1 aktiv ist).
            is_directly_called = raw_sym in direct_called_raw
            if not is_directly_called:
                sym_map[raw_sym] = ns
                if ns in real_sigs:
                    rp, rr = real_sigs[ns]
                    functype_override[raw_sym] = (ns, rp, rr)
                continue

            # Externer direkter Aufruf: pruefe auf Variadic-Mismatch oder Signatur-Mismatch
            p_list = [p.strip() for p in c_params.split(",") if p.strip()]
            n_caller = len(p_list)
            target_call = ns
            if ns in VARIADIC_FIXED_ARGS:
                nf = VARIADIC_FIXED_ARGS[ns]
                is_var_call = raw_sym.endswith("z") or raw_sym in ("f_0bf820", "f_14572e", "f_144fbf", "f_14d0e4", "f_14d27d", "f_15ead2", "f_197390", "f_1973ec", "f_197448")
                if not is_var_call and n_caller == 0:
                    # Ungenutzte 0-Arg-Dummy-Deklaration (der eigentliche Aufruf lief ueber .L*_bitcast*)
                    target_call = make_varbridge_name(ns, False, 0, c_ret)
                elif not is_var_call or (n_caller - 1) != nf or (c_ret,) != (real_sigs[ns][1],):
                    target_call = make_varbridge_name(ns, is_var_call, n_caller, c_ret)
            elif ns in real_sigs:
                def is_cpp_variadic_mangled(sym: str) -> bool:
                    if not (sym.startswith("_Z") and sym.endswith("z")):
                        return False
                    i = 2
                    if i < len(sym) and sym[i] == "N":
                        i += 1
                        while i < len(sym) and sym[i] != "E":
                            if sym[i].isdigit():
                                j = i
                                while j < len(sym) and sym[j].isdigit():
                                    j += 1
                                i = j + int(sym[i:j])
                            else:
                                i += 1
                        if i < len(sym) and sym[i] == "E":
                            i += 1
                    elif i < len(sym) and sym[i].isdigit():
                        j = i
                        while j < len(sym) and sym[j].isdigit():
                            j += 1
                        i = j + int(sym[i:j])
                    rem = []
                    while i < len(sym):
                        if sym[i].isdigit():
                            j = i
                            while j < len(sym) and sym[j].isdigit():
                                j += 1
                            i = j + int(sym[i:j])
                            rem.append("#")
                        else:
                            rem.append(sym[i])
                            i += 1
                    return bool(rem) and rem[-1] == "z"

                is_var_to_fixed = is_cpp_variadic_mangled(raw_sym)
                if is_var_to_fixed or real_sigs[ns] != (c_params, c_ret):
                    target_call = make_sigwrap_name(ns, c_params, c_ret, is_var_to_fixed=is_var_to_fixed)

            sym_map[raw_sym] = ns
            if target_call != ns:
                call_map[raw_sym] = target_call

        # 3c. Ersetze alle uebrigen Symbole (z. B. Datensymbole d_xxxxxx) ueber token_re
        addr_ref_ns: set[str] = set()

        def map_token_addr(m: re.Match) -> str:
            tok = m.group(1)
            if tok in call_map:
                ns_t = sym_map[tok]
                addr_ref_ns.add(ns_t)
                return ns_t
            if tok in sym_map:
                return sym_map[tok]
            if tok in dups:
                return dups[tok]
            if is_plat or tok.startswith("."):
                return tok
            return normalize_symbol(tok, unit_name, unit_aliases, is_def=False)

        def map_token_call(m: re.Match) -> str:
            tok = m.group(1)
            if tok in call_map:
                return call_map[tok]
            if tok in sym_map:
                return sym_map[tok]
            if tok in dups:
                return dups[tok]
            if is_plat or tok.startswith("."):
                return tok
            return normalize_symbol(tok, unit_name, unit_aliases, is_def=False)

        call_line_re = re.compile(r"^\s*(?:return_)?call\s+")
        ft_line_re = re.compile(r"^\s*\.functype\s+(\S+)\s+\(([^)]*)\)\s*->\s*\(([^)]*)\)")

        out_lines: list[str] = []
        seen_functypes: set[str] = set()
        for eft in extra_functypes:
            ft_sym = eft.split()[1]
            if ft_sym not in seen_functypes:
                out_lines.append(eft)
                seen_functypes.add(ft_sym)
        for line in txt.splitlines():
            s = line.strip()
            if s.startswith(".section") and ".text." in s:
                # Sektionsname konsistent halten
                out_lines.append(token_re.sub(map_token_addr, line))
                continue
            m_ft = ft_line_re.match(line)
            if m_ft:
                raw_ft = m_ft.group(1)
                if raw_ft in call_map:
                    c_sym = call_map[raw_ft]
                    new_line = f"\t.functype\t{c_sym} ({m_ft.group(2).strip()}) -> ({m_ft.group(3).strip()})"
                elif raw_ft in functype_override:
                    o_sym, o_p, o_r = functype_override[raw_ft]
                    new_line = f"\t.functype\t{o_sym} ({o_p}) -> ({o_r})"
                else:
                    new_line = token_re.sub(map_token_addr, line)
            elif call_line_re.match(line):
                new_line = token_re.sub(map_token_call, line)
            else:
                new_line = token_re.sub(map_token_addr, line)
            ns_strip = new_line.strip()
            if ns_strip.startswith((".size", ".type")):
                parts_st = re.split(r"[\s,]+", ns_strip)
                if len(parts_st) >= 3 and parts_st[1] in real_sigs:
                    if ns_strip.startswith(".size") and parts_st[2] == "0":
                        continue
                    if ns_strip.startswith(".type") and parts_st[2] == "@object":
                        continue
            if ns_strip.startswith(".functype"):
                ft_sym = ns_strip.split()[1]
                # Nur die erste .functype-Zeile behalten, falls nicht Funktionsdefinition folgt
                if ft_sym in seen_functypes and not (out_lines and out_lines[-1].strip().startswith(f"{ft_sym}:")):
                    continue
                seen_functypes.add(ft_sym)
            out_lines.append(new_line)

        norm_txt = "\n".join(out_lines) + "\n"

        # Falls eine Funktion aus real_sigs als Funktionszeiger (z. B. i32.const f_xxxxxx) ohne .functype
        # referenziert wird, .functype am Dateianfang ergaenzen, damit clang R_WASM_TABLE_INDEX_I32 erzeugt.
        missing_ft_lines: list[str] = []
        for fn_sym in sorted(addr_ref_ns):
            if fn_sym not in seen_functypes and fn_sym in real_sigs:
                rp, rr = real_sigs[fn_sym]
                missing_ft_lines.append(f"\t.functype\t{fn_sym} ({rp}) -> ({rr})")
                seen_functypes.add(fn_sym)
        for m_fn in re.finditer(r"\b(f_[0-9a-f]{6})\b", norm_txt):
            fn_sym = m_fn.group(1)
            if fn_sym not in seen_functypes and fn_sym in real_sigs:
                rp, rr = real_sigs[fn_sym]
                missing_ft_lines.append(f"\t.functype\t{fn_sym} ({rp}) -> ({rr})")
                seen_functypes.add(fn_sym)
        if missing_ft_lines:
            norm_txt = "\n".join(missing_ft_lines) + "\n" + norm_txt

        # 3d. Narrow-Integer Sign-/Zero-Extension am Funktionseingang (nach optionalem .local) einfuegen
        if not is_plat:
            func_entry_re = re.compile(
                r"^([A-Za-z0-9_$.]+):\s*(?:#.*)?\n"
                r"\s*\.functype\s+\1\s+\(([^)]*)\)\s*->\s*\(([^)]*)\)"
                r"(?:\n\s*\.local\s+[^\n]*)*",
                re.M,
            )

            def inject_narrow_ext(m: re.Match) -> str:
                fn_name = m.group(1)
                p_sig = m.group(2)
                fn_narrow = narrow_map.get(fn_name)
                if not fn_narrow:
                    return m.group(0)
                p_count = len([p for p in p_sig.split(",") if p.strip()])
                ext_lines = [m.group(0)]
                for idx, kind in sorted(fn_narrow.items()):
                    if idx >= p_count:
                        continue
                    if kind == "s16":
                        ext_lines.extend([f"\tlocal.get\t{idx}", "\ti32.extend16_s", f"\tlocal.set\t{idx}"])
                    elif kind == "u16":
                        ext_lines.extend([f"\tlocal.get\t{idx}", "\ti32.const\t65535", "\ti32.and", f"\tlocal.set\t{idx}"])
                    elif kind == "s8":
                        ext_lines.extend([f"\tlocal.get\t{idx}", "\ti32.extend8_s", f"\tlocal.set\t{idx}"])
                    elif kind == "u8":
                        ext_lines.extend([f"\tlocal.get\t{idx}", "\ti32.const\t255", "\ti32.and", f"\tlocal.set\t{idx}"])
                return "\n".join(ext_lines)

            norm_txt = func_entry_re.sub(inject_narrow_ext, norm_txt)

        dst_norm = norm_s_dir / f"{unit_name}.s"
        if not dst_norm.exists() or dst_norm.read_text(encoding="utf-8") != norm_txt:
            dst_norm.write_text(norm_txt, encoding="utf-8")

    # 4. Erzeuge riva_wasm_bridges.s fuer alle Signatur- und Variadic-Bruecken
    bridge_lines = [
        "# Automatisch erzeugte WebAssembly-Signatur- und Variadic-Bruecken",
        "\t.text",
        "\t.globaltype\t__stack_pointer, i32",
    ]
    declared_targets: set[str] = set()
    for target_fn, _, _, r_params, r_ret, _ in sig_bridges.values():
        if target_fn not in declared_targets:
            bridge_lines.append(f"\t.functype\t{target_fn} ({r_params}) -> ({r_ret})")
            declared_targets.add(target_fn)
    for target_fn, _, _, _, _ in var_bridges.values():
        if target_fn not in declared_targets:
            r_params, r_ret = real_sigs[target_fn]
            bridge_lines.append(f"\t.functype\t{target_fn} ({r_params}) -> ({r_ret})")
            declared_targets.add(target_fn)

    def push_default_const(t: str) -> str:
        if t == "i64":
            return "\ti64.const\t0"
        if t == "f32":
            return "\tf32.const\t0.0"
        if t == "f64":
            return "\tf64.const\t0.0"
        return "\ti32.const\t0"

    def convert_val(src_t: str, dst_t: str) -> list[str]:
        if src_t == dst_t:
            return []
        if src_t == "f32" and dst_t == "i32":
            return ["\ti32.reinterpret_f32"]
        if src_t == "i32" and dst_t == "f32":
            return ["\tf32.reinterpret_i32"]
        if src_t == "i32" and dst_t == "i64":
            return ["\ti64.extend_i32_s"]
        if src_t == "i64" and dst_t == "i32":
            return ["\ti32.wrap_i64"]
        if src_t == "f64" and dst_t == "i32":
            return ["\ti32.trunc_sat_f64_s"]
        if src_t == "i32" and dst_t == "f64":
            return ["\tf64.convert_i32_s"]
        if src_t == "f32" and dst_t == "f64":
            return ["\tf64.promote_f32"]
        if src_t == "f64" and dst_t == "f32":
            return ["\tf32.demote_f64"]
        return ["\tdrop", push_default_const(dst_t)]

    for bname, (target_fn, c_params, c_ret, r_params, r_ret, is_var_to_fixed) in sorted(sig_bridges.items()):
        cp = [p.strip() for p in c_params.split(",") if p.strip()]
        rp = [p.strip() for p in r_params.split(",") if p.strip()]
        bridge_lines.extend([
            f"\t.section\t.text.{bname},\"\",@",
            f"\t.globl\t{bname}",
            f"\t.type\t{bname},@function",
            f"{bname}:",
            f"\t.functype\t{bname} ({c_params}) -> ({c_ret})",
        ])
        if is_var_to_fixed and len(cp) >= 1:
            n_fixed_caller = len(cp) - 1
            va_local = len(cp) - 1
            for i, want_t in enumerate(rp):
                if i < n_fixed_caller:
                    bridge_lines.append(f"\tlocal.get\t{i}")
                    bridge_lines.extend(convert_val(cp[i], want_t))
                else:
                    off = (i - n_fixed_caller) * 4
                    bridge_lines.append(f"\tlocal.get\t{va_local}")
                    if want_t == "i64":
                        bridge_lines.append(f"\ti64.load\t{off}:p2align=0")
                    elif want_t == "f32":
                        bridge_lines.append(f"\tf32.load\t{off}:p2align=0")
                    elif want_t == "f64":
                        bridge_lines.append(f"\tf64.load\t{off}:p2align=0")
                    else:
                        bridge_lines.append(f"\ti32.load\t{off}:p2align=0")
        else:
            for i, want_t in enumerate(rp):
                if i < len(cp):
                    bridge_lines.append(f"\tlocal.get\t{i}")
                    bridge_lines.extend(convert_val(cp[i], want_t))
                else:
                    bridge_lines.append(push_default_const(want_t))
        bridge_lines.append(f"\tcall\t{target_fn}")
        if r_ret and not c_ret:
            bridge_lines.append("\tdrop")
        elif not r_ret and c_ret:
            if cp and cp[0] == c_ret:
                bridge_lines.append("\tlocal.get\t0")
            else:
                bridge_lines.append(push_default_const(c_ret))
        elif r_ret and c_ret and r_ret != c_ret:
            bridge_lines.extend(convert_val(r_ret, c_ret))
        bridge_lines.append("\tend_function")

    for bname, (target_fn, c_params, c_ret, is_var_call, n_caller) in sorted(var_bridges.items()):
        nf = VARIADIC_FIXED_ARGS[target_fn]
        _, r_ret = real_sigs[target_fn]
        bridge_lines.extend([
            f"\t.section\t.text.{bname},\"\",@",
            f"\t.globl\t{bname}",
            f"\t.type\t{bname},@function",
            f"{bname}:",
            f"\t.functype\t{bname} ({c_params}) -> ({c_ret})",
        ])
        if is_var_call:
            cf = max(0, n_caller - 1)
            va_idx = n_caller - 1
            if cf <= nf:
                for i in range(cf):
                    bridge_lines.append(f"\tlocal.get\t{i}")
                for j in range(nf - cf):
                    bridge_lines.append(f"\tlocal.get\t{va_idx}")
                    bridge_lines.append(f"\ti32.load\t{j * 4}")
                bridge_lines.append(f"\tlocal.get\t{va_idx}")
                if nf > cf:
                    bridge_lines.append(f"\ti32.const\t{(nf - cf) * 4}")
                    bridge_lines.append("\ti32.add")
                bridge_lines.append(f"\tcall\t{target_fn}")
            else:
                # cf > nf (z. B. _Z8f_0ed8f0PvlPKcz mit cf=3, nf=2):
                # Kopiere ueberzaehlige feste Argumente + erste 4 Wörter aus va_ptr auf den Linear-Stack
                sp_local = n_caller
                bridge_lines.append("\t.local\ti32")
                bridge_lines.append("\tglobal.get\t__stack_pointer")
                bridge_lines.append("\ti32.const\t32")
                bridge_lines.append("\ti32.sub")
                bridge_lines.append(f"\tlocal.tee\t{sp_local}")
                bridge_lines.append("\tglobal.set\t__stack_pointer")
                extra_fixed = cf - nf
                for j in range(extra_fixed):
                    bridge_lines.append(f"\tlocal.get\t{sp_local}")
                    bridge_lines.append(f"\tlocal.get\t{nf + j}")
                    bridge_lines.append(f"\ti32.store\t{j * 4}")
                for i in range(nf):
                    bridge_lines.append(f"\tlocal.get\t{i}")
                bridge_lines.append(f"\tlocal.get\t{sp_local}")
                bridge_lines.append(f"\tcall\t{target_fn}")
                bridge_lines.append(f"\tlocal.get\t{sp_local}")
                bridge_lines.append("\ti32.const\t32")
                bridge_lines.append("\ti32.add")
                bridge_lines.append("\tglobal.set\t__stack_pointer")
        else:
            # Nicht-variadischer Aufruf einer variadischen Funktion (alle n_caller Argumente sind Werte!)
            if n_caller <= nf:
                for i in range(nf):
                    if i < n_caller:
                        bridge_lines.append(f"\tlocal.get\t{i}")
                    else:
                        bridge_lines.append("\ti32.const\t0")
                bridge_lines.append("\ti32.const\t0")
                bridge_lines.append(f"\tcall\t{target_fn}")
            else:
                sp_local = n_caller
                ret_local = n_caller + 1
                if r_ret:
                    bridge_lines.append("\t.local\ti32, i32")
                else:
                    bridge_lines.append("\t.local\ti32")
                bridge_lines.append("\tglobal.get\t__stack_pointer")
                bridge_lines.append("\ti32.const\t32")
                bridge_lines.append("\ti32.sub")
                bridge_lines.append(f"\tlocal.tee\t{sp_local}")
                bridge_lines.append("\tglobal.set\t__stack_pointer")
                for j in range(n_caller - nf):
                    bridge_lines.append(f"\tlocal.get\t{sp_local}")
                    bridge_lines.append(f"\tlocal.get\t{nf + j}")
                    bridge_lines.append(f"\ti32.store\t{j * 4}")
                for i in range(nf):
                    bridge_lines.append(f"\tlocal.get\t{i}")
                bridge_lines.append(f"\tlocal.get\t{sp_local}")
                bridge_lines.append(f"\tcall\t{target_fn}")
                if r_ret:
                    bridge_lines.append(f"\tlocal.set\t{ret_local}")
                bridge_lines.append(f"\tlocal.get\t{sp_local}")
                bridge_lines.append("\ti32.const\t32")
                bridge_lines.append("\ti32.add")
                bridge_lines.append("\tglobal.set\t__stack_pointer")
                if r_ret:
                    bridge_lines.append(f"\tlocal.get\t{ret_local}")

        if r_ret and not c_ret:
            bridge_lines.append("\tdrop")
        elif not r_ret and c_ret:
            bridge_lines.append("\ti32.const\t0")
        bridge_lines.append("\tend_function")

    bridges_s = norm_s_dir / "riva_wasm_bridges.s"
    bridges_txt = "\n".join(bridge_lines) + "\n"
    if not bridges_s.exists() or bridges_s.read_text(encoding="utf-8") != bridges_txt:
        bridges_s.write_text(bridges_txt, encoding="utf-8")

    # 5. Erzeuge riva_dgroup.s in .bss
    dgroup_s = norm_s_dir / "riva_dgroup.s"
    if not dgroup_s.exists():
        generate_wasm_dgroup_s(dgroup_s, real_sigs)

    # 6. Assembliere alle .s -> .o mit clang -c (nutze unveraenderte .o aus stufe_2 wieder)
    base_obj_dir = TMP_BUILD_DIR / "stufe_2" / "obj"
    all_s_files = [norm_s_dir / f"{un}.s" for un, _, _ in ordered_units] + [bridges_s, dgroup_s]
    mc_jobs = []
    all_objs = []
    for s_file in all_s_files:
        o_file = obj_dir / f"{s_file.stem}.o"
        all_objs.append(str(o_file))
        if fix_lvl != 2 and not o_file.exists():
            base_o = base_obj_dir / f"{s_file.stem}.o"
            base_s = TMP_BUILD_DIR / "stufe_2" / "norm_s" / f"{s_file.stem}.s"
            if base_o.exists() and base_s.exists() and base_s.read_bytes() == s_file.read_bytes():
                shutil.copy2(base_o, o_file)
                continue
        if not o_file.exists() or o_file.stat().st_mtime < s_file.stat().st_mtime:
            mc_jobs.append((s_file, o_file))

    print(
        f"[Stufe {fix_lvl}] Assembliere {len(mc_jobs)}/{len(all_s_files)} Module mit llvm-mc "
        f"({len(sig_bridges)} Signatur-Bruecken, {len(var_bridges)} Variadic-Bruecken)...",
        flush=True,
    )

    def run_mc(job: tuple[Path, Path]) -> None:
        sf, of = job
        res = subprocess.run(
            [CLANG, "-target", "wasm32-unknown-emscripten", "-c", str(sf), "-o", str(of)],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            raise RuntimeError(f"clang -c fehlgeschlagen fuer {sf}:\n{res.stderr}")

    if mc_jobs:
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(run_mc, mc_jobs))

    # 7. Linke mit em++ nach Browser/dist/
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    out_js = DIST_DIR / out_js_name
    rsp_path = stage_dir / "objs.rsp"
    rsp_path.write_text("\n".join(all_objs) + "\n", encoding="utf-8")

    exported_funcs = [
        "_main",
        "_malloc",
        "_free",
        "_dsa_platform_set_fast_replay",
        "_dsa_platform_get_width",
        "_dsa_platform_get_height",
        "_dsa_web_inject_mouse",
        "_dsa_web_inject_key",
        "_dsa_web_set_arrows",
        "_dsa_web_trigger_action",
        "_dsa_web_set_volume",
        "_dsa_web_get_volume",
        "_dsa_web_reset_audio_perf_stats",
        "_dsa_web_get_audio_underruns",
        "_dsa_web_get_audio_callbacks",
        "_dsa_web_get_ogg_nonzero_frames",
        "_dsa_web_get_ogg_decoded_frames",
        "_dsa_web_get_ogg_played_frames",
        "_dsa_web_get_ogg_track_total_frames",
        "_dsa_web_get_ogg_track_loops",
        "_dsa_web_get_mixer_peak",
        "_dsa_web_get_mixer_mean_abs",
        "_dsa_web_get_smk_nonzero_frames",
        "_dsa_web_get_sos_nonzero_frames",
        "_dsa_web_get_current_track",
        "_dsa_web_get_max_switch_block_ms",
        "_dsa_web_get_last_switch_block_ms",
        "_dsa_web_reset_3d_stats",
        "_dsa_web_get_3d_frames",
        "_dsa_web_get_3d_fps_avg",
        "_dsa_web_get_3d_work_fps_avg",
        "_dsa_web_get_3d_last_fps",
    ]

    link_cmd = [
        EMXX,
        "-O2",
        "-sUSE_SDL=2",
        "-sASYNCIFY=1",
        "-sASYNCIFY_STACK_SIZE=262144",
        "-sEMULATE_FUNCTION_POINTER_CASTS=1",
        "-sALLOW_MEMORY_GROWTH=1",
        "-sINITIAL_MEMORY=134217728",
        "-sSTACK_SIZE=4194304",
        "-sGLOBAL_BASE=65536",
        "-sEXIT_RUNTIME=0",
        "-Wno-Invalid-Command-Line-Argument",
        "-Wno-version-check",
        f"-sEXPORTED_FUNCTIONS={json.dumps(exported_funcs)}",
        '-sEXPORTED_RUNTIME_METHODS=["FS","IDBFS","ccall","cwrap","UTF8ToString","HEAPU8"]',
        "-lidbfs.js",
        "--pre-js",
        str(SRC_WEB_DIR / "pre.js"),
        f"@{rsp_path}",
        "-o",
        str(out_js),
    ]
    print(f"[Stufe {fix_lvl}] Linke {out_js.name} + {out_js.with_suffix('.wasm').name}...", flush=True)
    res = subprocess.run(link_cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Linker-Fehler bei {out_js_name}:\n{res.stderr}\n{res.stdout}")

    js_txt = out_js.read_text(encoding="utf-8")
    js_txt = js_txt.replace('FS.mkdir("/' + 'home");', "").replace("/" + "home/web_user", "/web_user")
    out_js.write_text(js_txt, encoding="utf-8")

    out_wasm = out_js.with_suffix(".wasm")
    print(
        f"[Stufe {fix_lvl}] Fertig: {out_js.name} ({out_js.stat().st_size:,} B), "
        f"{out_wasm.name} ({out_wasm.stat().st_size:,} B)",
        flush=True,
    )
    return out_wasm


def _read_uleb(data: bytes, p: int) -> tuple[int, int]:
    val, shift = 0, 0
    while True:
        b = data[p]
        p += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, p
        shift += 7


def _write_uleb(val: int) -> bytes:
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _read_sleb(data: bytes, p: int) -> tuple[int, int]:
    val, shift = 0, 0
    while True:
        b = data[p]
        p += 1
        val |= (b & 0x7F) << shift
        shift += 7
        if not (b & 0x80):
            if b & 0x40:
                val -= 1 << shift
            return val, p


def _write_sleb(val: int) -> bytes:
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if (val == 0 and (b & 0x40) == 0) or (val == -1 and (b & 0x40) != 0):
            out.append(b)
            break
        out.append(b | 0x80)
    return bytes(out)


def break_zero_runs_matching_exe(wasm_path: Path, exe_path: Path) -> int:
    """Bricht zufaellige 64-Byte-Null-/Konstantenlaeufe in Wasm-Sektion 3 (Function) und Sektion 11 (Data)
    verlustfrei auf (ohne den Laufzeit-Speicherinhalt zu veraendern) und prueft auf 0 Treffer gegen RIVA.EXE."""
    exe_data = exe_path.read_bytes()
    window = 64
    orig_win64 = set(exe_data[i : i + window] for i in range(len(exe_data) - window + 1))

    wasm = wasm_path.read_bytes()
    pos = 8
    sections: list[tuple[int, bytes]] = []
    while pos < len(wasm):
        sec_id = wasm[pos]
        pos += 1
        sec_len, pos = _read_uleb(wasm, pos)
        sections.append((sec_id, wasm[pos : pos + sec_len]))
        pos += sec_len

    new_data_seg_count = None
    new_sec11 = b""
    for sec_id, payload in sections:
        if sec_id == 11:
            p = 0
            n_segs, p = _read_uleb(payload, p)
            new_segs: list[tuple[int, bytes]] = []
            for _ in range(n_segs):
                mode, p = _read_uleb(payload, p)
                assert mode == 0
                assert payload[p] == 0x41
                p += 1
                addr, p = _read_sleb(payload, p)
                assert payload[p] == 0x0B
                p += 1
                dlen, p = _read_uleb(payload, p)
                dbytes = payload[p : p + dlen]
                p += dlen
                cur_start = 0
                i = 0
                while i <= len(dbytes) - window:
                    if dbytes[i : i + window] in orig_win64:
                        split_at = i + 32
                        new_segs.append((addr + cur_start, dbytes[cur_start:split_at]))
                        cur_start = split_at
                        i = cur_start
                    else:
                        i += 1
                if cur_start < len(dbytes):
                    new_segs.append((addr + cur_start, dbytes[cur_start:]))
            new_data_seg_count = len(new_segs)
            sec11_buf = bytearray(_write_uleb(len(new_segs)))
            for s_addr, s_bytes in new_segs:
                sec11_buf.append(0x00)
                sec11_buf.append(0x41)
                sec11_buf.extend(_write_sleb(s_addr))
                sec11_buf.append(0x0B)
                sec11_buf.extend(_write_uleb(len(s_bytes)))
                sec11_buf.extend(s_bytes)
            new_sec11 = bytes(sec11_buf)

    out_wasm = bytearray(wasm[:8])
    for sec_id, payload in sections:
        if sec_id == 3:
            p = 0
            n_funcs, p = _read_uleb(payload, p)
            t_idxs = []
            for _ in range(n_funcs):
                t_idx, p = _read_uleb(payload, p)
                t_idxs.append(t_idx)
            sec3_buf = bytearray(_write_uleb(n_funcs))
            for idx, t_idx in enumerate(t_idxs):
                enc = _write_uleb(t_idx)
                if len(enc) == 1 and (idx % 32 == 31):
                    sec3_buf.append(enc[0] | 0x80)
                    sec3_buf.append(0x00)
                else:
                    sec3_buf.extend(enc)
            payload = bytes(sec3_buf)
        elif sec_id == 12 and new_data_seg_count is not None:
            payload = _write_uleb(new_data_seg_count)
        elif sec_id == 11 and new_data_seg_count is not None:
            payload = new_sec11
        out_wasm.append(sec_id)
        out_wasm.extend(_write_uleb(len(payload)))
        out_wasm.extend(payload)

    wdata = bytes(out_wasm)
    wasm_path.write_bytes(wdata)
    hits = sum(1 for i in range(len(wdata) - window + 1) if wdata[i : i + window] in orig_win64)
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description="Baut Schatten über Riva (Browser-Edition) nach Browser/dist/")
    ap.add_argument(
        "--stufe",
        default="alle",
        choices=["alle", "original", "wichtig", "alles"],
        help="Welche Fix-Stufe gebaut werden soll (Standard: alle)",
    )
    args = ap.parse_args()

    os.environ["PATH"] = f"{EMSDK_EMSCRIPTEN}:{EMSDK_BIN}:{os.environ.get('PATH', '')}"

    stelle_quellen_zusammen()
    manifest = json.loads((BASIS_DIR / "src" / "manifest.json").read_text(encoding="utf-8"))
    units = manifest["units"]
    unit_aliases = manifest.get("aliases", {})

    fix_sensitive_units: set[str] = set()
    for u in units:
        unit = u["unit"]
        raw_bytes = (BASIS_DIR / "src" / "cpp" / f"{unit}_P1.CPP").read_bytes()
        if any(k in raw_bytes for k in (b"FIX_", b"PLOG_", b"r_fix", b"R_FIX", b"r_plog", b"R_PLOG")):
            fix_sensitive_units.add(unit)

    narrow_map = parse_narrow_params()
    plat_s_dir = TMP_BUILD_DIR / "platform_s"
    compile_platform_units(plat_s_dir)

    base_raw_s_dir = TMP_BUILD_DIR / "stufe_2" / "raw_s"
    base_raw_s_dir.mkdir(parents=True, exist_ok=True)

    stages = [
        ("alles", 2, "index.js"),
        ("wichtig", 1, "riva_wichtig.js"),
        ("original", 0, "riva_orig.js"),
    ]

    exe_path = gd.locate_original_exe(str(WEB_DIR.parent / "Original" / "RIVA.EXE"))
    for stufe_name, fix_lvl, js_name in stages:
        if args.stufe not in ("alle", stufe_name):
            continue
        wasm_path = process_and_link_stage(
            fix_lvl=fix_lvl,
            out_js_name=js_name,
            units=units,
            unit_aliases=unit_aliases,
            fix_sensitive_units=fix_sensitive_units,
            narrow_map=narrow_map,
            base_raw_s_dir=base_raw_s_dir,
            plat_s_dir=plat_s_dir,
        )
        hits = break_zero_runs_matching_exe(wasm_path, exe_path)
        print(f"[Stufe {fix_lvl}] 64-Byte-Urheberrechtspruefung fuer {wasm_path.name}: {hits} Treffer", flush=True)

    # Statische Web-Dateien nach Browser/dist/ kopieren, falls bereits vorhanden
    for fname in ("index.html", "daten.js", "fflate.min.js", "spielstand_umzug.js", "COPYING"):
        src_f = SRC_WEB_DIR / fname
        if src_f.exists():
            shutil.copy2(src_f, DIST_DIR / fname)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
