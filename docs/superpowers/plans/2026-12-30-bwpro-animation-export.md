# BWPro Animation Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将所有 saved+exact 数字动画导出为可直接播放的 WebM 目录和浏览器索引。

**Architecture:** 新模块负责来源收集、track 选择、SpineViewerCLI 导出和清单/HTML；ReviewSession 负责规范化组包。独立脚本提供 --atlas/--limit/--force/--no-unpremultiply。

### Task 1: 来源、导出与播放器文件

**Files:**
- Create: `src/bwp_extractor/bwpro_export.py`
- Create: `scripts/export_bwpro_animations.py`
- Create: `tests/test_bwpro_export.py`

- [ ] **Step 1: 写失败测试**

构造 saved、exact、非数字与重复来源，断言收集顺序和 duplicates；track 按 born_break/born/battlestand/idle1 选择；fake CLI 验证 fixed-view、文件与索引生成、id-map 不覆盖。

- [ ] **Step 2: 实现**

使用 ReviewSession._candidate_bundle 组包；query/export WebM；生成 animation.json、animations.js、index.html、id-map.json 和 reports/export.json。

- [ ] **Step 3: 真实样本与全量**

先导出 28105/25805 并实际读取 WebM，之后后台导出全部。全量 pytest、diff check 和代码审查。

### Task 2: BWPro 侧计划文档

**Files:**
- Create: `D:/Programming/BWPro/docs/animation-integration-plan.md`

- [ ] **Step 1: 编写计划**

记录 ID 规则、映射确认、WebM 播放索引、sprite/帧播放层、art_window cover、cutin/field 生命周期、缓存、性能、测试和分阶段验收。只写文档，不改 BWPro 代码。
