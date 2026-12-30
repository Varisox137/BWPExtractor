# Spine Lower Level Fringe Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用 alpha 加权的 1/2 分辨率层修复低 alpha 黑边，保留高 alpha 细节。

**Architecture:** alpha 模块增加 premultiply/低层合成步骤，normalize 在 unpremultiply+bleed 后调用，缓存升级 v4。

### Task 1: 低层边缘取色

**Files:**
- Modify: `src/bwp_extractor/alpha.py`
- Modify: `tests/test_alpha.py`
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-12-30-spine-alpha-lower-level.md`

- [ ] **Step 1: 写失败测试**

验证低 alpha 像素采用低层 RGB、原 alpha 不变、高 alpha 不变、低层无 alpha 时保持原色，以及缓存文件名含 mip2-v4。

- [ ] **Step 2: 实现**

新增 premultiply 和 fill_low_alpha_from_lower_level；在 unpremultiply+bleed 后应用 factor=2、threshold=128，缓存升级。

- [ ] **Step 3: 验证与交付**

运行聚焦/全量测试，复验 28105 局部，代码审查后提交 `feat: 使用低分辨率层修复 Spine 黑边` 并推送。
