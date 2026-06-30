# rtl-verif-env-generator 使用说明

本文档面向使用者，说明如何用 `rtl-verif-env-generator` 从一个 RTL 目录和指定 top module 生成最小 Python/pytest 验证环境。

## 适用场景

当你有一个 RTL 目录，例如：

```text
/nfs/home/zhaoxinran/project/XiangShan-BT/build/rtl
```

目录下有很多 `.sv` / `.v` / `.svh` 文件，但你只想针对某个指定 top module 生成验证环境，并且只编译这个 top 及其依赖的子模块文件时，可以使用这个 skill。

生成的环境支持：

- 自动生成 top 依赖闭包 filelist
- 生成 pytest DUT 环境骨架
- 生成 smoke tests
- 默认生成 FST 波形和 coverage artifact
- 通过 `GetInternalSignal` + `ImmSet` 或 `AsImmWrite()+Set()` 初始化内部 reg
- 通过 `GetInternalSignal(..., is_array=True)` + 同样的 immediate-write 接口初始化 SRAM-like array

## 输入要求

至少需要提供：

- RTL 目录：`--rtl-dir`
- top module 名称：`--top-module`
- 输出目录：`--output-dir`
- 时钟名：`--clock-name`，默认是 `clock`

可选提供：

- reset 信号名：`--reset-name`
- DUT Python package 名：`--dut-package`
- DUT class 名：`--dut-class`
- 已知内部 reg 名：`--known-reg`
- 已知 SRAM/array 名：`--known-sram`
- 缺失的额外 RTL 文件：`--extra-rtl`

## 基本用法

```bash
python /nfs/home/zhaoxinran/.codex/skills/rtl-verif-env-generator/scripts/generate_env.py \
  --rtl-dir /nfs/home/zhaoxinran/project/XiangShan-BT/build/rtl \
  --top-module MyTop \
  --clock-name clock \
  --reset-name reset \
  --dut-package MyTop \
  --dut-class DUTMyTop \
  --output-dir /nfs/home/zhaoxinran/project/mytop_ut
```

生成完成后，输出目录里会包含：

```text
mytop_ut/
  rtl_filelist.f
  rtl_include_files.f
  build_notes.md
  env_config.json
  pytest.ini
  run.sh
  tests/
    dut_api.py
    test_env_smoke.py
    test_internal_deposit.py
    test_sram_deposit.py
```

## filelist 生成规则

默认使用：

```bash
--file-selection closure
```

这表示脚本不会把 RTL 目录下所有 `.sv` 文件都放进 `rtl_filelist.f`，而是：

1. 找到定义 `top_module` 的文件。
2. 扫描 top 文件中实例化的子模块。
3. 递归加入子模块文件。
4. 加入被 `import Pkg::*` 或 `Pkg::symbol` 引用的 package 文件。
5. 记录 ``include "xxx.svh"`` 引用到 `rtl_include_files.f`。
6. 排除无关 RTL 文件。

`rtl_filelist.f` 是编译用 filelist。  
`rtl_include_files.f` 只是记录 include/header 文件，通常不要把 `.svh` 当作独立编译单元。

## 补充缺失文件

如果生成后的 `env_config.json` 里有：

```json
"missing_units": ["VendorBlackbox"]
```

说明 top 依赖闭包中发现了实例化，但没有在 RTL 输入中找到对应定义。可以用 `--extra-rtl` 补充：

```bash
python /nfs/home/zhaoxinran/.codex/skills/rtl-verif-env-generator/scripts/generate_env.py \
  --rtl-dir /nfs/home/zhaoxinran/project/XiangShan-BT/build/rtl \
  --top-module MyTop \
  --clock-name clock \
  --output-dir /nfs/home/zhaoxinran/project/mytop_ut \
  --extra-rtl /path/to/vendor/VendorBlackbox.sv \
  --force
```

如果 RTL 中大量使用宏生成模块名、条件编译或复杂 generate，闭包解析可能不完整。此时再使用全量模式：

```bash
--file-selection all
```

全量模式会把 RTL 输入中的可编译 `.sv` / `.v` 文件都写入 `rtl_filelist.f`。

## 指定内部 reg/SRAM 初始化测试

如果已经知道内部 reg 层级名，可以传：

```bash
--known-reg 'MyTop.u_core.state_q'
```

生成的 `test_internal_deposit.py` 会尝试对它执行 `ImmSet` 并立即读回。

如果已经知道 SRAM-like array 层级名，可以传：

```bash
--known-sram 'MyTop.u_cache.data_array.Memory' \
--known-sram-addr 0
```

生成的 `test_sram_deposit.py` 会执行：

```python
env.deposit_internal_array_word(name, addr, value)
```

注意：内部 reg/SRAM 初始化依赖 DUT Python package 支持内部信号访问。DUT 需要能提供：

- `GetInternalSignalList`
- `GetInternalSignal`
- `RefreshComb`
- `ImmSet` 或 `AsImmWrite()+Set()`
- `SetWaveform` / `GetWaveFormat`，用于默认 FST 波形

如果 `GetInternalSignalList("")` 返回空列表，通常说明 DUT 编译时没有打开 mem-direct / xsignal / VPI 等内部信号导出能力。

## 生成后如何运行

生成环境后，还需要先完成 DUT Python package 的编译或放置。

生成环境默认期待：

```text
dut package: --dut-package
dut class:   --dut-class
```

这些信息会写入 `build_notes.md`。

DUT package 可导入后，进入输出目录运行。默认要求 DUT 是 FST tracing 版本，并会写出 `.fst`；如果只是临时调试无波形运行，显式设置 `DUT_DISABLE_WAVEFORM=1`。


```bash
cd /nfs/home/zhaoxinran/project/mytop_ut
./run.sh
```

或者：

```bash
python -m pytest -q tests
```

## 常见问题

### 找不到 top module

报错类似：

```text
Top module 'MyTop' was not found in the RTL inputs
```

检查：

- `--top-module` 是否写的是 Verilog module 名，不是文件名
- RTL 是否在 `--rtl-dir` 下
- 是否应该通过 `--filelist` 指定已有 filelist

### 编译缺少某个子模块

先看 `env_config.json` 里的 `missing_units`。  
如果缺失的是 vendor cell、blackbox、stub，用 `--extra-rtl` 补。

### 生成的 filelist 顺序不满足工具要求

脚本会尽量按依赖优先排序，但它不是完整 SystemVerilog elaborator。  
如果工具对 package/header/宏顺序有额外要求，可以手动调整 `rtl_filelist.f`，或者提供已有 `--filelist` 作为输入。

### 没有生成波形

生成环境默认调用 `SetWaveform(... .fst)`。如果测试直接退出或没有 `.fst`，检查 DUT 是否用 FST tracing 编译，例如 picker/verilator 需要生成 `TRACE=fst` 或等价配置。不要把默认测试改成静默无波形；只有明确不需要波形时才设置 `DUT_DISABLE_WAVEFORM=1`。

### 内部信号写不进去

如果 `ImmSet` 后 `after_write` 不是目标值，优先检查：

- 内部信号名是否是生成后 DUT 暴露的真实层级名，例如 picker 可能加上 `<Top>_top.<Top>.` 前缀
- DUT 是否开启内部信号访问 metadata
- 该信号是不是 wire/组合逻辑，立即被 RTL 逻辑覆盖
- SRAM 名是否需要 `is_array=True` 访问

## 推荐工作流

1. 先只生成环境和闭包 filelist。
2. 检查 `rtl_filelist.f` 和 `env_config.json`。
3. 根据 `missing_units` 补 `--extra-rtl`。
4. 用项目本地编译流程生成 DUT Python package。
5. 跑 `test_env_smoke.py`。
6. 从 `GetInternalSignalList` 或 offset/xsignal metadata 中确认真实内部 reg/SRAM 名。
7. 增加 `--known-reg` / `--known-sram` 后重新生成或手动更新测试。
8. 确认 `tests/data/<date>/` 下存在非空 `.fst`；若 top 没有 SRAM，SRAM 测试应断言候选列表为空，而不是 skip。

