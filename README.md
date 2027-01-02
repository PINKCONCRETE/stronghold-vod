# Stronghold VOD

把《卫戍协议》复奏录播整理成可逐条回看的动作时间线。用固定区域、模板和前后帧变化识别商店操作、开场站位与朝向，按干员实例跟踪调位、升本、出售、合成和装备使用。可在离线页面检查每条候选的证据，按局、回合或疑点跳回原片。

**[本机工作台](docs/WORKBENCH.md)** 可以选片段、校准区域、从录播取样、启动扫描、逐帧复核并导出人工确认的标签。扫描结果、复核决定和模板配置分别保存。工作台只监听本机地址，不提供上传功能。

**[ArkHarness 商店、装备和精锐识别对照](benchmarks/arkharness/hybrid/REPORT.md)** 同时报告上游、模型配合本地模板、联用奖励补丁，以及独立的 VOD 纯模板结果。[复现步骤](benchmarks/arkharness/HYBRID.md)包含公开样例、匿名统计、准确率、耗时和峰值内存。另有[免费奖励专项](benchmarks/arkharness/README.md)。

源码版可加载[本地素材](docs/ADAPTER.md#可选的商店素材)或 ArkHarness-static 商店索引，补读拖动标题并用[六帧动效复核精锐落点](docs/ELITE.md)。[模板覆盖和同输入回放](benchmarks/arkharness/ELITE.md)说明了可复现的检查及限制。下方 v0.3.0 发布包尚未包含这些参数。

## 安装并打开工作台

使用 Python 3.11 或更新版本，在可写目录运行。下面安装 [v0.3.0 发布包](https://github.com/PINKCONCRETE/stronghold-vod/releases/tag/v0.3.0) 并用合成录播启动浏览器。

```sh
python -m pip install https://github.com/PINKCONCRETE/stronghold-vod/releases/download/v0.3.0/stronghold_vod_pipeline-0.3.0-py3-none-any.whl
python -m vodpipe workbench --demo --open
```

第一条是第二格的 B 被买走，可以确认。第二条缺少刷新费用证据，留作「稍后再看」。点击「导出」查看一条已确认标签。切换到「识别配置」试着拖动商店框，再到「录播与扫描」选择第一回合重新扫描。按 Ctrl+C 关闭本机服务。

已有录播和整备时间线时，去掉 `--demo`，提供对应清单和候选文件即可开始复核。新扫描还需要[本地识别资源](docs/WORKBENCH.md#接入自己的录播)。

```sh
python -m vodpipe workbench --jobs local/jobs.jsonl --timeline local/prep_timeline.all.jsonl --open
```

## 从源码体验离线校对页

建议先激活虚拟环境。合成示例无需原片、OCR 权重或外部工作台。

```sh
git clone https://github.com/PINKCONCRETE/stronghold-vod.git
cd stronghold-vod
python -m pip install -e .
python -m examples.demo
```

1. 打开 `local/demo/roi.html`，选择商店区域并拖动边框，试试「恢复初始框」。
2. 打开 `local/demo/review.html`，核对第二格的 B 从在售变成已售，点击「确认」。第二条是刷新，示例没有金币证据，请点「排除」。
3. 点击「下载校对文件」，把文件保存为 `local/demo/review.local.json`。运行下面的命令，导出结果只有一条已确认的购买记录。

```sh
python -m vodpipe export --out local/demo --review local/demo/review.local.json --file local/demo/checked.jsonl
```

示例会在本机生成三秒测试视频、简易模板、帧缓存和两个离线页面。再次体验可指定一个新目录，例如 `python -m examples.demo --out local/demo2`。每次导出也请选择一个新文件名。

## 处理自己的录播

| 步骤 | 命令 | 作用 |
| --- | --- | --- |
| 工作台 | `workbench` | 本机交互式扫描、配置、复核及确认标签导出 |
| 选片段 | `catalog` 或自备 `--jobs` | 标出每局每回合的整备时间段 |
| 定位 | `calibrate` | 校准商店、等级、金币和免费刷新区域 |
| 整理模板 | `templates` | 可选。在离线页面核对控件、补样、管理重复出现的未知卡面 |
| 识别 | `scan` | 先匹配模板，卡名无法确认时才调用可选的本地 OCR |
| 棋盘 | `scan --board` | 可选。匹配小人、盾牌和箭头，保留暗化、遮挡和多帧冲突 |
| 首领战整备 | `board-lock` | 以开战提示往前定位锁定段，独立从前排到后排识别整盘 |
| 首领战入场 | `board-panorama` | 整备被遮挡时，用站位核对全景的本人一侧，仅提供复核线索 |
| 战中新增蓝条 | `board-summons` | 仅对整备未辨、开场出现的疑难格匹配小型召唤物，单列证据 |
| 首领战结算 | `board-end` | 检测作战结束和结算卡，按姓名与重复次数核对开场名单 |
| 棋盘对照 | `board-audit` | 可选。分开对照人工标注、目视样本和弱标签 |
| 整备追踪 | `prep-trace`、`prep-choices` | 补查整备操作、开局与回合选择 |
| 干员与物品 | `prep-ledger` | 按实例跟踪入手、移动、合成和装备去向 |
| 时间线 | `prep-review`、`prep-index` | 按局复核动作或跨局筛选疑点 |
| 重算 | `infer` | 从已有帧缓存重算购买、刷新等候选 |
| 对照 | `audit` | 可选。只读比对工作台的已有人工动作 |
| 校对 | `review` | 查看前后帧，修改、确认或排除动作 |
| 商店导出 | `export` | 将离线商店校对页的确认项写为动作标签 |

真实录播需要你自己提供匹配该版本画面的模板和识别适配器。可参考[适配器接口和清单格式](docs/ADAPTER.md)。示例的字母卡仅用于测试流程。仓库不含游戏素材、训练数据或模型文件。

### 已有本地工作台

已有可信的 `ash-vod` 工作台时，可复用它的 Python 环境、识别器、模板库、词典、MAA OCR 权重和分段索引。以下示例假设两个目录相邻，请按自己的清单替换局号和回合。使用自备清单时可以跳过 `catalog` 和 `audit`。

在本仓库目录用 PowerShell 运行以下命令。

```powershell
$py = '..\ash-vod\.venv\Scripts\python.exe'
& $py -X utf8 -m vodpipe catalog
& $py -X utf8 -m vodpipe calibrate --game 4 --round 1
& $py -X utf8 -m vodpipe scan --game 4 --rounds 1-8 --out local/g04
& $py -X utf8 -m vodpipe audit --game 4 --out local/g04
& $py -X utf8 -m vodpipe review --out local/g04
```

打开 `local/roi.html` 可拖动区域。选定商店、金币、免费刷新或等级面板的搜索区，再调整位置。商店框按六格绘制，四格商店向右对齐。下载的布局可用 `scan --roi 布局文件路径` 传入。默认支持 16∶9 与 16∶10，原片存在额外边框或相机移动时需要单独检查。

打开 `local/g04/review.html`。先看「只看疑点」，再切换成「全部候选」。每条显示动作前后图、原片秒数和金币。修改卡名、槽位或动作类别后点「确认」，错误候选点「排除」。页面只在内存中保存选择，离开前请点「下载校对文件」。以后可以在同一页导入继续操作。

```powershell
# 把下载的校对 JSON 保存为 local/review.local.json
& $py -X utf8 -m vodpipe export --out local/g04 --review local/review.local.json --file local/checked-v1.jsonl

# 跨视频检查所有复奏首回合
& $py -X utf8 -m vodpipe scan --all --rounds 1 --out local/openers
& $py -X utf8 -m vodpipe review --out local/openers
```

每批使用单独的输出目录。缓存键包含原片、时间范围、采样率、识别器、布局和启用的模板配置。改动时间规则后可用 `infer --out local/g04` 重新生成候选，随后重做 `audit` 和 `review`。下载过的校对文件带批次摘要，候选改变后会拒绝混用。完整批量扫描需显式指定 `--all --rounds all`。

### 按规则识别与维护模板

`--templates-only` 关闭 OCR，保留卡图库、等级、金币与免费次数字形识别。无法确认的字段留空。可选的 `--controls` 会增加界面状态与遮挡判断、按钮核对和重复未知卡面归组。商店模板和 `--studio` 适配器仍需本地提供。

```sh
python -m vodpipe scan --jobs local/jobs.jsonl --game 1 --rounds 1 --studio local/studio --controls local/controls --templates-only --out local/test-a
python -m vodpipe templates --controls local/controls --batch local/test-a --out local/templates
```

打开 `local/templates/index.html` 可调整阈值、禁用样本或增加同尺寸 PNG。给 `templates` 明确传入兼容的 `--studio` 可以附上本地资产目录与卡名字典。页面导出的配置通过 `scan --controls local/controls --settings local/reviewed.local.json` 用于下一批。详见[模板清单与画面分区](docs/TEMPLATES.md)。

### 提取开场棋盘

准备好[本地棋盘模板与控件](docs/BOARD.md)后运行下面的命令。打开 `local/boards/boards.html` 查看待定格、逐帧证据和朝向。去掉 `--board-only` 可同时扫描商店。

`boards.jsonl` 留存原始候选。后续整理阵容时建议读同批次的 `board_snapshots.jsonl`，它会将有风险的名字及朝向留空，并标记开场缺失或中断。使用 `board-audit --screened` 单独核对筛后快照。

首领战优先在整备锁定后、技能特效出现前找干员。只需要整备阵容时可单用 `board-lock`。另用 `board-end` 对照结算卡，不会据此填入格位或朝向。用法和各类缺帧情况见[首领战的三个时间点](docs/BOARD.md#首领战的三个时间点)。

```sh
python -m vodpipe scan --jobs local/reprise.jsonl --out local/boards --all --rounds all --controls local/controls --board local/poses --board-only
```

### 追踪整备动作

已有同批商店和棋盘扫描时，可运行 `prep-trace` 复读连续升本、出售、调位、装备、准备和三选一，并按同名份数关联精锐结算及复奏奖励。`prep-choices` 补查开局复奏和商店前的回合选择。`prep-review` 把动作、证据和待补的 Gym 字段放在同一个离线页面中。用 `board-context` 可以单独生成遮挡提示。详见[动作接口对照、模板和运行示例](docs/PREP.md)。

使用 `scan --through-openings` 可让商店扫描持续到实测开战前。用 `prep-choices` 配合本地字形模板，逐格核对六选一的选前卡名和选后标记。

要追踪同一张卡从入手到部署、换位、晋升或出售的过程，在初扫之后运行 `prep-ledger`。用 `prep-review --ledger --timeline` 查看操作前后的队列和待核时间线。按 `event_s` 回看动作顺序，`t_s` 保留原始检测时刻。多局用 `prep-index` 汇总，筛选疑点并跳到原片。参见[实例队列与跨局复核](docs/PREP.md#实例队列与跨局复核)。这些本地候选和经人工确认的商店导出相互独立。

对蓝色地形上漏掉的拖动，可给 `prep-trace` 加 `--repair-drags`。用 `prep-ledger --recheck` 补查短暂的准备与取消、商店冰层和物品效果。复核页按证据筛选，并保留无法判断的原因。参见[物品补查](docs/PREP.md#物品补查)。

从手牌队列和自动合成记录出发，可沿触发动作回看奖励及复奏的额外选择。对于没读清名字的物品，`prep-item-icons` 可在本机提取双帧模板，再用 `prep-ledger --item-icons` 补名。`prep-icon-review` 展示原图和其他录播的对照样本，也可以导出排除清单。详见[物品图标库与核对步骤](docs/PREP.md#可选的物品图标库)。

启用 `prep-ledger --recheck --item-sources` 时，工具会核对购买、奖励、干员特质和盟约叠层等来源，并在松手后继续检查物品栏、装备条与金币。来源只能缩小范围，判定使用还需要独立的画面证据。所需本地版本表和可选模板见[装备来源复核](docs/PREP.md#装备来源复核)。

## 边界和验收

- 自动分段依赖已有的录播清单。也可用 `--jobs` 指定本机 JSONL，每行提供唯一的 game 与 round、source、video、start、end。时间为原片绝对秒数。audit 还需要 original 以匹配旧工作台。
- 购买要求稳定卡面变为已售。确认框单独处理，短时三选一覆盖会先检查是否回到原有商店。金币变化只能提供辅助证据。卡位顺序、费用或等级看不清时保留疑点。
- 同一回合的卡名按重复次数比较，另查卡名与卡槽是否一起匹配。工作台可能有重复冻结、人工修正和同一时间戳下的多步操作。对照结果不能直接推算未见录播的识别准确率。
- 工作台导出商店或整备的已确认标签，**还不能直接当作完整 BC 轨迹**。开场棋盘是独立快照，无法说明整备期间每次部署、转向、撤回的顺序。策略选择、视角误判和缺失步骤仍需复核。出怪不在当前采集范围。

更多背景见 [项目说明](docs/PROJECT.md) 和 [数据格式](docs/DATA.md)。

## 检查

```sh
python -m unittest discover -s tests
```

可选的页面交互测试需要 Playwright 和 Microsoft Edge。工作台测试会自己生成临时录播。检查原离线校对页前请先运行一次源码合成示例。

```sh
python -m tests.check_workbench --channel msedge
python tests/check_local_pages.py --demo local/demo
```
