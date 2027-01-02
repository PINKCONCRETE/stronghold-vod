# 卫戍协议静态模板和精锐复核

[ArkHarness #135](https://github.com/ArkStrongholdRL/ArkHarness/pull/135) 把奖励模板接入读卡。[#136](https://github.com/ArkStrongholdRL/ArkHarness/pull/136) 将模板与现有识别器结合，用同格的详情和账本复核小人。录像扫描另有[实例队列与六帧动效](../../docs/ELITE.md)，可以读取操作之后的画面。ArkHarness 实时路径只消费已有信息，不会为了这些模板额外截图或点击。

本次只公布[汇总计数](elite/measurements.json)、检查脚本和复现方法。目录覆盖、自动读店、已定位小人的完整 ID、已有合成事件的落点支持分别计分。留空计入分母。截图之间可能相邻，尤其是金光前后的多帧。手头材料不足以估计独立对局的胜率或实机点击成功率。

## 自动商店

未绑定编队，使用 `Reader.read_shop`。输入不提供等级、选项数、奖励阶段或名称。与[初次互补实验](HYBRID.md)共用清单。版本与索引均有变化，当前表单列最终版本的结果。原报告中的耗时和内存只适用于当时测过的版本。

| 素材 | 帧 | 正确 / 可见卡 | 误认 | 留空 | 装备正确 / 可见装备 |
|---|---:|---:|---:|---:|---:|
| PC 原组 | 604 | 1,912 / 1,941 | 0 | 29 | 93 / 95 |
| 另五局免费奖励 | 59 | 173 / 177 | 0 | 4 | 3 / 3 |
| 另五局付费商店 | 71 | 355 / 356 | 0 | 1 | 65 / 65 |
| PC 合计 | 734 | **2,440 / 2,474** | **0** | **34** | **161 / 163** |
| 移动布局 | 2 | 9 / 9 | 0 | 0 | 1 / 1 |

- PC 的 57 个空槽都能定位，均未填入名字。137 帧付费商店没有误报奖励或返回免费选项。
- 597 帧 PC 奖励中，596 帧认出免费阶段，577 帧整行名字与可选槽位同时正确。对照只装 #135 的版本为 551 行。单张卡的分母只含可见卡，不能据此推算整行或选项可用率。
- 复用同一张画面重新建帧，1,765 个可选目标都接受原 ID，均未误判已领。有不同 ID 可供测试的 1,763 个目标都拒绝了错误 ID。一个弱目标没有被当成已替换。此项检查读数是否自洽，ID 来自识别器。
- 单独复查 #135 的一张移动奖励图，去掉控件和中间干员的全部卡面、立绘和字形后，旧版把未读出的格子当成已替换，修复版保留左右两个选项并停在中间空读。三人模板都移除时，两版均通过已有回退路径读到三人。这是定向缺库测试，结论限于该图。

## 小人身份与精锐

沿用[初版互补分支](https://github.com/PINKCONCRETE/ArkHarness/tree/45dd60b4c98429c8571eb56949bd8ee5922361cd)作为左侧。两侧主模型均为 v12，同一份精锐模型和词表。227 段固定位置轨迹包括 120 段合成后和 107 段普通状态，共 887 张局部画面。15 张无法在目录中唯一映射到预期 ID，单列。其余 872 张比较完整 ID，要求姓名、品阶和精锐对应同一条目录记录。

| 上下文 | 正确 | 误认 | 留空 |
|---|---:|---:|---:|
| 单帧，无历史详情 | 697 → 697 | 8 → 8 | 167 → 167 |
| 用同轨迹更早的强读数作为详情和账本代理 | **706 → 712** | **8 → 8** | **158 → 152** |

新增 6 个正确 ID 来自 3 段轨迹，其中棋盘 4 帧、备战区 2 帧。同格历史缺少账本、账本与详情冲突或历史记录来自相反变体时，两版间都没有新增输出。强行给出正确历史的试验只作诊断，不纳入上表。旧 v1 姿态库和发布的 v2 库在这些轨迹上的分组统计相同。

这些位置由清单预先指定。之前的[单帧试验](hybrid/REPORT.md)在 120 个已定位合成样本里读到 120 个名字，但精锐标志只对 95 个、错 1 个、空 24 个。认出姓名仍可能无法区分普通与精锐。实时路径要求已有详情与当前账本相符，同时主模型对相应品阶和变体的联合概率至少达到 0.80。没有用未来帧或标签生成在线提示。

## 双生花复奏录像

在 4 条录播的 9 局、135 回合上，先固定历史队列、格子和操作边界，测试六帧动效能否独立指向原落点。历史队列使用过 OCR，有 123 个普通副本消耗记录和对应落点。动效阶段对所有可见格同时打分，先排出首选、次选，再核对费用、占位和普通副本。首选格不从参考答案提供。

| 位置 | 有动效支持 | 未确认 | 已有落点 |
|---|---:|---:|---:|
| 棋盘 | 71 | 3 | 74 |
| 备战 | 49 | 0 | 49 |
| 合计 | **120** | **3** | **123** |

- 120 次中有 8 次依靠更换取帧起点的复查。复查只支持已有落点，至少两组同意且没有合格的竞争位置。分组间可能共享画面。
- 三个疑点的初次首选格都与队列一致。两次响应不足，一次分差不足。再试其他起点，仍没有两组达标。保留原队列记录，不把这三次计入确认数。
- 每一份动效模板都排除当前录播及同录播中的其他局。建库从 3 条录播选出 66 个合成和 35 个普通入手锚点，再按来源排除。每份实际用 41 至 101 个锚点。失败画面已用于诊断，不能当成完全盲测。
- 这是对已有队列的支持率。它不衡量漏掉多少合成、全盘小人检测率或可执行动作准确率。动效不会单独生成购买、合成或其他玩家动作。

## 资源和主题边界

[静态包](https://github.com/ArkStrongholdRL/ArkHarness-static/tree/bb054cc8745c02fbf9f64e002f2c989a894162a2/recognition)与 V3_1_2 对照。

| 项目 | 目录和索引 | 实际限制 |
|---|---|---|
| 身份 | 常规 142、备选 73、隐藏 2，共 217 个 ID 的立绘和有效姿态均齐 | 备选中只有 14 个名字出现在当前模型词表里，排除受保护项后只剩 2 个可以参与低置信姿态复核 |
| 立绘 | 商店和奖励各 699 条、695 种采样 | 有一组图跨 ID 相同，需结合其他证据。奖励另有 147 个标签对应的 300 张已复核卡面 |
| 装备 | 91 个图标参与竞争，覆盖当前所需的 70 种 | 5 种只在金色形态中出现。目录中有图不表示对应装备正在出售 |
| 小人 | 217 个默认外观和 278 套服装，正面 495、背面 486、额外动作 391 | 9 套外观只有正面。1,372 条姿态中 53 条使用下移 24 像素的局部窗口 |
| UI | 普通商店同款控件 12 个，免费奖励 9 个 | 这些控件在特定界面校准，不能保证任意 UI、分辨率和遮挡都能读出 |

已补阿斯卡纶和逻各斯的新外观。承曦格雷伊、烛煌、斩业星熊的更新模型未在本机缓存，仍使用原有外观。只公开识别所需的低分辨率样本和特征，重建源视图统计需要本地渲染包。

独立的主题诊断用冻结和刷新两个控件共同匹配，比较三个注册视图及相邻缩放。734 张 PC 画面中，681 张匹配 `ac_s_closur`，53 张拒答。两张移动布局均匹配 `ac_n_initial`。另取 8 条长录播的 47 帧，45 张匹配 `ac_s_closur`，2 张拒答。135 张进入战斗约 2 秒后的画面均拒答。没有逐帧的独立主题真值，也没有已确认的 `ac_n_iron` 实战样本。**这是主题诊断计数，不是主题准确率。** 结果不切换布局，不参与购买判断。

## 复现

### 固定版本和公开样图

以下 PowerShell 命令在 stronghold-vod 源码根目录执行。使用新的测试目录。只获取识别器依赖与静态数据，不启动设备或决策引擎。一般使用 ArkHarness 时，源码更新后按[上游说明](https://github.com/ArkStrongholdRL/ArkHarness/blob/36257fab3590a0840e9a01d17dcbbd1616fa460b/docs/local-vision/README.md)运行 `uv run tools/setup_workspace.py`。建库工具暂存在 `.local/` 的文件不会被新版读取。

```powershell
$b = "benchmarks/arkharness"
$lab = "local/elite-bench"
$ark = "$lab/merged"
uv venv --python 3.12 "$lab/env"
$py = (Resolve-Path "$lab/env/Scripts/python.exe").Path
uv pip install --python $py -r "$b/requirements.txt"
git clone --no-recurse-submodules https://github.com/ArkStrongholdRL/ArkHarness.git $ark
git -C $ark checkout --detach 36257fab3590a0840e9a01d17dcbbd1616fa460b
git -C $ark submodule update --init --checkout assets/static
if ((git -C "$ark/assets/static" rev-parse HEAD) -ne "bb054cc8745c02fbf9f64e002f2c989a894162a2") { throw "Unexpected static revision" }
& $py "$ark/tools/fetch_ocr.py"
& $py "$ark/tools/fetch_field_models.py"
& $py "$b/template_coverage.py" --static "$ark/assets/static" --field-meta "$ark/integrations/field-recognition/field_meta.json" --strict
& $py "$b/static_shop.py" --root $ark --example
```

样图是公开的 `samples/boss-right/shopExpanded.png`。预期 6 个名字、等级 4、0 个奖励误报。覆盖脚本还会打印三个文件的 SHA-256，可与[静态包校验表](https://github.com/ArkStrongholdRL/ArkHarness-static/tree/bb054cc8745c02fbf9f64e002f2c989a894162a2/recognition)比对。复核 495 套外观需另按建库顺序传入多个 `--render-pack`，脚本会核对姿态名字及顺序。

### 自备截图

采用[商店清单格式](README.md#3-用自己的帧复跑)，`--manifest` 可重复指定，不能重复同一张图。下面示例使用一份合并清单。两条命令分别执行自动识别与免费选项的领取前后复查，后一条只取免费行。移动布局使用 `--device mobile`。原实验按原组、额外免费、额外付费分开运行自动识别。

```powershell
& $py "$b/static_shop.py" --root $ark --manifest "$lab/cases.jsonl" --device pc --out "$lab/pc.json"
& $py "$b/recheck.py" --root $ark --manifest "$lab/cases.jsonl" --device pc --taken --out "$lab/ids.json"
```

上表的奖励单补丁对照使用合入 #135 的 [8b2a970](https://github.com/ArkStrongholdRL/ArkHarness/tree/8b2a97051ace52b923d4a1af187e198a06b50e59) 对应的版本，只运行 `recheck.py`。缺库测试分别用早期 #135 的 `156637a` 和修复版 `ff597b1`，两者仍支持读取本地索引。在独立副本中使用 `reward_subset.py --source <完整奖励索引> --out <测试副本>/.local/reward-templates.npz --drop-id char_249_mlyss`。全移除组再传 `--drop-id char_1012_skadi2 --drop-id char_4193_lemuen`。输出必须是新文件，脚本同时去掉控件，保留非目标字形。用只有这张奖励图的移动清单运行 `recheck.py --taken`，旧版单删组应因 `weak_taken=1` 返回非零状态。不要改日常使用的静态仓库。

### 小人完整 ID

按[初版互补步骤](HYBRID.md)另备 `$mix` 测试副本及其 v1 姿态库。两边使用相同的 `field_model.onnx`、`field_gold.onnx` 和 `field_meta.json`。脚本核对文件散列及存在的 `tools/recognition.json` 锁定版本。图像路径相对清单。每行使用已注册的 1280 × 720 画面、脚点和缩放。棋盘使用 `cell` 表示行、列，备战区改用从 0 开始的 `slot`。同一段必须有 `frame=0`，其他帧用相对帧号。移动、交换、身份或变体变化时拆段。以下仅示范格式。

```jsonl
{"image":"sample.png","track":"t1","frame":0,"region":"board","cell":[10,4],"x":603,"y":416,"scale":0.9,"name":"复奏","tier":3,"gold":false}
```

```powershell
& $py "$b/review_burst.py" --before $mix --after $ark --field "$lab/points.jsonl" --out "$lab/ids-field.json"
```

`plain` 和 `prior` 是上表两行。`oracle`、`stale`、`missing` 和 `mismatch` 注入已知 ID 做压力测试。目录中不存在相反形态的样本不参加对应分组的 ID 计分。

### 本地 UI 主题

在安装了 OpenCV 的 VOD 环境运行。按 `theme_probe.VARIANTS` 中的名称准备三个目录的本地透明控件 PNG。每行写相对于清单的 `image`，可以用 `theme` 额外标注已知皮肤，用 JSON 的 `null` 表示不应命中。

```sh
python benchmarks/arkharness/theme_probe.py --manifest local/screens.jsonl --initial local/ui/ac_n_initial --iron local/ui/ac_n_iron --closure local/ui/ac_s_closur
```

### 录像对照

在安装了本项目及对应本地适配器的环境中，按[精锐建库说明](../../docs/ELITE.md)准备一份独立于被测录播的动效库。要比较多局，在 `local/banks/` 里按局号放置 `<game>.jsonl` 和 `<game>.npz`。前者是实际建库标签，后者是命令生成的库。以下使用两局作命令示例，局号按本机清单调整。

```sh
python -m benchmarks.arkharness.elite_reference --input local/reference --jobs local/jobs.jsonl --controls local/controls --board local/board --cues local/cues.npz --banks local/banks --games 1 2
python benchmarks/arkharness/elite_replay.py --before local/off --after local/on --games 1 2
```

第一条需要 `boards.jsonl`、未启用动效的 `prep/game-<game>/prep_trace.jsonl` 与 `prep_ledger.jsonl`，必要时传入 `--settings`。原片清单还需包含建库标签引用的回合。脚本检查片源路径、轮次与证据关联。标签清单和库应由同一次建库产生，无法从中位数特征反推其来源。

第二条需要两组 `prep-ledger` + `prep-review --ledger --timeline` 产物。保持同一份轨迹、物品记录、选择结果和所有复核选项，只有实验组加 `--elite-templates`。按局拆分的输出可放在 `<根目录>/<game>/prep/game-<game>/`。只接受同一批未人工改写的事件，核对队列前后、合成副本、非合成轨迹、动作提案与落位时刻。不可配对或需要调查的变化会返回非零状态。原始视频、时间线、本机配置和训练素材不随报告分发。

#### 两轮纯模板扫描

| 对照 | 扫描和动作证据 | 如何开关精锐动效 |
|---|---|---|
| 单独接入 | [旧扫描器 ec02e1e](https://github.com/PINKCONCRETE/stronghold-vod/tree/ec02e1e2590b2728fc6e90b2f5fc7f3e5f3f715b) 从原片生成整备轨迹和队列 | 在[只接入精锐的 c46766f](https://github.com/PINKCONCRETE/stronghold-vod/tree/c46766fdda3a86ccaddf71d1e91e8e75e8a79f08) 中复用相同整备输入，仅重建队列和时间线 |
| 联合接入 | [含商店静态美术和拖动标题的 9137412](https://github.com/PINKCONCRETE/stronghold-vod/tree/91374123a37ea173df701291d3d3b0608a4cdcd3) 从原片重新扫描 | 复制同一组整备输入，分别运行启用和停用精锐动效的队列及时间线 |

两轮都用 10 Hz、`--templates-only`、`--dense`、开场延续、拖动修补、移动复核和物品来源。在本地保存完整识别资源与控件配置。原组使用 83 张补充卡面，部分来自被测录播。联合接入按原片排除同源补充卡面，传入 `--shop-art` 及标题字体，并使用更新的小人姿态和卡面库。控件、字形和其他通用资源可能与测试界面相同。两轮之间有多项变化，不能把所有差异都归因于精锐动效。每轮内部保持整备证据和参数相同。

用 `elite_replay.py` 加 `--reference local/reference` 可对齐历史队列。仅按同片、同局、同回合、同名及相差至多 400 毫秒配对，两侧都只有一个候选才成立。配对后单独核对原格和副本消耗。时间接近但名字不同、或一对多的情况保留为未配对。跨版本扫描时遇到缓存不匹配须重新生成对应输入。
