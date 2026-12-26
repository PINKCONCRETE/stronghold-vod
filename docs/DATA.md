# 数据分层

| 位置 | 用途 |
| --- | --- |
| local/reprise.jsonl | 录播原始路径与整备时间范围，本机使用 |
| local/批次/cache/*.jsonl | 每个回合的采样帧。包含时间、金币、等级、免费刷新次数、卡名来源、冻结与遮挡状态 |
| local/批次/windows.jsonl | 批次使用的回合和缓存键 |
| local/批次/candidates.jsonl | 规则推断的候选。保存动作前后时间、状态、证据帧数和疑点 |
| local/批次/audit.json | 与工作台活动分支的对照结果。读取 SQLite 只读事务，遵循撤回分支和全量替换 |
| local/批次/review.html | 带有本地截图的离线校对页。不要发布 |
| review-*.local.json | 人工确认、修改和排除动作的记录，绑定候选摘要 |

## 动作标签 v1

每个 JSONL 行只保留明确确认的动作。示例为合成数据。

```json
{"schema":"vodpipe.action.1","source_group":"synthetic","game":1,"round":1,"action":"buy","slot":2,"name":"示例干员","payment":null,"reviewed":true}
```

- source_group 是从来源标识计算的稳定分组码，用于防止同一条原片进入不同数据集划分。它不保证来源匿名。
- game、round 从 1 开始。slot 在文件里从 0 开始，校对页按 1 开始显示。
- action 取 buy、refresh、upgrade、freeze 或 unfreeze。卡名和槽位只用于购买，payment 仅用于刷新，取 free 或 paid。无关字段为空。
- 行按录播观察顺序输出。遮挡、同帧多次操作或人工调整可能使顺序与真实操作不同。只导出标签，不承诺状态转移完整，也不包含队友不可见信息。

## 以后发布数据集

先核对素材许可、来源及发布范围。为拆分前的所有视频建立统一的 source_group，按原片分组并留出未用于构造模板的验证视频。数据卡应说明识别器版本、抽帧率、可观测字段、人工确认规则、漏检与误检。逐字段检查最终导出，另建发布目录。当前实现没有上传功能。
