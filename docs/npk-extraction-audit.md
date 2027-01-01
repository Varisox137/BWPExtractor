# 原始 NPK 解包完整性审计

审计日期：2026-12-31

## 结论

当前没有证据表明大量立绘或觉醒动画因解包遗漏而缺失。五个动画 NPK 的原始条目数与 manifest 完全一致，所有 manifest 中登记的 raw/converted 路径均实际存在。主要缺口仍来自 atlas↔skeleton 配对歧义、贴图匹配未确认与人工复核未完成；此前缺少的 20 个基础 `xx00` 立绘 atlas 已全部确认存在于 `spine.npk`。

唯一尚未恢复的 NPK 条目是 `spine_hero3.npk` 的 `a02fb7d2`（entry 576）。它不能解释大量式神缺动画，需要作为独立编码问题继续排查。

## NPK 条目对账

| 原始 NPK | 原始条目数 | manifest 条目数 | 异常 |
| --- | ---: | ---: | --- |
| `spine.npk` | 3812 | 3812 | 无 |
| `spine_hero1.npk` | 760 | 760 | 无 |
| `spine_hero2.npk` | 1107 | 1107 | 无 |
| `spine_hero3.npk` | 922 | 922 | 1 个 corrupt：`a02fb7d2` |
| `scenerio.npk` | 1575 | 1575 | 无 |

`extra/res_full_android/` 下 11 个 NPK 均为 0 条目，没有额外动画被漏掉。所有已登记 raw/converted 文件的完整性检查均未发现缺失路径。

## 唯一 corrupt 条目

`spine_hero3.npk` 的 entry 576：

- signature：`a02fb7d2`
- packed size：1495 字节
- declared raw size：8234 字节
- 当前错误：`Invalid zlib stream`

已验证 zlib、gzip、raw deflate、LZ4、zstd、Brotli 及单字节 XOR 均不能正确解码。压缩标志本身不足以解释该数据，可能是另一种编码或原始条目异常。当前不能把该条目标记为成功恢复，也不能据此推断其他资源未导出。

## `00` 式神立绘检查

对当前缺少 `xx00` 的 20 个式神，已同时检查五个动画 NPK 中的全部 raw atlas 页面，以及 `char/model` 等其他 NPK。复查确认：**20 个基础 `xx00` atlas 全部存在于 `spine.npk`，但恢复配对均为 `ambiguous`**。`char/model` 中没有这些目标页面。

早期检查误将完整页面名直接与 `xx00` 比较，未先取文件 stem，曾误判为“原始资源不存在”。该结论已纠正。当前问题是配对歧义和贴图匹配未确认，不是解包遗漏，也不是原包没有立绘。

已建立 `base00-review` 与 `base00-review-alt` 两个复核批次，使用 atlas region 与 skel slot 的覆盖率筛选主备候选，但仍需人工预览确认，不能直接标记 exact。

扩展检查后，另有 84 个数字命名但尚未进入 saved/exact 的 atlas 组，已按 NPK 建立 `all-numeric-*` 与 `all-numeric-*-alt` 复核批次，统一生成匹配框架与候选。`scenerio` 没有新增遗漏组。最终验证按 atlas 精确定位并实际调用 SpineViewer 导出首帧，84 个主批次与 84 个备用批次均成功；备用批次中 42 项没有另一个可加载的 skel，已回退到主批次使用的已验证 skel。此前仅查询 skel 动画列表或按页面名包含匹配不能证明 atlas 可加载，不能代替该验证。

合并后 `all-numeric-main`、`all-numeric-hero1`、`all-numeric-hero2`、`all-numeric-hero3`、`all-numeric-scenerio` 分别为 315、248、368、295、2 项。统一主批次及对应 `-alt` 批次是正式复核与导出来源；旧 `spine-batch-*`、`spine-multi-match-*`、`cutin-review*`、`base00-review*` 仅作历史备份，目录保留但不参与正式收集。

## 觉醒 cut-in 框架检查

未见单图匹配的式神中，许多仍能找到带 skeleton 的 atlas 或候选 skeleton。当前主要问题是：

- `ambiguous` 配对需要人工或进一步规则消歧；
- 部分候选具有相同 slot、region 或 born 轨道，不能只凭名称自动判定；
- 共享贴图可能让几何匹配得到错误的 exact，需要保留人工复核。

`14609` 的两个 skeleton `718b90d6`、`f55c9915` 都存在并可查询 `born=1.1s`，同尺寸贴图候选有 110 个。这再次说明缺的是确认配对，而不是原始文件。

## 视频目录补充检查

`animation-media_20261222_042634` 的 253 条记录中有 252 条 complete。唯一 unsupported 为 `res/video/battle/open_pack.low.vo9.usm`，错误是 `Unsupported USM codec tag`，与式神立绘和觉醒动画无关。

## 后续建议

1. 不需要重跑全量解包；优先继续处理 needs_review 和 ambiguous 配对。
2. 对 `a02fb7d2` 单独研究编码，不放宽其他条目的完整性校验。
3. `00` 立绘统一使用 `all-numeric-main` 与 `all-numeric-main-alt` 继续人工复核配对和贴图匹配，不再寻找其他资源入口。
4. 共享贴图、共享 slot 和 born 轨道不得作为自动 exact 的充分条件，最终匹配仍以人工预览确认为准。
