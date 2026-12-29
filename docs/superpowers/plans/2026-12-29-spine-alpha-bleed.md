# Spine Alpha Bleed Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 向全透明区域扩散 4 像素 RGB，进一步减少 Spine 小部件采样黑边。

**Architecture:** alpha 模块在 unpremultiply 后增加纯 RGB 扩散；ReviewSession 无新接口，缓存升级触发一次重建。

## Global Constraints

- 不改 alpha、不改非零 alpha RGB、不做模糊或轮廓收缩。
- 原始 raw/converted/manifest 和 saved 不变。

### Task 1: 透明 RGB 扩散

**Files:**
- Modify: `src/bwp_extractor/alpha.py`
- Modify: `tests/test_alpha.py`
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-12-29-spine-alpha-bleed.md`

- [ ] **Step 1: 写失败测试**

中心单像素颜色向一圈/两圈扩散，alpha 保持 0，远处不变；非零 alpha 像素不变。缓存路径含 bleed4-v2。

- [ ] **Step 2: 实现**

新增 `bleed_transparent_rgb(image, passes=4)`，使用 bytearray 和 frontier；normalize 在 unpremultiply 后调用，缓存后缀升级。

- [ ] **Step 3: 真实验收**

运行 `uv run pytest -q tests/test_alpha.py tests/test_review.py`，重新导出 28105 并检查局部。全量测试、审查后提交推送。
