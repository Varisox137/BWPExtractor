# 复核 GUI Saved 过滤设计

日期：2026-12-29

## 目标

已人工保存的 `needs_review` 条目不再堆积在默认列表中，而是移动到下拉框新增的 `saved` 分类。算法状态不改写，`reports/review-progress.json` 仍是人工确认的唯一依据。

## 规则

- `needs_review`：算法状态为 needs_review 且 atlas 不在 progress.selections 中。
- `saved`：atlas 位于 progress.selections 中，不限原算法状态。
- `exact/unsupported/error/all` 保持原含义；all 仍显示勾选标记。
- 下拉框和 F 键循环均加入 saved，默认仍为 needs_review。
- 恢复进度时，只有上次 atlas 仍在当前过滤列表中才恢复其 candidate_index；否则从当前列表第一项和 top1 开始，避免把旧候选索引套到新 atlas。
- 保存、next_unreviewed、top12、预览和播放逻辑不变。

## 验证

合成测试覆盖保存后从 needs_review 消失、saved 可见、重启后进入未确认项、全部确认后的空列表、F 循环和现有单/多区域回归。README 说明新分类。
