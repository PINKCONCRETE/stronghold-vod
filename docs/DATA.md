# 数据分层

| 位置 | 用途 |
| --- | --- |
| local/reprise.jsonl | 录播原始路径与整备时间范围，本机使用 |
| local/批次/cache/*.jsonl | 每个回合的采样帧。包含时间、金币、等级、免费刷新次数、卡名来源、冻结与遮挡状态 |
| local/批次/cache/*.states.json | 每种界面状态的帧数。未能定位到商店的画面也计入 |
| local/批次/cache/*.faces.json | 仅在使用控件库时生成。保存本回合重复出现的未知卡面缩略图和首次出现位置 |
| local/templates/index.html | 可选的本地模板与外观核对页。可能内嵌原始控件、卡面和素材预览 |
| local/templates/registry.json | 本地库的条目清单、启用状态、图像种类及数量 |
| local/批次/windows.jsonl | 批次使用的回合和缓存键 |
| local/批次/candidates.jsonl | 规则推断的候选。保存动作前后时间、状态、证据帧数和疑点 |
| local/批次/audit.json | 与工作台活动分支的对照结果。读取 SQLite 只读事务，遵循撤回分支和全量替换 |
| local/批次/review.html | 带有本地截图的离线校对页。不要发布 |
| local/批次/board/摘要/ | 单回合注册帧、整备帧、蓝条、姿态与视角证据。仅本机留存 |
| local/批次/board-poses/ | 复核时实际匹配的本机透明姿态小图，身份不明确的重复模板不展示 |
| local/批次/boards.jsonl | 当前选择的每回合一张[开场棋盘](BOARD.md)，含找不到本人开场的记录 |
| local/批次/board_snapshots.jsonl | 供下游初筛的开场快照。未判格和风险格留空，不计入较晚切回时的存活单位 |
| local/批次/boards.html | 离线棋盘复核页，依赖相邻的 board、board-poses 目录。校对单独保存 |
| local/批次/board_flags.jsonl | 已给名但位置偏移明显或整备有异名证据的优先核对项，按 key 与 cell 对齐 |
| local/批次/board_neighbors.jsonl | 仅在启用跨录播参照时重建，不参与自动给名 |
| local/批次/board_audit.json、board_pairs.jsonl | 对照摘要和逐格明细，人工、目视与弱标签分组统计 |
| local/批次/snapshot_audit.json、snapshot_pairs.jsonl | 启用 `board-audit --screened` 时另行计算的快照对照摘要和逐格明细 |
| review-*.local.json | 人工确认、修改和排除动作的记录，绑定候选摘要 |

另见[整备动作与干员队列](PREP.md)。`prep-trace` 独立生成 `prep_trace.jsonl`、`prep_intents.jsonl`、`board_context.jsonl` 和摘要。启用装备和移动复查时还会生成 `prep_items.jsonl` 和 `prep_moves.jsonl`。后者可能使用开战后的画面，不可作为先前决策的输入。`prep-choices` 的开局和回合选择单独保存在 `prep_choices.jsonl`，整批模式按局号分文件。将单局输出与整批输出分开保存。用 `prep-review` 查看时间证据和待补的 Gym 字段。所有复核页、标注和中间材料都留在本机。

## 复核证据

商店扫描帧的 `viewport` 区分画面布局，`segment` 标识可以连续比较的片段。`view` 为商店、确认或容量上限画面。`capacity` 保留容量提示类型。无法看清的字段用 null，零表示读到明确的零值或普通刷新费用标记。没有本人视角标注时，商店输入窗口按本人处理，调用方需要预先剔除旁观片段。棋盘使用独立的视角检查，战斗帧的 `view` 表示是否可用于本回合取证。

刷新候选的 `proof.trigger` 含变化槽号、金币差、免费次数差、支付信号和是否相符。冻结和解冻记录是否看到了按钮切换。购买记录前后帧和中间确认帧数。模板配置与人工动作确认分别保存，模板核对不等于确认某次动作。

## 商店动作标签 v1

每个 JSONL 行只保留明确确认的动作。示例为合成数据。

```json
{"schema":"vodpipe.action.1","source_group":"synthetic","game":1,"round":1,"action":"buy","slot":2,"name":"示例干员","payment":null,"reviewed":true}
```

- source_group 是从来源标识计算的稳定分组码，用于防止同一条原片进入不同数据集划分。它不保证来源匿名。
- game、round 从 1 开始。slot 在文件里从 0 开始，校对页按 1 开始显示。
- action 取 buy、refresh、upgrade、freeze 或 unfreeze。卡名和槽位只用于购买，payment 仅用于刷新，取 free 或 paid。无关字段为空。
- 行按录播观察顺序输出。遮挡、同帧多次操作或人工调整可能使顺序与真实操作不同。只导出标签，不承诺状态转移完整，也不包含队友不可见信息。

## 整备动作标签 v1

[本机工作台](WORKBENCH.md)的整备批次按局、回合和检测时间排序，只导出「已确认」。下面是合成示例。

```json
{"schema":"vodpipe.reviewed-prep.1","reviewed":true,"source_group":"synthetic","game":1,"round":1,"event_index":4,"detected_kind":"player_candidate","action":"swap","name":"A","origin":"h3","dest":"h5","peer":"A","facing":""}
```

- `event_index` 是当前批次中从 0 开始的排序位置，筛选和确认不会重新编号。漏掉的编号可能是待复核、排除或留待稍后的事件。
- `detected_kind` 保留扫描器的分类，区分玩家候选、自动结果和画面观察。`action` 是人工选择的动作。人工确认某个观察不意味着它是可执行的玩家指令。
- 标签按动作包含名称、起终点、交换对象、使用目标、画面朝向、购买槽位、刷新费用、升本后等级或选项。槽位 `slot`、选项 `option` 从 0 开始。画面位置和朝向保留复核值，不自动换算成模拟器实例或指令。
- 空文本和空值代表未补全的可选信息。复核标签不含原始备注、录播时间、原片路径、截图和规则置信度。自填名称和位置会原样保留，请勿填入个人信息。
- 本地复核存档 `vodpipe.desk.1` 含批次摘要、决定、修改和备注。其用途是在同一批次恢复核对进度，不能当作标签发布。

## 以后发布数据集

先核对素材许可、来源及发布范围。为拆分前的所有视频建立统一的 source_group，按原片分组并留出未用于构造模板的验证视频。数据卡应说明识别器版本、抽帧率、可观测字段、人工确认规则、漏检与误检。逐字段检查最终导出，另建发布目录。当前实现没有上传功能。
