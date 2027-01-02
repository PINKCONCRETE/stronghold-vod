# ArkHarness 离线识别对照

最新的[静态模板与精锐复核](ELITE.md)提供了固定版本的索引检查、公开商店样例、同格 ID 对照和录像扫描复现流程。合入 #136 后，运行时统一从静态包加载三个索引。下文按早期提交复现当时的本地建库行为。

**互补识别**的[报告](hybrid/REPORT.md)和[复现步骤](HYBRID.md)覆盖上游、模型配合本地模板、联用独立奖励补丁三种配置，另含纯模板 VOD、装备、精锐小人和选项 ID 复核。

## 免费干员奖励专项

[本轮报告](results/REPORT.md) · [上一轮报告](previous/REPORT.md) · [上游源码](https://github.com/ArkStrongholdRL/ArkHarness/tree/ffe4a4a12f12bf0d825953959c5a0754daab581c) · [模板补丁](https://github.com/PINKCONCRETE/ArkHarness/commit/46ee73fa5b32519cabfc14c85b5bc42e6a22b454)

这组测试关注两个问题。精锐合成后的金光还没消退时，右边三张奖励能读对几张？不给等级和奖励提示时，ArkHarness 有几个选项能交给下一步？两版逐帧读取同一画面，不跨帧投票。仅测试离线识别，不操作游戏。

**本轮结果**（v0.8.0 基线，本地完整模板库）

| 指标 | 上游 | 模板版 |
|---|---:|---:|
| 主组已知阶段读卡，约 233 ms | 349 / 363（96.14%） | 359 / 363（98.90%） |
| 主组误认 / 留空 | 2 / 12 | 0 / 4 |
| 已知阶段下三个选项全部可选 | 107 / 121 | 117 / 121 |
| 完整商店入口返回至少一个免费选项 | 0 / 121 | 121 / 121 |
| 留出三局的已知阶段读卡 | 136 / 141 | 137 / 141 |
| 已知阶段读卡 P50 / P95 | 155.39 / 524.13 ms | 21.52 / 31.10 ms |
| 已知阶段读卡的峰值工作集 | 257.32 MiB | 144.35 MiB |

在这套 PC 商店皮肤上，上游经常读到了名称，却没有确认免费奖励阶段。完整入口的差距同时包含控件识别收益。单看已知阶段读卡，留出三局只多读对一张，整组可选仍是 43 / 47。66 帧 PC 付费商店没有误报免费选项，11 帧装备奖励的计分不变。

**模板覆盖率会显著影响结果。** [上一轮换库对照](previous/REPORT.md#同一批画面换模板库)里，仅用通用立绘读对 209 / 363 张，加入字形和控件后为 325 / 363，完整库为 359 / 363。下文提供了三种配置的建库步骤。

## 复现范围

| 手头材料 | 可以验证什么 |
|---|---|
| 只有本仓库 | 从计数和计时数据重建两轮报告，核对分母、留空原因、分位数、峰值和进程间波动 |
| 再准备两份公开源码、静态资源和 OCR 依赖 | 用上游自带的同一张付费商店截图检查两个入口，再裁卡、建库并验证索引 |
| 再准备自己的奖励截图、标签和本地模板 | 对自己的样本跑完整 A/B，包括金光、普通商店和装备对照 |

仓库不分发录播、原图、截取的卡面、字库、模型、人工答案或逐帧预测。第三方可以逐项重算已发布的汇总统计，无法仅凭汇总反查每张卡的真值，或逐像素重放原 606 帧。公开截图没有合成金光，建库自检不计入准确率。

### 1. 仅用标准库重算

在 `stronghold-vod` 源码根目录运行。Python 3.11 或 3.12 均可。`--check` 只校验，不写文件。去掉它会从 CSV 重新生成对应的 `REPORT.md`。

```sh
python benchmarks/arkharness/report.py --check
python benchmarks/arkharness/report.py benchmarks/arkharness/previous --check
```

可选的评分器测试用 `python -m unittest discover -s tests -p test_arkharness_benchmark.py`。需安装 NumPy，主题诊断测试还需要 OpenCV。

- [counts.csv](results/counts.csv) 将相同的单帧计分结果归为一行。每列乘 `frames` 后求和。分母为 `correct + wrong + blank`。`weak` 和 `unresolved` 是留空的子集。`observed`、`portrait`、`title` 是通过门槛的视觉匹配，包含 ID 未绑定的情况。
- [trials.csv](results/trials.csv) 每个独立进程一行。`ms` 是排序后的逐帧毫秒数，不保留原始顺序。`peak_mib`、`cold_ms`、`cpu_cores` 是该进程的测量值。
- [revisions.json](results/revisions.json) 固定两份 ArkHarness 源码及各自的 `assets/static`。旧实验的[版本记录](previous/revisions.json)还列出了可移植的公开补丁。

### 2. 从干净目录跑公开样例

以下为 Windows PowerShell，使用 Git、uv 和 Python 3.12。先在 `stronghold-vod` 根目录打开终端，下面的变量在同一会话中沿用。安装依赖和获取静态资源需要联网。只初始化 `assets/static`，不用游戏引擎、设备或私有截图子模块。

```powershell
$bench = "benchmarks/arkharness"
$lab = "local/bench"
$base = "$lab/base"
$candidate = "$lab/candidate"
$refs = Get-Content "$bench/results/revisions.json" -Raw | ConvertFrom-Json
uv venv --python 3.12 "$lab/env"
$py = (Resolve-Path "$lab/env/Scripts/python.exe").Path
uv pip install --python $py -r "$bench/requirements.txt"

git clone --no-recurse-submodules https://github.com/ArkStrongholdRL/ArkHarness.git $base
git clone --no-recurse-submodules https://github.com/PINKCONCRETE/ArkHarness.git $candidate
git -C $base checkout --detach $refs.base
git -C $candidate checkout --detach $refs.candidate
foreach ($root in @($base, $candidate)) {
    git -C $root submodule update --init --checkout assets/static
    & $py "$root/tools/fetch_ocr.py"
}

& $py "$bench/benchmark.py" --base $base --candidate $candidate --example --out "$lab/demo-paid"
```

`--example` 只读取上游的 [shopExpanded.png](https://github.com/ArkStrongholdRL/ArkHarness/blob/ffe4a4a12f12bf0d825953959c5a0754daab581c/samples/boss-right/shopExpanded.png)。预期两版在两个入口均读对 6 张、等级 IV、免费选项为 0。出现空行、等级不符或触发奖励时程序会报错。

下面可选的自检从这张图的第 2–6 格提取干员模板，调用补丁里的建库命令并在原图检查读回。**建库命令会替换该目录下的 `.local/reward-templates.npz`，请在独立的测试副本中运行。** 预期回读 5/5，这只说明裁切、ID 顺序和索引加载一致。测自己的奖励前请用独立样本重建索引。

```powershell
& $py "$bench/calibrate.py" --candidate $candidate --example --out "$lab/demo-bank"
Push-Location $candidate
& $py -m tools.build_reward_templates --library ../demo-bank/bank.json
Pop-Location
& $py "$bench/calibrate.py" --candidate $candidate --verify-example
```

### 3. 用自己的帧复跑

先按片源或对局分开校准集和评测集。同一次合成的不同帧放在同一侧。录像应先校准至 ArkHarness 的 1280×720 画面。支持 PNG、JPEG 或连续排列的 8 位三通道 BGR 文件（`.bgr`、`.pc`、`.phone`，无文件头）。设备布局由 `device` 指定。

**评测清单**保存为 `local/bench/cases.jsonl`，每行一个 JSON 对象，图片路径相对清单。以下仅示范格式，名称与截图由复核人给出。只有计时标记为 `true` 的帧进入相应的性能测试。

```jsonl
{"image":"test/offer.png","device":"pc","level":5,"group":"operator","names":["银灰","塞雷娅","能天使"],"time_cards":true,"time_shop":true}
{"image":"test/single.png","device":"pc","level":4,"group":"single","names":["锏"]}
{"image":"test/paid.png","device":"mobile","level":4,"group":"paid","names":["蜂鸣器","奥斯塔","复奏","忍冬","伺夜","初雪"]}
```

- `level` 是商店等级 1–6。`names` 按画面从左到右排序。奖励取最右三格，`single` 只取末格。`paid` 按等级填写整行 4、5、5、6、6、6 格，售罄或未标注位填 `null`，这些格子不进卡数分母。`item` 是三件装备奖励。
- `operator` 用于普通自备三选一。与本报告对齐时才用 `early`、`main`、`late`、`extra`、`blind`、`native_reward`、`native_paid`。每个文件路径只接收一次。
- `device` 用 `pc` 或 `mobile`，默认 PC，`native_` 组默认移动布局。默认模式分别为 `mode_multi_hard` 和 `mode_single_20`，可用 `--mode` 为两版统一指定。当前不注入当局自选编队记录。

**校准清单**保存为 `local/bench/calibration.jsonl`，使用不同对局的稳定截图，避开卡面上升动画。只给想截的格子填 `cards`。这里的键从画面最左侧的格子起按 1 计数，包含装备格和空格，值是静态表里的 `charId`。同一个 ID 可以放多张不同皮肤的参考图。

```jsonl
{"image":"ref/lv1.png","level":1,"tier":true}
{"image":"ref/lv2.png","level":2,"tier":true}
{"image":"ref/lv3.png","level":3,"tier":true}
{"image":"ref/lv4.png","level":4,"tier":true,"empty":3,"zero_cost":4}
{"image":"ref/lv5.png","level":5,"tier":true}
{"image":"ref/lv6.png","level":6,"tier":true}
{"image":"ref/operators.png","level":4,"cards":{"2":"char_346_aosta","3":"char_4031_liesel"}}
```

`calibrate.py` 从本次补丁的 `assets/calib` 读取实际坐标。只做卡面库时可以只保留最后一种记录，至少覆盖两个 ID。PC 控件需要每级一张清晰的等级标志，VI 级还会取满级提示。`empty` 和 `zero_cost` 分别指向一个空位和一张零费卡，数字都是从 1 开始的格号。示例中 IV 级第 3 格必须为空、第 4 格必须显示零费。移动布局只裁卡面。`--exclude` 检查像素完全相同的图，不会发现同一段视频的相邻帧。

```powershell
& $py "$bench/calibrate.py" --candidate $candidate --manifest "$lab/calibration.jsonl" --exclude "$lab/cases.jsonl" --out "$lab/ref"
Push-Location $candidate
& $py -m tools.build_reward_templates --library ../ref/bank.json --controls ../ref/canonical
Pop-Location
& $py "$bench/benchmark.py" --base $base --candidate $candidate --manifest "$lab/cases.jsonl" --out "$lab/run-01" --repeats 5
& $py "$bench/report.py" "$lab/run-01" --check
```

按实际材料选择建库参数。没有控件时省略 `--controls`，此时冻结按钮读不出时不能靠控件模板补判。仅有两张参考卡只适合检查流程。增加同皮肤卡面、立绘和字形后再比较准确率。每次重跑请用新的输出目录。`--repeats 0` 只计分，省去反复计时。

本轮使用的库有以下几部分。材料均由使用者在本地准备，示例命令只说明怎样组合它们。

| 输入 | 参考运行 |
|---|---|
| `--library` 的 `observations` | 300 张 58×74 整卡，含 140 个干员 ID 的 293 张样本和 7 张非干员干扰样本。选图时排除了评测的四个片源 |
| `--library` 的 `portraits` | 698 张 180×360 立绘，覆盖 217 个干员 ID，含皮肤 |
| `--font` | 本地 Noto Sans SC 可变字体，构建器按静态表生成 281 个字形标签，包含 66 个非干员干扰标签 |
| `--controls` | 同一 PC 商店皮肤的 9 张控件图。零费徽标、空槽、六级标志和满级提示 |
| 两边相同的 `.local/shop-templates.npz` | 上游付费商店可选索引，含 272 个干员及 91 个装备标签。与免费奖励索引相互独立 |

`bank.json` 中的 `observations` 和 `portraits` 都是数组，每项为 `{"id":"char_346_aosta","file":"relative/path.png"}`。文件路径相对该 JSON。非干员干扰样本可以使用 `negative/` 前缀，只参与竞争。可给同一 ID 的近似样本指定相同的 `group`，按顺序选首张可用图。也可用 `--assets` 从自备的 Stronghold-Protocol `public/assets` 加载通用立绘，覆盖范围会不同。

```powershell
# 仅在已经备齐相应资源时，用这一组命令代替上面的最小建库命令。
foreach ($root in @($base, $candidate)) {
    Push-Location $root
    & $py -m tools.build_shop_templates ../assets
    Pop-Location
}
Push-Location $candidate
& $py -m tools.build_reward_templates --library ../ref/bank.json --font ../NotoSansSC-VF.ttf --controls ../ref/canonical
Pop-Location
```

如需重做[上一轮模板库对比](previous/REPORT.md#同一批画面换模板库)，在候选副本中依次使用以下两条建库命令，每次建库后用同一份清单、一个新输出目录跑一次 `benchmark.py`。比较 `cards` 入口的 `main` 组。最后按上面的完整配置重建第三次。

```powershell
& $py -m tools.build_reward_templates --assets ../assets
# 先完成第一轮计分，再换库。
& $py -m tools.build_reward_templates --assets ../assets --font ../NotoSansSC-VF.ttf --controls ../ref/canonical
```

请仅用可信源码和素材。两侧在独立进程中运行各自的 ArkHarness。识别阶段通过 `OfflineController` 注入本地画面，不连接设备。临时目录中有本轮读数，结束后清理。上游的本地采样逻辑可能在源码副本中保留诊断文件。不要公开整个运行目录。

## 读表时要注意的边界

**取样。** 主组来自 4 个片源的 9 局。121 个已定位的合成奖励窗口各取标记起点后第 2、7、15 帧，按 30 fps 约为 67、233、500 ms。三个时点各自计分，不相加当作 363 次独立事件。另有 115 个三选一窗口（约 200 ms）、2 个单张、11 个装备、66 个付费商店。另留出同片源的 3 局，按约半秒间隔、空槽亮度和绿色价签筛选、去重，在两版读取前锁定 47 帧的目视标签。移动布局仅有 1 张还原尺寸的奖励裁图和 1 张上游付费图。合计 604 张 PC 画面和 2 张移动布局画面。

主组参与过调参。留出局没有参与这一步，但仍共享片源和 UI。筛选本身要求奖励特征可见，不能用这些数估计从整场录播发现奖励的召回率。PC 录像先归一成 1280×720，再取 `frame[72:720, 64:1216]` 并用双线性插值恢复至 1280×720，以对齐底部商店。这样会损失顶部信息。已对齐的原生截图无需重复处理。

**入口和计分。** `cards` 提供等级、是否免费和目标格数，图像以外不传入答案或干员 ID。`shop` 调用 `Reader.read_shop`，只给画面和运行模式。两个入口都按真实布局对应回引擎槽位。逐卡正确要求返回的商店 ID 对应名称与标注相同。有别的名字算错，无结果算空。`all_names` 只检查名字，`offered` 要有至少一个实际免费选项，`whole` 还要求所有目标槽位都可选且没有多余名字。`phase` 和 `level` 分别记录识别为奖励阶段及等级正确的帧数。付费行的 `offered` 用于观察误报。

**模型边界。** 模板版只在确认的免费干员行使用纯模板依次匹配卡面、脸部、字形。相似度至少 0.84，且领先其他 ID 至少 0.085。同一干员多皮肤共用一个竞争 ID。冻结按钮不明确时，控件、空位和干员匹配可协助判定。普通商店、装备、未确认行和其他控件仍可能用原分类器或 OCR。主组模板版留空的 4 张有视觉匹配，但没有可用的唯一商店 ID。本次没有提供当局自选编队记录。报告只评价读卡与奖励选项，未验证对局操作、资金、完整状态或精锐小人。

**计时。** Windows 11 x64，i7-13650HX，16 GiB 内存，Python 3.12.16，CPU 识别，依赖版本见 [requirements.txt](requirements.txt)。PC 每局按窗口顺序等距取 4 组，三个时点共 108 帧。完整入口从其中 36 张中间帧隔张取 18 张。两边各跑 5 轮，交替先后，同一轮不并发。每个进程预热 4 次。`OPENBLAS_NUM_THREADS`、`OMP_NUM_THREADS` 和 `MKL_NUM_THREADS` 都设为 1，Maa 和 ONNX 内部仍可能多线程。每轮的计时读数需与其计分结果一致。

延迟从已解码画面开始，含创建 `Frame`、读取、目录映射和选项整理。进程内启动至首结果包括导入、初始化和首帧读取。峰值取 Windows 进程峰值工作集，CPU 核数为测量循环的进程 CPU 秒除以墙钟秒，循环含解码。每轮先对帧耗时作线性插值求 P50、P95，再给出五轮的中位数和最小–最大值。完整入口可能提前返回或走不同分支，需连同成功率阅读。不同机器、模型缓存和材料会改变绝对耗时。

## 复查上一轮

[上一轮](previous/REPORT.md)基于 v0.7.0 的 `23d8b86`，本轮基于 v0.8.0 的 `ffe4a4a`。旧结果从当时保存的离线输出重新计分，逐帧对齐原始的正确、错误、留空、可选和整组可选统计。两次计时分别采集。旧模板版是变基前的本地提交，两版的 `git patch-id --stable` 相同。要在旧基线上复跑，另备两份干净副本，基线和候选均检出 `previous/revisions.json` 的 `base`，只在候选副本执行 `git cherry-pick --no-commit 46ee73fa5b32519cabfc14c85b5bc42e6a22b454`，再初始化两边的旧静态资源并重建索引。候选副本需要先获取对应的公开提交。

使用完整 Git 副本且初始化过静态子模块时，脚本将各自的 HEAD 写入 `revisions.json`。未提交的修改和本地索引不会被记录，使用移植补丁时请另外记录补丁版本及建库材料。
