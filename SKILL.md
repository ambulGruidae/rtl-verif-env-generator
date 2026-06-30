---
name: rtl-verif-env-generator
description: Generate a generic Python pytest verification environment for an arbitrary RTL folder and specified top module, including DUT package build guidance, filelist handling, smoke tests, default FST waveform/coverage artifacts, and helpers for initializing internal regs and SRAM-like arrays through GetInternalSignal, ImmSet or AsImmWrite/Set, and RefreshComb. Use when Codex is asked to turn RTL/SystemVerilog/Verilog sources into a simple reusable DUT verification harness or to scaffold internal state deposit tests without hard-coding a module-specific environment.
---

# RTL Verification Environment Generator

## Core Rule

Treat any existing module-specific environment as an example only. Never hard-code names from the example design into generated outputs: no fixed module names, hierarchy paths, lane counts, bore/debug ports, reset-done signals, SRAM suffixes, or business-level APIs.

The generated environment must be driven by the user's inputs and by probes from the generated DUT package:

- RTL directory or filelist
- top module name
- clock name
- optional reset name and reset polarity
- optional SRAM/internal-array name patterns
- optional known internal reg/SRAM names for smoke tests

## Workflow

1. Inspect the RTL input.
   - Confirm the RTL directory exists.
   - Generate or normalize a filelist from `.sv`, `.v`, and `.svh` files if the user did not provide one.
   - Check that `module <top_module>` appears in the sources. If not found, stop and ask for the real top or filelist.
   - By default, build a top dependency closure instead of compiling every file under the RTL directory. Locate the file defining `top_module`, recursively add files defining instantiated child modules/interfaces and referenced packages, and record directly included `.svh` files.
   - If the RTL uses macros or generated names that hide instantiations from text scanning, use `--extra-rtl` for required files or `--file-selection all` as the explicit fallback.

2. Build or identify the DUT Python package.
   - Prefer the local project build flow if it already exists.
   - If the user expects a new generated harness, use `scripts/generate_env.py` to create the pytest environment around an existing or future DUT package.
   - The DUT package must expose `Step`, `Finish`, `InitClock`, `GetInternalSignalList`, `GetInternalSignal`, and `RefreshComb`; it should expose `SetWaveform`, `GetWaveFormat`, and `SetCoverage` when waveform/coverage artifacts are expected.
   - Build new picker/verilator DUT packages with FST tracing enabled by default. Do not accept a silent no-waveform run unless the user explicitly disables waveforms; the generated wrapper may be run with `DUT_DISABLE_WAVEFORM=1` only for deliberate no-waveform debugging.
   - Internal reg/SRAM initialization requires a generated internal-signal configuration such as mem-direct/xsignal metadata. Without that metadata, `GetInternalSignal` may return `None`.

3. Generate the environment.
   - Run `scripts/generate_env.py` with explicit arguments. Use `--help` if uncertain.
   - Pass only generic names and configuration. Do not pass example-design hierarchy names unless the user supplied them for this new RTL.

4. Validate with smoke tests and artifacts.
   - Run the generated `test_env_smoke.py`.
   - Confirm the run creates non-empty `.fst` files under `tests/data/<date>/` unless waveforms were explicitly disabled.
   - If a known reg name is available, run `test_internal_deposit.py`. If the DUT package adds wrapper hierarchy such as `<Top>_top.<Top>.reg`, use names from `GetInternalSignalList` or the exported offset/xsignal metadata, not the raw RTL name.
   - If a known SRAM/array name is available, run `test_sram_deposit.py`.
   - If no known SRAM/array is available, do not skip silently: verify the candidate array list is empty, or fail and require the user to choose a real array name.
   - If no known internal names are available, use the generated list test first, then choose names from the DUT's actual `GetInternalSignalList` output.

## Generator Quick Start

Example:

```bash
python /path/to/rtl-verif-env-generator/scripts/generate_env.py \
  --rtl-dir ./rtl \
  --top-module MyTop \
  --clock-name clock \
  --reset-name reset \
  --dut-package MyTop \
  --dut-class DUTMyTop \
  --output-dir ./mytop_ut
```

The default file selection mode is `closure`, so `rtl_filelist.f` contains only the discovered top file, child module/interface files, referenced package files, and any compile files passed through `--extra-rtl`. Header files referenced through ``include`` are written to `rtl_include_files.f` for auditing and include-path setup; they are not placed in the compile filelist as standalone compilation units.

Fallback for complex RTL:

```bash
python /path/to/rtl-verif-env-generator/scripts/generate_env.py \
  --rtl-dir ./rtl \
  --top-module MyTop \
  --clock-name clock \
  --output-dir ./mytop_ut \
  --extra-rtl ./rtl/vendor_cell.sv \
  --extra-rtl ./rtl/required_blackbox_stub.sv
```

Use `--file-selection all` only when the dependency closure is too hard to infer safely.

Optional smoke-test anchors:

```bash
python /path/to/rtl-verif-env-generator/scripts/generate_env.py \
  --rtl-dir ./rtl \
  --top-module MyTop \
  --clock-name clock \
  --dut-package MyTop \
  --dut-class DUTMyTop \
  --output-dir ./mytop_ut \
  --known-reg 'MyTop.u_core.state_q' \
  --known-sram 'MyTop.u_cache.data_array.Memory' \
  --known-sram-addr 0
```

The script scaffolds the Python environment. It does not pretend to know how every project compiles RTL. If no generated DUT package exists yet, use the produced `rtl_filelist.f` and `build_notes.md` as the handoff point for the local picker/toffee/verilator build flow, then rerun tests after the package is available. For picker/verilator flows, prefer `--access-mode MEM_DIRECT`, coverage enabled when requested, and FST waveform generation enabled; if `ccache` cannot write the default home cache, set `CCACHE_DIR` to a writable directory such as `/tmp/<project>-ccache`.

## Filelist Closure Rules

Use the generator's default closure mode when the user gives a large RTL directory such as `/path/to/build/rtl` and asks to compile only a specified top and its submodules.

Closure mode:

- indexes `module`, `interface`, and `package` definitions across the RTL inputs
- starts from `top_module`
- recursively follows normal and parameterized instantiations
- adds packages referenced through `import Pkg::*` or `Pkg::symbol`
- records local ``include "file.svh"`` files found beside the source file or under the RTL root in `rtl_include_files.f`
- writes only selected files to `rtl_filelist.f`
- orders selected compile files dependency-first where the text scan can infer dependencies

Do not claim this is a complete SystemVerilog elaborator. Macro-generated module names, conditional compilation, vendor encrypted files, and black boxes may need `--extra-rtl`, an explicit input filelist, or `--file-selection all`.

## Generated API Shape

The generated `tests/dut_api.py` should stay small and generic:

- `create_dut(request)`
- `DutEnv.Step(cycles)`
- `DutEnv.Finish()`
- `DutEnv.get_internal_signal_names(prefix="")`
- `DutEnv.get_internal_signal(name, index=-1, is_array=False)`
- `DutEnv.deposit_internal_signal(name, value, step_cycles=0, refresh_comb=True)`
- `DutEnv.deposit_internal_signals(deposits, step_cycles=0, refresh_comb=True)`
- `DutEnv.get_internal_array(name)`
- `DutEnv.get_internal_array_names(prefix="", patterns=None)`
- `DutEnv.deposit_internal_array_words(name, writes, step_cycles=0, refresh_comb=True)`
- `DutEnv.deposit_internal_array_word(name, addr, value, step_cycles=0, refresh_comb=True)`

Do not generate module-specific prediction, training, bus, debug, or coverage APIs unless the user explicitly asks for that module's behavior.

## SRAM/Internal Array Handling

Do not assume one fixed SRAM hierarchy suffix. Treat patterns as filters only, then verify each candidate by calling `GetInternalSignal(name, is_array=True)`. When no known SRAM is configured, the generated test should assert that the candidate list is empty instead of skipping; this distinguishes a true no-SRAM top from an incomplete test.

Default candidate patterns are intentionally broad:

- `.array.array_ext.Memory`
- `.Memory`
- `mem`
- `ram`
- `sram`

If a user gives an exact SRAM name, prefer that exact name over pattern matching.

## Failure Handling

- If the top module cannot be found in RTL, ask for the correct top or filelist.
- If closure mode misses a required module, add the missing source with `--extra-rtl` first; use `--file-selection all` only as a broad fallback.
- If importing the DUT package fails, report that the compile/package step is missing and point to `build_notes.md`; then build or locate the package when the user asked to run the environment.
- If waveform setup exits or no `.fst` appears, check whether the DUT was compiled with FST tracing. Rebuild with tracing instead of hiding the issue behind a no-waveform run.
- If `GetInternalSignalList` is empty, say internal access metadata is missing or disabled.
- If a known reg name from raw RTL is missing, inspect `GetInternalSignalList`/offset metadata for wrapper prefixes before changing the test intent.
- If a reg/SRAM deposit cannot read back the target value immediately after `ImmSet` or `AsImmWrite()+Set()`, report the exact signal and value; do not paper over it with additional cycles.
