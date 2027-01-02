# 复现商店与精锐识别对照

本文固定初版互补分支。使用合入 #135 和 #136 的版本时，请按[新版复现步骤](ELITE.md)加载静态包。新版的 `.local/` 只暂存建库结果。

[结果](hybrid/REPORT.md) · [匿名原始统计](hybrid/measurements.json) · [上一轮奖励专项与清单格式](README.md)

从 stronghold-vod 源码根目录运行。汇总只包含计数、无顺序的耗时、进程统计和版本号。没有私有录播时可以重算每张表、检查两种商店入口和公开付费样例。重做准确率实验需要自行准备对应布局的图片、独立标签、模板与本地模型。原始 604 张 PC 画面没有分发。

## 1. 按发布时的分母重算

重算历史报告只需 Python 3.11 或更新版本。去掉 `--check` 会更新本地报告。下面第二条测试命令还需 NumPy，主题诊断测试需 OpenCV。

```sh
python benchmarks/arkharness/hybrid_report.py --check
python -m unittest discover -s tests -p test_arkharness_benchmark.py
```

`hybrid_report.py` 检查相同格子的对照增减、类别和分母、精锐前后区域合计、ID 复核覆盖、记录的进程数和延迟样本数。它针对固定的发布数据。对自备材料，下面的脚本直接输出相同字段的 JSON，请另选未使用的文件名。

## 2. 准备隔离副本

以下各段使用同一个 Windows PowerShell 会话。需要 Git、uv、联网安装依赖与静态资源。`combined` 是可选第三组，取互补版本和 #135 的干净合并树。下面只在全新的测试副本中合并到暂存区，不提交或推送。

```powershell
$bench = "benchmarks/arkharness"
$lab = "local/hybrid-test"
$refs = (Get-Content "$bench/hybrid/measurements.json" -Raw | ConvertFrom-Json).revisions
$base = "$lab/base"
$mix = "$lab/mix"
$both = "$lab/both"
uv venv --python 3.12 "$lab/env"
$py = (Resolve-Path "$lab/env/Scripts/python.exe").Path
uv pip install --python $py -r "$bench/requirements.txt"

git clone --no-recurse-submodules https://github.com/ArkStrongholdRL/ArkHarness.git $base
git -C $base checkout --detach $refs.base
foreach ($r in @($mix, $both)) {
    git clone --no-recurse-submodules https://github.com/PINKCONCRETE/ArkHarness.git $r
    git -C $r checkout --detach $refs.candidate
}
git -C $both fetch origin $refs.reward
git -C $both -c user.name=Local -c user.email=local@example.invalid merge --no-commit --no-ff $refs.reward
if ((git -C $both write-tree) -ne $refs.combined_tree) { throw "Unexpected merge tree" }
foreach ($r in @($base, $mix, $both)) {
    git -C $r submodule update --init --checkout assets/static
    if ((git -C "$r/assets/static" rev-parse HEAD) -ne $refs.static) { throw "Unexpected static assets" }
    & $py "$r/tools/fetch_ocr.py"
}
& $py "$bench/hybrid.py" --base $base --candidate $mix --combined $both --example --out "$lab/smoke.json"
```

公开样例来自上游 `samples/boss-right/shopExpanded.png`，使用移动布局。检查付费整行、装备和没有免费选项。没有评测集时不要把样例成功当作金光识别正确率。只测两组可跳过 `$both` 的准备，并去掉 `--combined $both`。

## 3. 建库

在 `$lab` 下放置本地素材。测试使用的[索引格式和运行门槛](https://github.com/PINKCONCRETE/ArkHarness/blob/45dd60b4c98429c8571eb56949bd8ee5922361cd/docs/local-vision/README.md)随互补代码一并发布。建库命令会更新对应测试副本下的 `.local` 索引。

| 路径 | 用途 |
|---|---|
| `assets` | 本地 Stronghold-Protocol 的 `public/assets`，含 `item/*.png` 和 `char/portrait/*.png`。上游与候选都读取同一套 91 个装备、272 个立绘标签 |
| `ref/bank.json` | `portraits` 是 `{"id":"char_346_aosta","file":"portraits/aosta.png"}` 的数组。相对清单的 180×360 透明 PNG，同一 ID 可有多种皮肤。参考运行有 217 个 ID、698 张图 |
| `ref/canonical` | PC 同款 UI 的 12 张控件图。用 VOD 控件库的 `canonical` 或下方校准脚本。截图版和原尺寸参考模板可能有插值差异 |
| `NotoSansSC-VF.ttf` | 字形匹配用的本地中文字体。互补索引含 288 个竞争名称，包含装备和隐藏干员 |
| `poses.npz`、`boss_poses.npz` | 一份或多份渲染包，合计 1,362 个姿态、217 名干员。也可用 `renders/干员名/*.png`，160×140 透明图，脚点 (80,119) |
| 仅联用组 | 另在 `bank.json` 添加 [#135 所需的 observations](README.md#3-用自己的帧复跑)，参考使用来自评测片源以外的 300 个整卡模板。没有此库可以省略整个联用组 |

```powershell
Push-Location $base
& $py -m tools.build_shop_templates ../assets
Pop-Location
foreach ($r in @($mix, $both)) {
    Push-Location $r
    & $py -m tools.build_shop_templates ../assets --library ../ref/bank.json --controls ../ref/canonical --font ../NotoSansSC-VF.ttf
    & $py -m tools.build_pose_templates ../poses.npz ../boss_poses.npz
    Pop-Location
}
Push-Location $both
& $py -m tools.build_reward_templates --library ../ref/bank.json --font ../NotoSansSC-VF.ttf --controls ../ref/canonical
Pop-Location
foreach ($r in @($base, $mix)) { & $py "$r/tools/fetch_field_models.py" }
```

实用时这些增强可单独启用。`hybrid.py` 的有标签商店实验要求基线和互补组均有基础商店素材，互补组另有装备、立绘、PC 控件和字形，且仅联用组启用奖励索引。棋盘测试只在上游和互补组之间做，会核对两个 ONNX 文件和词表的 SHA-256，拒绝混用 v11/v12。无需设备、训练任务或游戏引擎。

### 从自己的截图裁 PC 控件

只在没有 `canonical` 时执行。从未参与测试的对局中选稳定画面，先备份自己的素材。按下面格式保存到 `$lab/controls.jsonl`，每种控件只选一次。`empty` 和 `zero_cost` 从左起按 1 计数，包括装备格和空格。`button` 分别选冻结、解冻按钮，`heading` 取 LEVEL，六级同时取满级提示。

```jsonl
{"image":"cal/one.png","level":1,"tier":true,"heading":true,"button":"freeze"}
{"image":"cal/two.png","level":2,"tier":true,"button":"unfreeze"}
{"image":"cal/three.png","level":3,"tier":true}
{"image":"cal/four.png","level":4,"tier":true,"empty":3,"zero_cost":4}
{"image":"cal/five.png","level":5,"tier":true}
{"image":"cal/six.png","level":6,"tier":true}
```

```powershell
& $py "$bench/calibrate.py" --candidate $mix --manifest "$lab/controls.jsonl" --exclude "$lab/cases.jsonl" --out "$lab/controls"
```

以上命令只产出 `controls/canonical`，用它替换建库参数中的 `ref/canonical`。`--exclude` 排除逐像素相同的帧，相邻画面还需按对局隔离。新增的商店控件与 #135 的 `cards` 校准分开进行。

## 4. 在自己的样本上计分

**商店**。每行一个 JSON 对象，路径相对清单，输入为校准至 1280×720 的截图或连续 BGR 字节。PC 原组的录像转换方法和各 `group` 的约束见[奖励专项](README.md#3-用自己的帧复跑)。新增付费和新增奖励分别保存为 `paid.jsonl`、`rewards.jsonl`，可省略两项。不要在不同清单里重复同一帧。没有标签的可见位置应重新标注或剔除整帧，`null` 仅用于确认没有可买卡的格子。

```jsonl
{"image":"r01.png","device":"pc","level":4,"group":"main","names":["银灰","塞雷娅","能天使"]}
{"image":"r02.png","device":"pc","level":5,"group":"item","names":["装备甲","装备乙","装备丙"]}
{"image":"r03.png","device":"pc","level":4,"group":"paid","names":["蜂鸣器",null,"复奏","忍冬","伺夜","初雪"]}
```

装备示意名需替换成 `items.json` 中实际的非金色名称。用自己集齐的组别运行。`cards` 只额外收到等级、选项个数和阶段。`shop` 没有上述提示。各识别器都看不到答案。脚本用清单和赛季表在父进程评分。`--repeats` 默认 0，指定后只计原组 PC 中按文件顺序选出的 `early/main/late/item/paid`，上限依次为 6/6/4/4/6。建议先跑一次不计时检查输入。

```powershell
& $py "$bench/hybrid.py" --base $base --candidate $mix --combined $both --manifest "$lab/cases.jsonl" --reserve "$lab/paid.jsonl" --holdout "$lab/rewards.jsonl" --repeats 3 --out "$lab/shop.json"
& $py "$bench/recheck.py" --root $mix --manifest "$lab/cases.jsonl" --device pc --taken --out "$lab/check-id.json"
```

`recoveries` 只统计原先读错或没读到、现在读对的格子。外层键是最后一次命中的识别方式。内层区分上游没有给出布局（`layout`）、给出的格数不同（`width`）、有位置但没名字（`blank`）和给错名字（`wrong`）。这些值相加对应同一入口各卡种 `gained` 的总和。

`recheck.py` 只看奖励，重建新帧分别调用 `target` 和 `taken`。替换 `--root`、`--manifest`、`--device` 即可复测联用组、新增奖励或移动布局。`--limit-per-group 3` 取每组最先出现的三帧。原图不变时，`false_accept` 和 `false_taken` 应为零。预期 ID 来自同次识别，因此这一步只能检查前后读数是否自洽。

**奖励跨帧对照**。可选用相同的非空字符串 `window` 标记同一次三选一。每个窗口各取一行 `early`、`main`、`late`，三个时点对应原组第 2、7、15 帧。目标名称、顺序和商店等级要一致。输出 `windows` 里的 `first` 取第一个完整可选的读数，`agree` 要求至少两帧的三个槽位和名字完全相同。没给窗口的行仍正常参与逐帧计分。

**带编队对照**。主表不填编队。在另一个独立对照里，加 `--alpha-squad` 让每个识别器都读取自己版本的 `AlphaBackend.capabilities.squad_picks`，调用 ArkHarness 的 `squad` 和 `Reader.bind_squad`。这会使用上游固定的赤刃明霄陈和莫菲丝，不会从截图答案反推自选池。仅构建静态记录，不建立对局，不加载策略权重。此对照需要对应的官方运行依赖，Windows x64 可在上面的实验虚拟环境按上游锁文件安装。

```powershell
$wheel = & $py -c "import sys,tomllib; d=tomllib.load(open(sys.argv[1],'rb')); w=next(w for p in d['package'] if p['name']=='arkguardrl-core' for w in p['wheels'] if w['url'].endswith('win_amd64.whl')); print(w['url']+'#'+w['hash'].replace(':','='))" "$base/uv.lock"
uv pip install --python $py --no-deps $wheel
& $py "$bench/hybrid.py" --base $base --candidate $mix --combined $both --manifest "$lab/cases.jsonl" --reserve "$lab/paid.jsonl" --holdout "$lab/rewards.jsonl" --alpha-squad --out "$lab/squad.json"
& $py "$bench/recheck.py" --root $mix --manifest "$lab/cases.jsonl" --manifest "$lab/rewards.jsonl" --device pc --alpha-squad --squad-changes-only --taken --out "$lab/check-squad.json"
```

最后一条命令复现报告中“编队绑定后变化的奖励”。它先各读一遍未绑定和已绑定的商店，逐格比较返回的名字序列，再用已绑定的版本复查发生变化的整排选项。没有变化时会提示没有可复查的行。去掉 `--squad-changes-only` 即可检查所有奖励。

**小人**。每行一个已知脚点，`x/y` 属于原始 1280×720 录播平面，`scale` 是模型裁剪比例。`frame` 相对标记的奖励窗口起点，负数为合成前。`region` 取 `bench` 或 `board`。只有路径、区域、坐标和比例传给模型。推荐分开保存约 1 秒的补充样本。

```jsonl
{"image":"bench.png","region":"bench","x":218,"y":483,"scale":1.0,"name":"银灰","tier":5,"gold":true,"frame":21}
```

```powershell
& $py "$bench/hybrid.py" --base $base --candidate $mix --field "$lab/points.jsonl" --repeats 4 --out "$lab/field.json"
```

`counts` 是逐项计分。按 `ok + wrong + blank` 计算分母，`gained/lost` 为相对基线新增与丢失的正确输出。`gold_*` 与名字单独计分。`trials` 按进程保存已排序的延迟。测量时各进程串行，预热四次，计时结果须与计分逐项一致。整盘兼容性检查、旧适配器记录及扫描器上的连续帧复核属于补充诊断，重做这些检查另需场景坐标、动作时间和本地适配器。

### 对照单帧和多帧的精锐标志

用相同的小人清单格式增加字符串 `track`，每个稳定时间窗分配唯一编号。把每窗的 `frame` 重新定义为相对中心帧的偏移。本轮取 −3、0、3、6，中心为合成后第 21 帧或合成前已确认的普通干员帧。提前关闭或脚点变化的相邻帧不取，缺少邻帧时保留中心帧。每个窗口必须有一个 0，位移不超过 6 像素，实际干员和精锐状态不变。避开交换、装备移交、买卖和合成瞬间。

```powershell
& $py "$bench/burst.py" --root $mix --field "$lab/bursts.jsonl" --out "$lab/burst.json"
```

模型只收到和单帧相同的像素及脚点。脚本按窗口聚合，比较中心读数、至少一帧和至少两帧邻帧支持。不会覆盖已有判断，身份冲突时不填。精锐和普通分开统计，避免只看合成后的正样本。

## 5. 单跑 VOD 纯模板

用有 OpenCV、NumPy、Pillow 的 stronghold-vod 环境。无需 ArkHarness、OCR 或外部 Studio 进程。`--catalog` 是含 `items.json`、`chess.json` 的赛季目录。`--controls` 指带 `manifest.json` 的完整 VOD 控件库，不能用上文只有 12 个裁图的目录代替。清单只放 PC 画面。`--layout vod` 用于原始 1280×720 录播，`--layout pc` 用于已按 ArkHarness 布局校准的商店，它会将截图缩至 1152×648 放回录播底部，再转成 VOD 标准画布。

```powershell
$catalog = "$base/assets/static/data/act3autochess-v3_1_2"
$common = @("--catalog", $catalog, "--assets", "$lab/assets", "--library", "$lab/ref/bank.json", "--shop-font", "$lab/NotoSansSC-VF.ttf", "--controls", "$lab/ui")
python "$bench/artwork.py" @common --layout pc --manifest "$lab/pc-only.jsonl" --out "$lab/default.json"
python -c "import json,sys; from vodpipe.templates import Library, SCHEMA; d=Library(sys.argv[1]); print(json.dumps(dict(schema=SCHEMA,bank=d.digest,cues=dict(zero_cost=dict(threshold=.85)))))" "$lab/ui" | Set-Content -Encoding ascii "$lab/pc-settings.json"
python "$bench/artwork.py" @common --layout pc --settings "$lab/pc-settings.json" --manifest "$lab/pc-only.jsonl" --out "$lab/rescaled.json"
```

0.85 只针对这次二次缩放实验。原始录播保持默认 0.88。没有控件时可省略 `--controls` 和 `--settings` 做固定位置测试，此时没有徽标对齐和确认框保护。`artwork.py` 按显示名称给分，不能据此推断 ArkHarness 一定能选到同一张卡。
