# 接入自己的录播

## 从一段整备时间开始

用 UTF-8 保存 `local/jobs.jsonl`，每行一个 JSON 对象。下例表示从第 12.5 秒开始，取到第 31 秒之前。

```json
{"game":1,"round":1,"source":"clip_a","video":"local/clip_a.mp4","start":12.5,"end":31}
```

- 每个 `game` 和 `round` 组合必须唯一，两项都从 1 开始。建议按实际发生顺序排列。
- 同一条原片沿用同一个 `source`。仅使用字母、数字、下划线和连字符，最长 110 个字符。
- 相对视频路径从命令运行目录解析。使用固定帧率视频，起止时间为原片绝对秒数。默认采样频率为 10 Hz，不能超过原片帧率。
- `original` 用于可选的工作台对照。自备清单只做识别和人工校对时无需此项。
- 可选的[开场棋盘](BOARD.md)使用同一清单。建议填写整备结束 `prep_end`、战斗锚点 `battle` 和本回合的搜索上界 `until`，均为原片绝对秒。若只保留部分回合，请把被略去的下一回合起点保存在 `until`。只做棋盘扫描可使用 `--board-only`，无需导入工作台的商店识别器。

校准无需识别器。在仓库根目录运行下列命令，打开输出的 HTML，确认区域后下载并保存为 `local/layout.local.json`。

```sh
python -m vodpipe calibrate --jobs local/jobs.jsonl --game 1 --round 1 --time 14 --page local/roi.html
```

输入画面支持 16∶10 和 16∶9。16∶9 缩放到 1728 × 972，上下各补 54 像素。16∶10 按四边内容区分两种布局，已有内框的画面缩放到 1728 × 1080，铺满画面缩放到 1556 × 972 后居中补边。暗场、直播边框与贴图可能干扰判断。布局改变会断开操作比较。超宽或带复杂直播外框的画面应先校准有效视口。

区域按左、上、右、下描述，右边界和下边界不含在内。四框布局仅描述基础读数。可选的控件库使用自己的搜索区域，详情见[模板清单与画面分区](TEMPLATES.md)。

## 识别器目录

`--studio` 必须指向自己信任的目录。扫描会导入该目录的 `studio_frame.py` 并在本机执行。仅校准和浏览已有候选不需要执行该文件。

| 文件 | 内容 |
| --- | --- |
| `studio_frame.py` | Python 适配器。最小示例见 [examples/studio_frame.py](../examples/studio_frame.py) |
| `cache/hud/templates.npz` | 两张灰度模板，数组键为 `level` 和 `free`，类型为 uint8。模板必须能放进对应搜索区 |
| 适配器的卡图库 | 由适配器管理。示例使用 `cards.npz`，包含 `names` 和 `cards` 两个数组 |

运行 `python -m examples.demo` 可在 `local/demo/studio/` 看到一份完整的测试目录。在自己的目录中使用有权处理的图像制作模板。等级锚点需保持与卡槽的相对位置，扫描器按锚点中心和最右卡槽推算四至六格布局。

### 可选的商店素材

在可信适配器目录里提供 `visual_assets.py`，扫描时会一并导入。没有这个文件时，已有卡图库和人工标注仍能使用。以下接口只需提供所用部分。

| 接口 | 数据约定 |
| --- | --- |
| `variants()` | 每项为 `(名称, 变体, 类型, 本机图片路径)`。取类型为 `portrait` 或 `portraitE2` 的 180×360 透明立绘。按干员比较分差，同名皮肤不互相竞争 |
| `DATA` | Path 目录，含当季 `items.json`。用 `iconId` 查找唯一的非金色装备名称 |
| `SIM` 和 `resource(url)` | `SIM / "data/assets.json"` 的 `items` 是图标 ID 到本机 PNG 资源标识的映射。函数返回可读取的本机 Path。透明图标按不同底色合成，未绑定图标也参与分差比较 |

`studio_frame.dictionary()` 对干员返回 `False`，对装备返回 `True`。至少准备两个不同候选供对应的匹配器比较。只认识装备图标不能确定谁购买或持有它。

给 `scan`、`prep-trace` 或 `prep-ledger` 加 `--shop-font local/chinese.ttf`，可使用 Pillow 从本机中文字体渲染名条，补充金光下的读数。它与 `--templates-only` 兼容，独立于立绘和装备库。更换皮肤、字体、图标或词表后请重新检查少量清晰和遮挡样本。只测试新读法可用[独立脚本](../benchmarks/arkharness/HYBRID.md#5-单跑-vod-纯模板)。

### 纯模板模式

| 接口 | 输入与输出 |
| --- | --- |
| `DB` | 卡图库或索引文件的路径。更新该文件可使旧缓存失效 |
| `dictionary()` | 返回卡名到类别标志的映射，干员为 `False`，装备为 `True` |
| `match(images)` | 输入形状为 N × 74 × 58 × 3 的 BGR 图像，按原序返回 N 个卡名，无法确认的卡用 `None` |
| `is_confirmation(image)` | 单张卡面是否被购买确认框覆盖 |
| `frozen_card(image)` | 单张卡面是否处于冻结状态 |

示例仅区分合成的字母卡，没有确认框和冻结遮挡。处理实际录播时要补充这两项检测。若识别器还读取其他资源，替换它们时请使用新的批次目录，避免命中旧缓存。

```sh
python -m vodpipe scan --jobs local/jobs.jsonl --studio local/studio --templates-only --game 1 --rounds 1 --roi local/layout.local.json --out local/batch1
python -m vodpipe review --jobs local/jobs.jsonl --out local/batch1
```

打开 `local/batch1/review.html`，逐条核对后下载校对文件。导出示例见[从源码体验离线校对页](../README.md#从源码体验离线校对页)。

### 可选的 OCR 和历史工作台

去掉 `--templates-only` 后，适配器还要实现 `model(kind)`、`read_text(images, kind)` 与 `canonical_name(text)`。两种模型名为 `PaddleOCR` 与 `PaddleCharOCR`。可用模型应返回非空对象，批量读图需按输入顺序返回文本与置信度对。卡名会经过规范化并与词典核对。安装 `.[ocr]` 仅提供运行时，模型和字典由本地适配器提供。

`catalog` 专用于已有的工作台分段索引。`audit` 还依赖工作台的 SQLite 历史库和相邻的 `stronghold-gym` 版本词典，见 [audit.py](../vodpipe/audit.py)。这两项均可跳过。校对文件与候选摘要绑定，换批次或重算候选后请校验再导出。
