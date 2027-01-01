# 统一数字动画复核批次设计

## 目标

将旧单图、多部件、cut-in、`00` 立绘与新增未匹配批次中的数字命名 atlas 合并到现有 `all-numeric-*` 主批次。用户只需在每个 NPK 的一个主窗口中查看全部数字资源，同时保留人工复核结果和现有正式动画导出。

非数字场景、UI 等资源不进入 `all-numeric-*`。旧批次目录不删除，但不再作为正式动画导出的来源。

## 合并范围

合并后来源与数量如下：

| 主批次 | 来源 | 数字 atlas 数 |
| --- | --- | ---: |
| `all-numeric-main` | `spine-batch-main`、`spine-multi-match-spine`、`base00-review`、现有 `all-numeric-main` | 315 |
| `all-numeric-hero1` | 对应单图、多图、`cutin-review`、现有全数字批次 | 248 |
| `all-numeric-hero2` | 对应单图、多图、现有全数字批次 | 368 |
| `all-numeric-hero3` | 对应单图、多图、现有全数字批次 | 295 |
| `all-numeric-scenerio` | 对应单图、多图批次 | 2 |

现有 `-alt` 目录只保留 84 组的备用骨架复核，不复制全部旧条目。所有已有主备来源目录都作为迁移输入，确保只保存在备用批次中的人工结果也不会丢失；合并后的完整列表仍只写入主批次。

## 数据规则

以 `(archive, atlas)` 为合并键，不以页面数字名去重。不同 atlas 即使指向相同页面也分别保留，避免丢失骨架和来源信息；动画导出仍按数字资源 ID 去重。

同一 atlas 出现多份记录时，状态优先级为：

1. `saved`
2. `exact`
3. `misc`
4. `needs_review`
5. `unsupported` / `skipped` / 其他状态

`saved` 以 `review-progress.json` 中存在选择为准。多个保存结果同时存在时采用 `updated_at` 最新的记录；时间相同则按当前全数字批次、cut-in/base00、多图、单图的顺序决胜。非保存记录同优先级时采用相同来源顺序。

获胜来源同时提供 summary pair、匹配 report、atlas manifest 和 skeleton，禁止把某一来源的人工候选与另一来源的骨架拼接。根级 `manifest/names.json` 按相同优先级合并，用于算法 exact 的候选名称解析。

每个 atlas 只复制 `reports/` 与 `manifest/`。原始 atlas、skel、贴图继续从既有 `animation-*` 资源根读取，预览和播放时重新组包，因此不复制旧 `curated/` 或 `normalized/`。

summary 的总数、状态计数和 exact 比例根据合并结果重新计算。迁移命令必须可重复执行，结果保持一致。

## 代码调整

新增一个小型合并模块和命令行入口，负责读取、选择、复制和重算 summary，不在 GUI 中隐式迁移。

`bwpro_export.py` 的正式来源改为五个统一主批次及现有备用批次。旧目录仅从导出注册表移除，不删除文件。`ReviewSession` 继续按 archive 扫描兄弟批次的保存状态。

## 备份与错误处理

写入前将相关 summary、review progress 和 manifest 备份到 `output/review-progress-backups/unified-numeric-<timestamp>/`。任何输入 JSON 缺少必要字段、archive 不一致或保存结果缺少候选时立即报错，不生成部分合并结果。

先在临时目录完成每个主批次，再原子替换目标批次。旧批次保持只读。

## 验证

- 单元测试覆盖状态优先级、最新 saved、同页不同 atlas、manifest/report 同源、非数字排除和重复执行。
- 实际合并数量必须为 315、248、368、295、2。
- 合并前后所有人工 saved 的 `(archive, atlas, candidate)` 均保留，正式导出收集到的数字资源 ID 集合仍为现有 1062 项，不能减少或替换。
- 五个统一主批次均可被 `ReviewSession` 加载，saved、needs_review、exact、misc 筛选正确。
- 增量导出应只跳过现有完整产物，不出现意外重导或失败。
- 全量 `pytest` 与 `git diff --check` 通过。
