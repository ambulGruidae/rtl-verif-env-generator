#!/usr/bin/env python3
"""Generate a generic pytest DUT environment for RTL verification."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from string import Template


RTL_SUFFIXES = (".sv", ".v", ".svh")
DESIGN_UNIT_RE = re.compile(r"\b(module|interface|package)\s+([A-Za-z_][A-Za-z0-9_$]*)\b")
IMPORT_RE = re.compile(r"\bimport\s+([A-Za-z_][A-Za-z0-9_$]*)::")
QUALIFIED_REF_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_$]*)::")
INCLUDE_RE = re.compile(r'`include\s+"([^"]+)"')
INSTANCE_RE = re.compile(
    r"^\s*(?!module\b|interface\b|package\b|endmodule\b|endinterface\b|endpackage\b|"
    r"if\b|for\b|while\b|case\b|assign\b|always\b|initial\b|import\b|export\b|"
    r"wire\b|logic\b|reg\b|input\b|output\b|inout\b|parameter\b|localparam\b|typedef\b)"
    r"([A-Za-z_][A-Za-z0-9_$]*)\s*(?:#\s*\([^;]*?\)\s*)?"
    r"[A-Za-z_\\][A-Za-z0-9_$\\.\\]*(?:\s*\[[^\]]+\])?\s*\(",
    re.MULTILINE | re.DOTALL,
)
SV_PRIMITIVES = {
    "and",
    "buf",
    "bufif0",
    "bufif1",
    "cmos",
    "nand",
    "nmos",
    "nor",
    "not",
    "notif0",
    "notif1",
    "or",
    "pmos",
    "pullup",
    "pulldown",
    "rcmos",
    "rnmos",
    "rpmos",
    "rtran",
    "rtranif0",
    "rtranif1",
    "tran",
    "tranif0",
    "tranif1",
    "xnor",
    "xor",
}
DEFAULT_ARRAY_PATTERNS = (
    ".array.array_ext.Memory",
    ".Memory",
    "mem",
    "ram",
    "sram",
)


DUT_API_TEMPLATE = Template(
    r'''# coding=utf-8
"""Generic DUT pytest environment generated for ${top_module}."""

from __future__ import annotations

import importlib
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, Sequence, Tuple

import pytest


TOP_MODULE = "${top_module}"
DUT_PACKAGE = "${dut_package}"
DUT_CLASS = "${dut_class}"
CLOCK_NAME = "${clock_name}"
RESET_NAME = ${reset_name_repr}
RESET_ACTIVE_VALUE = ${reset_active_value}
DEFAULT_ARRAY_PATTERNS = ${array_patterns_repr}


def _artifact_root() -> Path:
    root = os.environ.get("DUT_ARTIFACT_DIR")
    if root:
        path = Path(root)
    else:
        path = Path(__file__).resolve().parent / "data" / datetime.now().strftime("%Y%m%d")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _artifact_test_name(request) -> str:
    name = request.node.name if request is not None else TOP_MODULE
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name)


def _artifact_path(request, suffix: str) -> str:
    return str(_artifact_root() / f"{_artifact_test_name(request)}{suffix}")


def _load_dut_class():
    module = importlib.import_module(DUT_PACKAGE)
    try:
        return getattr(module, DUT_CLASS)
    except AttributeError as exc:
        raise AttributeError(f"{DUT_PACKAGE} does not export {DUT_CLASS}") from exc


def create_dut(request=None):
    dut_cls = _load_dut_class()
    dut = dut_cls()

    if CLOCK_NAME and hasattr(dut, "InitClock"):
        dut.InitClock(CLOCK_NAME)
    if hasattr(dut, "SetCoverage"):
        dut.SetCoverage(_artifact_path(request, ".dat"))
    if hasattr(dut, "SetWaveform") and not os.environ.get("DUT_DISABLE_WAVEFORM"):
        if hasattr(dut, "GetWaveFormat") and dut.GetWaveFormat() != "fst":
            raise RuntimeError("DUT was not built with FST waveform support")
        dut.SetWaveform(_artifact_path(request, ".fst"))
    return dut


@pytest.fixture(scope="function")
def dut(request):
    instance = create_dut(request)
    yield instance
    if hasattr(instance, "Finish"):
        instance.Finish()


class DutEnv:
    """Small generic DUT wrapper with internal reg/array deposit helpers."""

    def __init__(self, dut):
        self.dut = dut

    def _imm_set(self, signal, value: int):
        if hasattr(signal, "ImmSet"):
            return signal.ImmSet(value)
        if hasattr(signal, "AsImmWrite") and hasattr(signal, "Set"):
            signal.AsImmWrite()
            return signal.Set(value)
        raise AttributeError("Internal signal object has no ImmSet or AsImmWrite/Set deposit method")

    def Step(self, cycles: int = 1):
        if not isinstance(cycles, int):
            raise TypeError("cycles must be int")
        if cycles < 0:
            raise ValueError("cycles must be non-negative")
        if cycles:
            return self.dut.Step(cycles)
        return None

    def Finish(self):
        return self.dut.Finish()

    def set_reset(self, value: Optional[int] = None, step_cycles: int = 0):
        if RESET_NAME is None:
            raise RuntimeError("No reset signal was configured")
        target = RESET_ACTIVE_VALUE if value is None else value
        pin = getattr(self.dut, RESET_NAME)
        pin.value = target
        self.Step(step_cycles)
        return pin.value

    def clear_reset(self, step_cycles: int = 0):
        if RESET_NAME is None:
            raise RuntimeError("No reset signal was configured")
        inactive = 0 if RESET_ACTIVE_VALUE else 1
        pin = getattr(self.dut, RESET_NAME)
        pin.value = inactive
        self.Step(step_cycles)
        return pin.value

    def reset(self, active_cycles: int = 2, settle_cycles: int = 1):
        self.set_reset(RESET_ACTIVE_VALUE, step_cycles=active_cycles)
        self.clear_reset(step_cycles=settle_cycles)

    def get_internal_signal_names(self, prefix: str = ""):
        if not isinstance(prefix, str):
            raise TypeError("prefix must be str")
        names = self.dut.GetInternalSignalList(prefix)
        return list(names)

    def get_internal_signal(self, name: str, index: int = -1, is_array: bool = False):
        if not isinstance(name, str):
            raise TypeError("name must be str")
        if not isinstance(index, int):
            raise TypeError("index must be int")
        if not isinstance(is_array, bool):
            raise TypeError("is_array must be bool")

        signal = self.dut.GetInternalSignal(name, index=index, is_array=is_array)
        if signal is None:
            raise KeyError(f"Internal signal is missing or not exposed: {name}")
        return signal

    def deposit_internal_signal(
        self,
        name: str,
        value: int,
        step_cycles: int = 0,
        refresh_comb: bool = True,
        index: int = -1,
        is_array: bool = False,
    ) -> Dict[str, int]:
        if not isinstance(value, int):
            raise TypeError("value must be int")
        signal = self.get_internal_signal(name, index=index, is_array=is_array)
        before = signal.value
        self._imm_set(signal, value)
        if refresh_comb:
            self.dut.RefreshComb()
        after_write = signal.value
        self.Step(step_cycles)
        return {
            "before": before,
            "target": value,
            "after_write": after_write,
            "after_step": signal.value,
        }

    def deposit_internal_signals(
        self,
        deposits: Sequence[Tuple[str, int]],
        step_cycles: int = 0,
        refresh_comb: bool = True,
    ) -> Dict[str, Dict[str, int]]:
        normalized = []
        for idx, item in enumerate(deposits):
            if not isinstance(item, tuple) or len(item) != 2:
                raise TypeError(f"deposits[{idx}] must be (name, value)")
            name, value = item
            if not isinstance(name, str):
                raise TypeError(f"deposits[{idx}].name must be str")
            if not isinstance(value, int):
                raise TypeError(f"deposits[{idx}].value must be int")
            normalized.append((name, value, self.get_internal_signal(name)))

        results = {}
        for name, value, signal in normalized:
            results[name] = {"before": signal.value, "target": value}
            self._imm_set(signal, value)

        if refresh_comb:
            self.dut.RefreshComb()
        for name, _, signal in normalized:
            results[name]["after_write"] = signal.value
        self.Step(step_cycles)
        for name, _, signal in normalized:
            results[name]["after_step"] = signal.value
        return results

    def get_internal_array(self, name: str):
        array = self.get_internal_signal(name, is_array=True)
        if not isinstance(array, list):
            raise TypeError(f"Internal signal is not an array: {name}")
        return array

    def get_internal_array_names(self, prefix: str = "", patterns: Optional[Sequence[str]] = None):
        candidates = self.get_internal_signal_names(prefix)
        active_patterns = DEFAULT_ARRAY_PATTERNS if patterns is None else tuple(patterns)
        if not active_patterns:
            return candidates
        lowered_patterns = tuple(pattern.lower() for pattern in active_patterns)
        return [
            name
            for name in candidates
            if any(pattern in name.lower() for pattern in lowered_patterns)
        ]

    def deposit_internal_array_words(
        self,
        name: str,
        writes: Sequence[Tuple[int, int]],
        step_cycles: int = 0,
        refresh_comb: bool = True,
    ) -> Dict[int, Dict[str, int]]:
        array = self.get_internal_array(name)
        results = {}
        seen_addrs = set()

        for idx, item in enumerate(writes):
            if not isinstance(item, tuple) or len(item) != 2:
                raise TypeError(f"writes[{idx}] must be (addr, value)")
            addr, value = item
            if not isinstance(addr, int) or not isinstance(value, int):
                raise TypeError(f"writes[{idx}] addr and value must be int")
            if addr in seen_addrs:
                raise ValueError(f"duplicate array address: {addr}")
            if addr < 0 or addr >= len(array):
                raise ValueError(f"array address out of range: {addr}, valid [0, {len(array) - 1}]")
            if value < 0:
                raise ValueError(f"array value must be non-negative: {value}")
            seen_addrs.add(addr)
            before = array[addr].value
            self._imm_set(array[addr], value)
            results[addr] = {"before": before, "target": value}

        if refresh_comb:
            self.dut.RefreshComb()
        for addr in results:
            results[addr]["after_write"] = array[addr].value
        self.Step(step_cycles)
        for addr in results:
            results[addr]["after_step"] = array[addr].value
        return results

    def deposit_internal_array_word(
        self,
        name: str,
        addr: int,
        value: int,
        step_cycles: int = 0,
        refresh_comb: bool = True,
    ) -> Dict[str, int]:
        return self.deposit_internal_array_words(
            name=name,
            writes=[(addr, value)],
            step_cycles=step_cycles,
            refresh_comb=refresh_comb,
        )[addr]


@pytest.fixture(scope="function")
def env(dut):
    return DutEnv(dut)


def api_deposit_internal_signal(env, name: str, value: int, **kwargs):
    return env.deposit_internal_signal(name, value, **kwargs)


def api_deposit_internal_signals(env, deposits, **kwargs):
    return env.deposit_internal_signals(deposits, **kwargs)


def api_list_internal_arrays(env, prefix: str = "", patterns=None):
    return env.get_internal_array_names(prefix=prefix, patterns=patterns)


def api_deposit_internal_array_words(env, array_name: str, writes, **kwargs):
    return env.deposit_internal_array_words(array_name, writes, **kwargs)


def api_deposit_internal_array_word(env, array_name: str, addr: int, value: int, **kwargs):
    return env.deposit_internal_array_word(array_name, addr, value, **kwargs)
'''
)


SMOKE_TEMPLATE = Template(
    r'''# coding=utf-8
from dut_api import *


def test_${top_module_safe}_env_can_step(env):
    env.Step(1)


def test_${top_module_safe}_internal_signal_list_available(env):
    names = env.get_internal_signal_names("")
    assert isinstance(names, list)
'''
)


REG_TEST_TEMPLATE = Template(
    r'''# coding=utf-8
import pytest

from dut_api import *


KNOWN_REG = ${known_reg_repr}


def test_${top_module_safe}_known_internal_reg_deposit(env):
    if KNOWN_REG is None:
        pytest.skip("No known internal reg was configured")

    result = env.deposit_internal_signal(
        name=KNOWN_REG,
        value=1,
        step_cycles=0,
        refresh_comb=True,
    )
    assert result["after_write"] == 1
'''
)


SRAM_TEST_TEMPLATE = Template(
    r'''# coding=utf-8
from dut_api import *


KNOWN_ARRAY = ${known_sram_repr}
KNOWN_ARRAY_ADDR = ${known_sram_addr}


def test_${top_module_safe}_known_internal_array_deposit(env):
    if KNOWN_ARRAY is None:
        candidates = env.get_internal_array_names("")
        assert candidates == []
        return

    value = 0x1234
    result = env.deposit_internal_array_word(
        name=KNOWN_ARRAY,
        addr=KNOWN_ARRAY_ADDR,
        value=value,
        step_cycles=0,
        refresh_comb=True,
    )
    assert result["after_write"] == value
'''
)


PYTEST_INI_TEMPLATE = Template(
    r'''[pytest]
testpaths = tests
pythonpath =
    tests
    ${dut_pythonpath}
addopts = -q
'''
)


RUN_SH_TEMPLATE = Template(
    r'''#!/usr/bin/env bash
set -euo pipefail

cd "$$(dirname "$$0")"
python -m pytest -q tests
'''
)


BUILD_NOTES_TEMPLATE = Template(
    r'''# Build Notes for ${top_module}

This directory is a generic pytest harness for `${top_module}`.

The generated tests expect a Python DUT package:

- package: `${dut_package}`
- class: `${dut_class}`
- clock: `${clock_name}`
- reset: `${reset_name_display}`

The package must expose:

- `Step`
- `Finish`
- `InitClock`
- `GetInternalSignalList`
- `GetInternalSignal`
- `RefreshComb`
- `SetWaveform` and `SetCoverage` when waveform/coverage artifacts are expected

The generated pytest wrapper enables FST waveform dumping by default when `SetWaveform` exists. Build the DUT package with FST tracing enabled, or set `DUT_DISABLE_WAVEFORM=1` for a deliberate no-waveform run. If `GetWaveFormat()` exists and is not `"fst"`, the wrapper fails instead of silently producing no waveform.

Internal reg and SRAM/array deposit requires internal-signal metadata such as mem-direct/xsignal offsets. If `GetInternalSignalList("")` returns an empty list, rebuild the DUT package with internal signal export enabled.

The normalized RTL compile filelist is `rtl_filelist.f`. By default it contains the discovered dependency closure from `${top_module}` rather than every RTL file in the source directory. Header/include files are listed separately in `rtl_include_files.f`.

File selection:

- mode: `${file_selection}`
- selected compile files: `${selected_file_count}`
- selected include files: `${selected_include_count}`
- discovered missing modules/interfaces: `${missing_units_display}`
'''
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl-dir", type=Path, required=True)
    parser.add_argument("--top-module", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--clock-name", default="clock")
    parser.add_argument("--reset-name")
    parser.add_argument("--reset-active-value", type=int, default=1, choices=(0, 1))
    parser.add_argument("--filelist", type=Path)
    parser.add_argument(
        "--file-selection",
        choices=("closure", "all"),
        default="closure",
        help="closure selects only the top dependency closure; all selects every RTL file",
    )
    parser.add_argument(
        "--extra-rtl",
        action="append",
        default=[],
        help="Additional RTL file to force into the generated filelist; may be repeated",
    )
    parser.add_argument("--dut-package")
    parser.add_argument("--dut-class")
    parser.add_argument("--dut-pythonpath", default="../dut")
    parser.add_argument("--array-pattern", action="append", dest="array_patterns")
    parser.add_argument("--known-reg")
    parser.add_argument("--known-sram")
    parser.add_argument("--known-sram-addr", type=int, default=0)
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


def safe_identifier(value: str) -> str:
    safe = re.sub(r"\W+", "_", value)
    safe = safe.strip("_").lower()
    return safe or "dut"


def discover_rtl_files(rtl_dir: Path) -> list[Path]:
    files = [
        path
        for path in sorted(rtl_dir.rglob("*"))
        if path.is_file() and path.suffix.lower() in RTL_SUFFIXES
    ]
    return files


def read_filelist(filelist: Path) -> list[Path]:
    files = []
    for raw_line in filelist.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        if line.startswith("+"):
            continue
        files.append(Path(line))
    return files


def resolve_path(path: Path, base_dir: Path) -> Path:
    return path if path.is_absolute() else base_dir / path


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    text = re.sub(r"//.*", "", text)
    return text


def module_exists(files: list[Path], top_module: str, base_dir: Path) -> bool:
    pattern = re.compile(rf"\bmodule\s+{re.escape(top_module)}\b")
    for path in files:
        candidate = resolve_path(path, base_dir)
        if not candidate.exists() or candidate.suffix.lower() == ".svh":
            continue
        try:
            text = read_text(candidate)
        except OSError:
            continue
        if pattern.search(text):
            return True
    return False


def build_design_unit_index(files: list[Path], base_dir: Path) -> tuple[dict[str, Path], dict[Path, str]]:
    unit_to_file: dict[str, Path] = {}
    file_text: dict[Path, str] = {}
    for path in files:
        candidate = resolve_path(path, base_dir).resolve()
        if not candidate.exists() or candidate.suffix.lower() not in RTL_SUFFIXES:
            continue
        try:
            text = strip_comments(read_text(candidate))
        except OSError:
            continue
        file_text[candidate] = text
        if candidate.suffix.lower() == ".svh":
            continue
        for _, name in DESIGN_UNIT_RE.findall(text):
            unit_to_file.setdefault(name, candidate)
    return unit_to_file, file_text


def find_referenced_units(text: str, known_units: set[str]) -> tuple[set[str], set[str]]:
    used = set()
    unknown_instances = set()
    for match in INSTANCE_RE.finditer(text):
        unit = match.group(1)
        if unit in known_units:
            used.add(unit)
        elif unit not in SV_PRIMITIVES:
            unknown_instances.add(unit)
    for pattern in (IMPORT_RE, QUALIFIED_REF_RE):
        for unit in pattern.findall(text):
            if unit in known_units:
                used.add(unit)
    return used, unknown_instances


def find_include_files(text: str, source_path: Path, rtl_dir: Path) -> list[Path]:
    includes = []
    for include_name in INCLUDE_RE.findall(text):
        candidates = [
            source_path.parent / include_name,
            rtl_dir / include_name,
        ]
        match = next((path.resolve() for path in candidates if path.is_file()), None)
        if match is not None and match not in includes:
            includes.append(match)
    return includes


def dependency_closure(
    files: list[Path],
    top_module: str,
    base_dir: Path,
    rtl_dir: Path,
    extra_rtl: list[Path],
) -> tuple[list[Path], list[Path], list[str]]:
    unit_to_file, file_text = build_design_unit_index(files, base_dir)
    if top_module not in unit_to_file:
        raise SystemExit(f"Top module '{top_module}' was not found in the RTL inputs")

    selected: list[Path] = []
    selected_set: set[Path] = set()
    include_files: list[Path] = []
    include_set: set[Path] = set()
    visited_units: set[str] = set()
    missing_units: set[str] = set()
    known_units = set(unit_to_file)

    def visit(unit: str) -> None:
        if unit in visited_units:
            return
        visited_units.add(unit)
        path = unit_to_file.get(unit)
        if path is None:
            missing_units.add(unit)
            return
        text = file_text.get(path, "")
        for include_path in find_include_files(text, path, rtl_dir):
            if include_path not in include_set:
                include_set.add(include_path)
                include_files.append(include_path)
        referenced, unknown_instances = find_referenced_units(text, known_units)
        missing_units.update(unknown_instances)
        for child in sorted(referenced):
            visit(child)
        if path not in selected_set:
            selected_set.add(path)
            selected.append(path)

    visit(top_module)

    for extra in extra_rtl:
        path = extra.resolve()
        if not path.is_file():
            raise SystemExit(f"extra RTL file does not exist: {path}")
        if path.suffix.lower() == ".svh":
            if path not in include_set:
                include_set.add(path)
                include_files.append(path)
        elif path not in selected_set:
            selected_set.add(path)
            selected.append(path)

    return selected, include_files, sorted(missing_units)


def write_text(path: Path, content: str, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    if executable:
        path.chmod(path.stat().st_mode | 0o111)


def render(template: Template, **kwargs) -> str:
    return template.substitute(**kwargs)


def main() -> int:
    args = parse_args()
    rtl_dir = args.rtl_dir.resolve()
    output_dir = args.output_dir.resolve()

    if not rtl_dir.is_dir():
        raise SystemExit(f"RTL directory does not exist: {rtl_dir}")

    if args.filelist:
        filelist_path = args.filelist.resolve()
        if not filelist_path.is_file():
            raise SystemExit(f"filelist does not exist: {filelist_path}")
        all_rtl_files = read_filelist(filelist_path)
        module_base = filelist_path.parent
    else:
        all_rtl_files = discover_rtl_files(rtl_dir)
        module_base = rtl_dir

    if not all_rtl_files:
        raise SystemExit(f"No RTL files found under {rtl_dir}")

    if not module_exists(all_rtl_files, args.top_module, module_base):
        raise SystemExit(f"Top module '{args.top_module}' was not found in the RTL inputs")

    extra_rtl = [resolve_path(Path(path), Path.cwd()) for path in args.extra_rtl]
    if args.file_selection == "closure":
        rtl_files, include_files, missing_units = dependency_closure(
            all_rtl_files,
            args.top_module,
            module_base,
            rtl_dir=rtl_dir,
            extra_rtl=extra_rtl,
        )
    else:
        rtl_files = [
            resolve_path(path, module_base).resolve()
            for path in all_rtl_files
            if path.suffix.lower() != ".svh"
        ]
        include_files = [
            resolve_path(path, module_base).resolve()
            for path in all_rtl_files
            if path.suffix.lower() == ".svh"
        ]
        missing_units = []
        for extra in extra_rtl:
            path = extra.resolve()
            if not path.is_file():
                raise SystemExit(f"extra RTL file does not exist: {path}")
            if path.suffix.lower() == ".svh":
                if path not in include_files:
                    include_files.append(path)
            elif path not in rtl_files:
                rtl_files.append(path)

    if output_dir.exists():
        if not args.force:
            raise SystemExit(f"Output directory already exists: {output_dir}. Use --force to overwrite generated files.")
    else:
        output_dir.mkdir(parents=True)

    tests_dir = output_dir / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)

    dut_package = args.dut_package or args.top_module
    dut_class = args.dut_class or f"DUT{args.top_module}"
    array_patterns = tuple(args.array_patterns or DEFAULT_ARRAY_PATTERNS)
    top_safe = safe_identifier(args.top_module)

    normalized_filelist = output_dir / "rtl_filelist.f"
    filelist_lines = []
    for path in rtl_files:
        candidate = resolve_path(path, module_base)
        filelist_lines.append(str(candidate.resolve() if candidate.exists() else path))
    write_text(normalized_filelist, "\n".join(filelist_lines) + "\n")

    include_filelist = output_dir / "rtl_include_files.f"
    include_lines = [str(path.resolve()) for path in include_files]
    write_text(include_filelist, "\n".join(include_lines) + ("\n" if include_lines else ""))

    write_text(
        tests_dir / "dut_api.py",
        render(
            DUT_API_TEMPLATE,
            top_module=args.top_module,
            dut_package=dut_package,
            dut_class=dut_class,
            clock_name=args.clock_name,
            reset_name_repr=repr(args.reset_name),
            reset_active_value=args.reset_active_value,
            array_patterns_repr=repr(array_patterns),
        ),
    )
    write_text(tests_dir / "test_env_smoke.py", render(SMOKE_TEMPLATE, top_module_safe=top_safe))
    write_text(
        tests_dir / "test_internal_deposit.py",
        render(REG_TEST_TEMPLATE, top_module_safe=top_safe, known_reg_repr=repr(args.known_reg)),
    )
    write_text(
        tests_dir / "test_sram_deposit.py",
        render(
            SRAM_TEST_TEMPLATE,
            top_module_safe=top_safe,
            known_sram_repr=repr(args.known_sram),
            known_sram_addr=args.known_sram_addr,
        ),
    )
    write_text(output_dir / "pytest.ini", render(PYTEST_INI_TEMPLATE, dut_pythonpath=args.dut_pythonpath))
    write_text(output_dir / "run.sh", render(RUN_SH_TEMPLATE), executable=True)
    write_text(
        output_dir / "build_notes.md",
        render(
            BUILD_NOTES_TEMPLATE,
            top_module=args.top_module,
            dut_package=dut_package,
            dut_class=dut_class,
            clock_name=args.clock_name,
            reset_name_display=args.reset_name or "(not configured)",
            file_selection=args.file_selection,
            selected_file_count=len(rtl_files),
            selected_include_count=len(include_files),
            missing_units_display=", ".join(missing_units) if missing_units else "(none)",
        ),
    )
    write_text(
        output_dir / "env_config.json",
        json.dumps(
            {
                "rtl_dir": str(rtl_dir),
                "file_selection": args.file_selection,
                "selected_file_count": len(rtl_files),
                "selected_include_count": len(include_files),
                "missing_units": missing_units,
                "top_module": args.top_module,
                "clock_name": args.clock_name,
                "reset_name": args.reset_name,
                "reset_active_value": args.reset_active_value,
                "dut_package": dut_package,
                "dut_class": dut_class,
                "array_patterns": array_patterns,
                "known_reg": args.known_reg,
                "known_sram": args.known_sram,
                "known_sram_addr": args.known_sram_addr,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
    )

    print(f"Generated generic RTL verification environment at {output_dir}")
    print(f"RTL filelist: {normalized_filelist}")
    print("Next: build or place the DUT Python package on pytest pythonpath, then run ./run.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
