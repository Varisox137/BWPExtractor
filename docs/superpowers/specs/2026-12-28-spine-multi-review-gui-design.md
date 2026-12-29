# 多区域 Spine 复核 GUI 集成设计

日期：2026-12-28

## 目标

让现有 `review_spine.py` 直接读取 `spine-multi-match` 实验输出。用户仍从 `needs_review` 第一名开始逐组确认，默认高亮 top1 但不自动保存；通过 `P` 播放整页候选动画，`Space` 查看首帧，`Ctrl+S` 保存并进入下一组。

本批只集成复核，不引入 `probable` 阈值或自动接受。先在真实人工复核中积累结果，再决定是否增加独立置信等级。

## 数据兼容

- `ReviewSession` 优先读取现有 `reports/spine-image-match.json`；不存在时读取 `reports/spine-multi-match.json`。
- 每项增加 `match_type=single|multi`。summary、pairs、archive、atlas、skeleton、page、status、selected、candidates 继续复用。
- 单区域候选仍显示 score、bbox、position_error、size_error；多区域候选显示 missing_regions、matched_regions、region_error、outside_ratio。
- 多区域报告中的 `exact_candidates` 和 `candidate_errors` 不改变人工保存规则；算法 exact 仍禁止人工覆盖，候选错误仍保持 error 状态。

## 保存与预览

- 保存仍只写 `<atlas>/manifest/names.json` 和 `reports/review-progress.json`，不写 batch 根 exact 映射。
- top1 只是界面默认候选，只有 Enter/Ctrl+S 才记为人工 selected。
- 预览与播放继续按 atlas、skeleton、page 和当前 PNG 组包；多区域 atlas 由现有 `build_spine_bundle()` 处理，不逐部件拆分图片。
- 同页名消歧、top12 限制、搜索框快捷键隔离、静态预览生命周期保持不变。

## 验证

- 合成多区域报告验证自动识别、指标展示、top1 默认不保存、保存/恢复和错误状态。
- 回归现有单区域测试，确保候选显示与行为不变。
- 用真实 `003a3afd + a49e939e` 验证多区域组包、SpineViewer 查询和首帧导出；确认页面为 `saishi2.png`，并检查人物/部件渲染。
- 更新 README 的多批次启动命令和指标说明，运行全量 pytest 与代码审查。
