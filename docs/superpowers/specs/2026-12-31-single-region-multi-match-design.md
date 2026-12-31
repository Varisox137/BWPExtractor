# 单区域 Atlas 多匹配兼容设计

## 目标

恢复多部件批次中因“至少两个区域”限制而被标记为 `unsupported` 的式神动画候选。范围为 hero1、hero2、hero3 共 201 个单区域 atlas，不改变其他批次的状态。

## 已确认事实

- 单图批次中 hero1/2/3 的 653 个 `unsupported`，在多部件批次中全部已有 `needs_review` 候选，不需要再次修改解析器。
- 多部件批次的 201 个式神 `unsupported` 全部只有一个区域，唯一阻断原因是 `parse_multi_atlas_geometry()` 要求 `len(regions) >= 2`。
- 使用现有多区域评分器进行兼容实验后，`hero1/001bc587` 与 `hero2/022dd78f` 均产生 `needs_review` 候选，`hero3/161ad1eb` 恢复出与单图流程一致的 `exact`。
- scenerio 另有一个 58 区域 atlas 属于其他格式问题，不在本设计中处理。

## 实现

将多区域几何解析的区域数量条件从“至少两个”放宽为“至少一个”。旋转、边界、orig/offset、页面尺寸和现有评分逻辑保持不变。

添加解析与评分回归测试，证明：

- 单区域 atlas 可以解析并复用多区域评分器。
- 多区域 atlas 的既有行为不回归。
- 零区域、区域越界或缺少必要字段仍然按 unsupported 处理。

## 重算与合并

只重算 hero1/2/3 当前 `unsupported` 的 201 个 atlas。输出先写到独立实验目录，验证后再合并回对应多部件批次；不直接整批重跑。

合并仅替换这 201 个 atlas 的 summary 条目和对应报告目录，保留已有 `saved/exact`、其他 atlas 的 summary、人工 `review-progress.json` 及原始资源。合并前备份 summary，合并后重新计算 `counts`、`eligible`、`total_pairs` 和 `exact_rate`。

单图批次已经确认的 29 个纯数字 `exact` 继续保留，不因多部件重算被删除或降级。资源 ID 去重仍由统一导出收集器负责。

## 验证

- 运行全量 pytest。
- 核对 201 个目标 atlas 不再因单区域数量被判为 unsupported。
- 检查新 `exact` 与单图流程已有 `exact` 是否一致，报告任何分歧，不静默覆盖。
- 使用复核界面抽查新候选可显示、滚动和播放。
- 确认非目标的 saved、exact、summary 条目及人工进度未改变。
