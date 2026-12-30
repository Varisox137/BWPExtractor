# Alpha Fast Path Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 用 Pillow C 运算把首次 alpha 规范化提速至少 5 倍。

**Architecture:** alpha.py 内部替换热路径，ReviewSession 不变，新缓存版本隔离输出。

### Task 1: C 图像运算

**Files:**
- Modify: `src/bwp_extractor/alpha.py`
- Modify: `tests/test_alpha.py`
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-12-30-alpha-fast-path.md`

- [x] **Step 1: 运行现有测试建立基线并补快速路径语义**

保持预乘像素、同步多颜色、alpha 和 4 轮截断断言；缓存名称改为 fast-v5。必要时仅为 Pillow 的合法舍入差异调整精确到 1 的断言，不改变算法意图。

- [x] **Step 2: 实现**

用 ImageMath 实现预乘/解除预乘，用 BoxBlur 实现 4 轮扩散，大图检测每 4 像素采样一次。

- [x] **Step 3: 性能与真实验收**

对真实 2048 图片测 normalize 耗时，目标相对 cProfile 的 10.898 秒至少 5 倍；重新导出 28105/25805 并检查黑边。

- [x] **Step 4: 全量审查并提交**

Run: `uv run pytest -q && git diff --check`。代码审查后提交 `perf: 加速 Spine alpha 规范化` 并推送。

验收记录：采用 ImageMath 解除预乘、全精度 8 邻域整数平移求和、RGB 并行计算与 3 轮扩散，缓存为 bleed3-fast-v6。真实 25805 normalize 约 2.10 秒，较 cProfile 基线 10.898 秒提速约 5.20 倍；25805/28105 最终预览画面正常。代码审查发现零 alpha 非零 RGB、透明颜色污染、固定列采样和跨轮旧像素清零/重算问题，均已补测试修复；最终累计 known 并仅覆盖新增前沿，缓存为 bleed3-fast-v6。复用进程内 worker pool，避免每次扩散创建和销毁线程池的固定开销。
