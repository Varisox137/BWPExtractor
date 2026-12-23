# Output Dedup And Review GUI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用硬链接消除重复素材，并提供可按 atlas 快速选择、保存和预览候选的 Tkinter GUI。

**Architecture:** `dedup.py` 只负责内容哈希和原子硬链接；`review.py` 负责候选模型、进度和预览；`review_spine.py` 负责 Tkinter 展示和键鼠事件。三者不共享可变文件操作，均复用现有 batch 报告和 SpineViewerCLI。

**Tech Stack:** Python >=3.12、标准库 Tkinter、Pillow/ImageTk、pytest、现有 OutputStore/recovered_label/build_spine_bundle。

## Global Constraints

- 仅处理 `animation-*`、`spine-batch-*`、`spine-verify-*` 普通文件，跳过符号链接，不改目录结构或原始 NPK。
- 只有 SHA-256 相同的文件才合并为同一 inode；替换后逐项验证内容，第二次运行无新增节省。
- GUI 不自动判定内容正确，只有用户保存才记为 selected；算法 exact 不被人工选择覆盖。
- 共享签名和同页名继续使用 recovered_label，不通过合并 names.json 强配。
- 所有子进程使用参数数组，真实素材和 review-progress 不提交。

---

### Task 1: 内容去重与验证

**Files:**
- Create: `src/bwp_extractor/dedup.py`
- Create: `scripts/dedup_output.py`
- Create: `tests/test_dedup.py`

**Interfaces:**
- Produces: `sha256_file(path: Path) -> str`。
- Produces: `dedup_outputs(root: Path) -> dict`，包含 files、unique_hashes、relinked_files、reclaimable_bytes、errors。
- Produces: `reports/dedup.json`。

- [ ] **Step 1: 写硬链接与幂等失败测试**

```python
def test_dedup_links_identical_content_and_preserves_paths(tmp_path: Path):
    a = write(tmp_path, "animation-spine/raw/a.png", b"same")
    b = write(tmp_path, "spine-verify-hero1/raw/b.png", b"same")
    c = write(tmp_path, "spine-batch-hero1/reports/c.json", b"different")

    first = dedup_outputs(tmp_path)
    second = dedup_outputs(tmp_path)

    assert a.read_bytes() == b.read_bytes() == b"same"
    assert a.stat().st_ino == b.stat().st_ino
    assert c.read_bytes() == b"different"
    assert first["relinked_files"] == 1
    assert first["reclaimable_bytes"] == 4
    assert second["relinked_files"] == second["reclaimable_bytes"] == 0
    assert (tmp_path / "reports/dedup.json").is_file()
```

另测符号链接目录不跟随、不同内容不合并、替换后 SHA-256 不变，以及第二次运行报告仍准确。

- [ ] **Step 2: 运行测试确认先失败**

Run: `uv run pytest -q tests/test_dedup.py`
Expected: FAIL，提示 `bwp_extractor.dedup` 不存在。

- [ ] **Step 3: 实现哈希分组和原子硬链接**

按路径排序计算 SHA-256，选择每组第一项为 canonical。其余文件在同目录创建临时路径，先 `os.link(canonical, temporary)`，再 `os.replace(temporary, target)`。任何目标在替换前后都计算哈希；canonical 异常时记为 error，不继续替换该组。

`reclaimable_bytes` 是被 relink 文件大小合计，文件总数不减少，因此第二次运行应为 0。`reports/dedup.json` 每次覆盖写最新统计。

- [ ] **Step 4: 实现薄脚本并提交**

`dedup_output.py [ROOT]` 默认 root=output，调用 dedup_outputs 并打印 JSON。运行 `uv run pytest -q tests/test_dedup.py`，然后：

```bash
git add src/bwp_extractor/dedup.py scripts/dedup_output.py tests/test_dedup.py
git commit -m "feat: 按内容硬链接去重输出素材"
git push
```

---

### Task 2: 候选复核模型与 Tkinter GUI

**Files:**
- Create: `src/bwp_extractor/review.py`
- Create: `scripts/review_spine.py`
- Create: `tests/test_review.py`

**Interfaces:**
- Produces: `ReviewSession(batch: Path, resources: Path | None = None)`，属性 `archive/items/index/candidate_index/filter/query`。
- Produces: `save_selection()` 写 `manifest/names.json` 和 `reports/review-progress.json`。
- Produces: `preview()` 返回当前组导出帧路径；`next_unreviewed()` 跳转下一个未复核 atlas。`resources` 指向含 raw/converted 的 extract 输出，缺省时预览明确报错但保存和浏览仍可用。

- [ ] **Step 1: 写过滤、导航、进度与预览失败测试**

```python
def test_review_session_save_and_resume(tmp_path: Path):
    batch = make_review_batch(tmp_path)
    session = ReviewSession(batch)
    session.filter = "needs_review"
    session.save_selection()

    assert (batch / "manifest/names.json").is_file()
    resumed = ReviewSession(batch)
    assert resumed.filter == "needs_review"
    assert resumed.selected_atlas == "aaaaaaaa"
    assert resumed.selected_candidate == "cccccccc"
```

`make_review_batch()` 构造两个 atlas、top 候选、source/archive 和独立 resources/raw、converted 图片。保存默认当前 top1，人工将 candidate_index 改为 1 后应选择 cccccccc；实例化 `ReviewSession(batch, tmp_path / "resources")` 验证预览。验证筛选顺序、←/→ atlas、↑/↓ candidate、越界 clamp、shared_exact 和 frequent_top_candidates。

- [ ] **Step 2: 写预览与消歧失败测试**

用假 SpineViewerCLI 返回 born 并写 PNG，验证 preview 参数包含正确 skel/atlas/animation，且所选图片进入组包。两个 atlas 使用同一页名时必须通过 recovered_label 生成不同目录。query/export 错误只显示在状态字段，不阻止 next_unreviewed。

- [ ] **Step 3: 运行测试确认先失败**

Run: `uv run pytest -q tests/test_review.py`
Expected: FAIL，提示 `bwp_extractor.review` 不存在。

- [ ] **Step 4: 实现 ReviewSession 数据模型**

从 summary/pairs 和每个 atlas 报告读取 archive、page、skeleton、status、candidates 和 geometry。支持 `needs_review/exact/unsupported/error/all` 过滤及 atlas/page 搜索，保持原顺序和当前 atlas/candidate 索引。

`save_selection()` 写入当前候选签名到 `manifest/names.json`，progress 包含 archive、atlas、page、selected、selected_index、status、updated_at；恢复时不改变算法 exact。`next_unreviewed()` 选择下一个没有 selected 记录的 atlas。

- [ ] **Step 5: 实现预览组包与状态保存**

用 resources 中的当前 atlas raw skeleton 和所选 converted PNG 按 recovered_label 组包，调用 `viewer query --animation` 并选择 born（没有 born 时取第一项），再 `export -f Png -a ANIMATION --time 0 --no-progress`。返回 frame 相对路径。未提供 resources 时明确报错；其他异常写入当前项 error，不中断其他 atlas。共享签名使用 recovered_label，不能因同页名覆盖。

- [ ] **Step 6: 实现 Tkinter 界面**

`ReviewApp` 使用 ReviewSession：

- 左侧 atlas 列表、状态过滤和搜索；右侧 4 列候选按钮，显示缩略图、签名和 score。
- 顶部显示一次 archive，底部显示进度和错误。
- 绑定 `←/→` atlas、`↑/↓` candidate、Enter 选择、Ctrl+S 保存并下一组、Space 预览、F 切换过滤。
- 默认 needs_review 第一项和 top1 高亮，保存后自动跳到下一个未复核项。
- 用 ImageTk 缓存 top12 图片引用，关闭时释放 session 和窗口，不创建后台线程。

- [ ] **Step 7: 运行模型测试并提交**

Run: `uv run pytest -q tests/test_review.py`，另执行 `uv run python -c "import tkinter; import PIL.ImageTk; print('GUI dependencies ok')"`，然后：

```bash
git add src/bwp_extractor/review.py scripts/review_spine.py tests/test_review.py
git commit -m "feat: 增加 Spine 候选复核 GUI"
git push
```

---

### Task 3: 真实去重、GUI 验证与文档

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-12-22-output-dedup-and-review-gui.md`

- [x] **Step 1: 执行真实去重**

```bash
uv run python scripts/dedup_output.py output
```

记录文件数、unique_hashes、relinked_files、reclaimable_bytes 和 errors。逐项抽查所有被 relink 路径存在、inode 与 canonical 一致且 SHA-256 不变。再次运行，第二次 relink/reclaim 必须为 0。

验收记录：首轮 31461 files、11301 unique_hashes、15710 relinked_files、9635022230 reclaimable_bytes、errors=[]；第二轮 relinked_files=0、reclaimable_bytes=0、errors=[]。

- [x] **Step 2: 启动并验证 GUI**

```bash
uv run python scripts/review_spine.py output/spine-batch-hero1 \
  --resources output/animation-spine-hero1_20261222_041656
```

验证 atlas 切换、候选缩略图、Ctrl+S 保存并下一组、Space 预览、进度恢复和同页名消歧。关闭 GUI 后检查 `reports/review-progress.json` 和 names.json 不含未选择项。

验收记录：真实 GUI 保存、恢复及 `17709` 的 `born` 预览已验证；最终审查修复另以合成数据覆盖 atlas 子目录 names、根 exact 映射不变、exact 禁止保存、top12、稳定标签与预览生命周期。

- [x] **Step 3: 更新 README 并全量验收**

写明去重命令、硬链接语义、GUI 键位和人工 selected 与算法 exact 的区别。运行 `uv run pytest -q`、`git diff --check` 和 `git status --short`，确认 output/.tools/progress 未入库。

验收记录：最终审查聚焦测试 `uv run pytest -q tests/test_dedup.py tests/test_review.py` 为 28 passed、1 skipped（目录符号链接权限）；全量 `uv run pytest -q` 为 251 passed、1 skipped，`git diff --check` 通过。

- [x] **Step 4: 提交文档**

```bash
git add README.md docs/superpowers/plans/2026-12-22-output-dedup-and-review-gui.md
git commit -m "docs: 记录素材去重与复核 GUI 验收"
git push
```
