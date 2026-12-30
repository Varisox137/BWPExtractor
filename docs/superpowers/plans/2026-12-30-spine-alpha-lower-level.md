# Spine Lower Level Fringe Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 用 alpha 加权的 1/2 分辨率层修复低 alpha 黑边，保留高 alpha 细节。

**Architecture:** alpha 模块增加 premultiply/低层合成步骤，normalize 在 unpremultiply+bleed 后调用，缓存升级 v4。

### Task 1: 低层边缘取色

**Files:**
- Modify: `src/bwp_extractor/alpha.py`
- Modify: `tests/test_alpha.py`
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-12-30-spine-alpha-lower-level.md`

- [x] **Step 1: 写失败测试**

验证低 alpha 像素采用低层 RGB、原 alpha 不变、高 alpha 不变、低层无 alpha 时保持原色，以及缓存文件名含 mip2-v4。

- [x] **Step 2: 实现**

新增 premultiply 和 fill_low_alpha_from_lower_level；在 unpremultiply+bleed 后应用 factor=2、threshold=128，缓存升级。

- [x] **Step 3: 验证与交付**

运行聚焦/全量测试，复验 28105 局部，代码审查后提交 `feat: 使用低分辨率层修复 Spine 黑边` 并推送。

验收记录：真实 28105 的 mip2-v4 缓存与导出约 20 秒，画面与实验 mip2 一致；相比 v3 更自然但可能轻微柔化。代码审查无 Critical/Important，补充非零 RGB 透明像素、127/128 临界值和 1x1 小图测试，最终全量 291 passed、1 skipped。

撤回记录：用户实测出现白边，确认低分辨率层并非实际下层。该步骤及对应测试已移除，缓存恢复 straight-bleed4-v3，避免继续提亮边缘。
