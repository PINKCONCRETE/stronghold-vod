# Stronghold VOD

把《卫戍协议》复奏录播里的商店操作整理成可逐条核对的动作标签。固定区域识别商店与等级面板，比较连续画面推断动作，再由校对者查看前后帧并决定是否保留。支持购买干员与装备、升本、刷新、冻结和解冻。

## 快速体验

在仓库根目录运行，需要 Python 3.11 或更新版本。建议先激活虚拟环境。合成示例无需原片、OCR 权重或外部工作台。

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
| 选片段 | `catalog` 或自备 `--jobs` | 标出每局每回合的整备时间段 |
| 定位 | `calibrate` | 校准商店、等级、金币和免费刷新区域 |
| 识别 | `scan` | 先匹配模板，卡名无法确认时才调用可选的本地 OCR |
| 重算 | `infer` | 从已有帧缓存重算购买、刷新等候选 |
| 对照 | `audit` | 可选。只读比对工作台的已有人工动作 |
| 校对 | `review` | 查看前后帧，修改、确认或排除动作 |
| 导出 | `export` | 只写出已确认的动作标签 |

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

每批使用单独的输出目录。原片、时间范围、采样率、识别器和布局相同的回合会命中缓存。改动时间规则后可用 `infer --out local/g04` 重新生成候选，随后重做 `audit` 和 `review`。下载过的校对文件带批次摘要，候选改变后会拒绝混用。完整批量扫描需显式指定 `--all --rounds all`。可用 `--templates-only` 关闭 OCR，金币和识别不出的字段留空。

## 边界和验收

- 自动分段依赖已有的录播清单。也可用 `--jobs` 指定本机 JSONL，每行提供唯一的 game 与 round、source、video、start、end。时间为原片绝对秒数。audit 还需要 original 以匹配旧工作台。
- 购买要求稳定卡面变为已售。确认框单独处理，短时三选一覆盖会先检查是否回到原有商店。金币变化只能提供辅助证据。卡位顺序、费用或等级看不清时保留疑点。
- 同一回合的卡名按重复次数比较，另查卡名与卡槽是否一起匹配。工作台可能有重复冻结、人工修正和同一时间戳下的多步操作。对照结果不能直接推算未见录播的识别准确率。
- 导出的是已确认的动作标签，**还不能直接当作完整 BC 轨迹**。没有补齐出怪、策略技能、部署及完整观测。页面不能凭空补造漏掉的动作。缺失步骤要在原工作台或后续复验中解决。

更多背景见 [项目说明](docs/PROJECT.md) 和 [数据格式](docs/DATA.md)。

## 检查

```sh
python -m unittest discover -s tests
```

可选的页面交互测试需要 Playwright 和 Microsoft Edge。请先运行一次合成示例。

```sh
python tests/check_local_pages.py --demo local/demo
```
