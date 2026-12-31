# 原始 NPK 解包完整性审计

审计日期：2026-12-31

## 结论

当前没有证据表明大量立绘或觉醒动画因解包遗漏而缺失。五个动画 NPK 的原始条目数与 manifest 完全一致，所有 manifest 中登记的 raw/converted 路径均实际存在。主要缺口仍来自 atlas↔skeleton 配对歧义、贴图匹配未确认，以及部分资源在原包中本就不存在对应的 `xx00` 立绘动画。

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

对当前缺少 `xx00` 的 20 个式神，已同时检查：

- 五个动画 NPK 中的全部 raw atlas 页面；
- `Documents/res/video/spine_fx/` 中的视频文件。

这些位置均未发现对应的基础 `xx00` 立绘文件。`613` 仅发现 `6130001`、`61300101` 等异画/衍生视频，仍没有基础 `61300`。

因此，这 20 项目前应归类为“原始资源中未找到基础立绘动画”，而不是“解包失败”。不能根据其他卡牌或异画资源强行补出基础立绘。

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
3. `00` 立绘如确属游戏内可见内容，应继续寻找其他资源入口或确认其是否本来就不是独立 Spine 动画，而不是重复搜索同一批 NPK。
4. 共享贴图、共享 slot 和 born 轨道不得作为自动 exact 的充分条件，最终匹配仍以人工预览确认为准。
