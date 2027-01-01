# 统一数字动画复核批次 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将所有旧复核批次中的数字 atlas 合并为五个 `all-numeric-*` 主批次，完整保留 saved/exact/misc 状态与 1062 个正式动画资源。

**Architecture:** 新增独立的 `review_merge.py`，先在内存中读取并选择同源记录，再通过临时目录替换主批次。命令行只负责参数与时间戳备份；导出注册表切换到统一批次，旧目录不删除。

**Tech Stack:** Python 3.11+、pathlib、dataclasses、pytest、现有 `OutputStore`、`ReviewSession` 与 `bwpro_export`。

## Global Constraints

- 以 `(archive, atlas)` 合并，不按页面数字名合并 atlas。
- 状态优先级固定为 `saved > exact > misc > needs_review > unsupported/skipped/其他`。
- saved 的 report、manifest、candidate、skeleton 必须来自同一个来源批次。
- 非数字页面不进入统一批次；旧批次不删除。
- 正式数字资源 ID 集合保持现有 1062 项，所有人工 saved 选择均保留。
- Windows Git Bash 中使用 `uv run`；测试命令为 `uv run pytest -q`。
- 设计依据：`docs/superpowers/specs/2027-01-01-unified-numeric-review-design.md`。

---

### Task 1: 同源记录选择与优先级

**Files:**
- Create: `src/bwp_extractor/review_merge.py`
- Test: `tests/test_review_merge.py`

**Interfaces:**
- Produces: `CandidateRecord(batch: Path, pair: dict, report_name: str, report: dict, selection: dict | None, source_rank: int, names: dict)`。
- Produces: `is_numeric_report(report: dict) -> bool`。
- Produces: `select_record(records: list[CandidateRecord]) -> CandidateRecord`，供文件迁移任务选择每个 atlas 的唯一来源。

- [ ] **Step 1: 编写状态、最新 saved 与数字页面测试**

```python
from datetime import datetime, timedelta
from pathlib import Path

from bwp_extractor.review_merge import CandidateRecord, is_numeric_report, select_record


def record(status, source_rank, updated_at=None, candidate="image"):
    selection = None
    if updated_at is not None:
        selection = {"selected": candidate, "selected_index": 0, "updated_at": updated_at}
    return CandidateRecord(
        Path(f"batch-{source_rank}"),
        {"atlas": "aaaaaaaa", "status": status, "skeleton": f"skel-{source_rank}"},
        "spine-multi-match.json",
        {"archive": "sample.npk", "page": "12301.png"},
        selection,
        source_rank,
        {},
    )


def test_select_record_prefers_saved_then_exact_and_keeps_source():
    exact = record("exact", 0)
    saved = record("needs_review", 2, "2027-01-01T01:00:00+08:00", "chosen")
    assert select_record([exact, saved]) is saved


def test_select_record_uses_latest_saved_timestamp():
    older = record("needs_review", 0, "2026-12-30T01:00:00+08:00", "old")
    newer = record("needs_review", 1, "2026-12-31T01:00:00+08:00", "new")
    assert select_record([older, newer]) is newer


def test_numeric_page_requires_a_fully_numeric_stem():
    assert is_numeric_report({"page": "12301.png"})
    assert not is_numeric_report({"page": "12301_effect.png"})
    assert is_numeric_report({"page": "bg/12301.png"})
    assert not is_numeric_report({"page": "effect.png"})
```

- [ ] **Step 2: 运行测试并确认因模块不存在而失败**

Run: `uv run pytest -q tests/test_review_merge.py`
Expected: FAIL，提示无法导入 `bwp_extractor.review_merge`。

- [ ] **Step 3: 实现最小记录类型和确定性选择**

```python
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class CandidateRecord:
    batch: Path
    pair: dict
    report_name: str
    report: dict
    selection: dict | None
    source_rank: int
    names: dict


def is_numeric_report(report: dict) -> bool:
    page = report.get("page", "")
    return bool(page) and Path(page).stem.isdigit()


def select_record(records: list[CandidateRecord]) -> CandidateRecord:
    if not records:
        raise ValueError("No records to merge")
    state_rank = {"needs_review": 4, "misc": 3, "exact": 2}
    def key(record: CandidateRecord):
        state = 0 if record.selection is not None else state_rank.get(record.pair["status"], 5)
        timestamp = datetime.min
        if record.selection is not None:
            value = record.selection.get("updated_at")
            timestamp = datetime.fromisoformat(value) if value else datetime.min
        return (state, timestamp, -record.source_rank)
    return min(records, key=key)
```

实际实现时用 UTC timezone 与 `datetime.min.replace(tzinfo=timezone.utc)` 统一 naive/aware 时间，避免旧记录缺少 `updated_at` 时比较异常。aware 时间先调用 `astimezone(timezone.utc)`，naive 时间直接附加 UTC；`saved` 的 state 为 0，高于 exact 的 2。

- [ ] **Step 4: 运行选择器测试**

Run: `uv run pytest -q tests/test_review_merge.py`
Expected: 所有选择器测试 PASS。

- [ ] **Step 5: 提交独立选择器**

```bash
git add src/bwp_extractor/review_merge.py tests/test_review_merge.py
git commit -m "feat: 添加复核批次同源选择器"
git push
```

---

### Task 2: 可重复执行的文件迁移命令

**Files:**
- Modify: `src/bwp_extractor/review_merge.py`
- Create: `scripts/merge_review_batches.py`
- Test: `tests/test_review_merge.py`

**Interfaces:**
- Consumes: Task 1 的 `CandidateRecord`、`is_numeric_report`、`select_record`。
- Produces: `load_records(output_root: Path) -> list[CandidateRecord]`，读取根 names、pair、report 与 saved selection。
- Produces: `group_and_select(records: list[CandidateRecord]) -> dict[str, tuple[str, dict[str, CandidateRecord]]]`，返回目标名到 `(archive, atlas记录)`。
- Produces: `write_staging_batches(staging_root: Path, winners: dict) -> dict[str, int]`，复制同源文件并写 summary/progress。
- Produces: `replace_batches(output_root: Path, backup_root: Path, staging_root: Path, counts: dict[str, int]) -> None`。
- Produces: `merge_numeric_batches(output_root: Path, backup_root: Path) -> dict[str, int]`。
- Produces: CLI `uv run python scripts/merge_review_batches.py --output-root output --backup-root output/review-progress-backups/unified-numeric-<timestamp>`。

- [ ] **Step 1: 编写真实文件系统迁移测试**

建立 `single`、`multi`、`all-numeric-main` 三个输入批次，映射到同一个 `spine.npk`。每个批次写入 `reports/summary.json`、atlas report 和 manifest；multi 对同一 atlas 写入较新的 saved。加入一个 `effect.png` 非数字条目。执行：

```python
result = merge_numeric_batches(tmp_path / "output", tmp_path / "backup")
merged = tmp_path / "output/all-numeric-main"
summary = json.loads((merged / "reports/summary.json").read_text(encoding="utf-8"))
progress = json.loads((merged / "reports/review-progress.json").read_text(encoding="utf-8"))
assert result == {"all-numeric-main": 2}
assert len(summary["pairs"]) == 2
assert progress["selections"]["aaaaaaaa"]["selected"] == "new-image"
assert (merged / "aaaaaaaa/reports/spine-multi-match.json").is_file()
assert not (merged / "aaaaaaaa/reports/spine-image-match.json").exists()
assert not (merged / "bbbbbbbb").exists()  # 非数字条目
assert (tmp_path / "backup/all-numeric-main/reports/summary.json").is_file()
```

另写 `test_merge_numeric_batches_is_idempotent`：记录第一次合并后所有 JSON 的字节，使用新备份目录再次执行，断言 JSON 字节与数量完全不变。

- [ ] **Step 2: 运行迁移测试并确认失败**

Run: `uv run pytest -q tests/test_review_merge.py`
Expected: 新测试因 `merge_numeric_batches` 不存在而 FAIL，Task 1 测试继续 PASS。

- [ ] **Step 3: 实现内存读取、校验、临时写入与替换**

在 `review_merge.py` 中定义以下来源映射，rank 同时决定同状态决胜顺序：

```python
SOURCES = {
    "all-numeric-main": ("spine.npk", 0, "all-numeric-main"),
    "all-numeric-main-alt": ("spine.npk", 1, "all-numeric-main"),
    "base00-review": ("spine.npk", 2, "all-numeric-main"),
    "base00-review-alt": ("spine.npk", 3, "all-numeric-main"),
    "spine-multi-match-spine": ("spine.npk", 4, "all-numeric-main"),
    "spine-batch-main": ("spine.npk", 5, "all-numeric-main"),
    "all-numeric-hero1": ("spine_hero1.npk", 0, "all-numeric-hero1"),
    "all-numeric-hero1-alt": ("spine_hero1.npk", 1, "all-numeric-hero1"),
    "cutin-review": ("spine_hero1.npk", 2, "all-numeric-hero1"),
    "cutin-review-alt": ("spine_hero1.npk", 3, "all-numeric-hero1"),
    "spine-multi-match-hero1": ("spine_hero1.npk", 4, "all-numeric-hero1"),
    "spine-batch-hero1": ("spine_hero1.npk", 5, "all-numeric-hero1"),
    "all-numeric-hero2": ("spine_hero2.npk", 0, "all-numeric-hero2"),
    "all-numeric-hero2-alt": ("spine_hero2.npk", 1, "all-numeric-hero2"),
    "spine-multi-match-hero2": ("spine_hero2.npk", 2, "all-numeric-hero2"),
    "spine-batch-hero2": ("spine_hero2.npk", 3, "all-numeric-hero2"),
    "all-numeric-hero3": ("spine_hero3.npk", 0, "all-numeric-hero3"),
    "all-numeric-hero3-alt": ("spine_hero3.npk", 1, "all-numeric-hero3"),
    "spine-multi-match-hero3": ("spine_hero3.npk", 2, "all-numeric-hero3"),
    "spine-batch-hero3": ("spine_hero3.npk", 3, "all-numeric-hero3"),
    "spine-multi-match-scenerio": ("scenerio.npk", 0, "all-numeric-scenerio"),
    "spine-batch-scenerio": ("scenerio.npk", 1, "all-numeric-scenerio"),
}
```

`merge_numeric_batches` 必须先完成全部输入读取和校验，再写任何目标：

```python
def merge_numeric_batches(output_root: Path, backup_root: Path) -> dict[str, int]:
    records = load_records(output_root)  # 校验 archive、report、saved candidate 与 manifest
    winners = group_and_select(records)
    staging_root = output_root / f".{backup_root.name}.staging"
    if staging_root.exists():
        shutil.rmtree(staging_root)
    staging_root.mkdir(parents=True)
    try:
        counts = write_staging_batches(staging_root, winners)
        replace_batches(output_root, backup_root, staging_root, counts)
        return counts
    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root)
```

`load_records` 同时读取根级 names；`write_staging_batches` 复制获胜 atlas 的 `reports/` 与 `manifest/`，生成根 manifest 和 `{"archive": archive, "selections": selections}`。summary 使用：

```python
counts = Counter(pair["status"] for pair in pairs)
eligible = counts["exact"] + counts["needs_review"] + counts["unmatched"]
summary = {
    "archive": archive,
    "total_pairs": len(pairs),
    "eligible": eligible,
    "counts": dict(counts),
    "exact_rate": counts["exact"] / eligible if eligible else 0,
    "pairs": pairs,
}
```

pairs 按 `(Path(report["page"]).stem 的自然数字值, atlas)` 排序，selections 按相同 atlas 顺序插入，保证重复执行字节一致。替换时先将现有目标 rename 到 `backup_root/<target>`，再将 staging rename 到目标；源旧批次不修改。

- [ ] **Step 4: 添加单行 CLI**

```python
import argparse
from datetime import datetime
from pathlib import Path
from bwp_extractor.review_merge import merge_numeric_batches


def main():
    parser = argparse.ArgumentParser(description="Merge numeric Spine review batches")
    parser.add_argument("--output-root", type=Path, default=Path("output"))
    parser.add_argument("--backup-root", type=Path)
    args = parser.parse_args()
    backup = args.backup_root or args.output_root / "review-progress-backups" / (
        "unified-numeric-" + datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    )
    for name, count in merge_numeric_batches(args.output_root, backup).items():
        print(f"{name}: {count} atlas")


if __name__ == "__main__":
    main()
```

- [ ] **Step 5: 运行迁移测试与相关导出测试**

Run: `uv run pytest -q tests/test_review_merge.py tests/test_bwpro_export.py tests/test_review.py`
Expected: 全部 PASS。

- [ ] **Step 6: 提交迁移器**

```bash
git add src/bwp_extractor/review_merge.py scripts/merge_review_batches.py tests/test_review_merge.py
git commit -m "feat: 支持统一数字复核批次迁移"
git push
```

---

### Task 3: 切换正式导出并迁移实际数据

**Files:**
- Modify: `src/bwp_extractor/bwpro_export.py:16-63`
- Modify: `tests/test_bwpro_export.py`
- Modify: `README.md`
- Modify: `docs/npk-extraction-audit.md`
- Modify: `output/all-numeric-*`（运行迁移生成，不提交 Git）

**Interfaces:**
- Consumes: Task 2 的 `merge_numeric_batches` 与 CLI。
- Produces: 正式导出只读取五个统一主批次和 `all-numeric-{main,hero1,hero2,hero3}-alt`。

- [ ] **Step 1: 先添加注册表行为测试**

将 `tests/test_bwpro_export.py` 中用于正式收集的输入目录改为 `all-numeric-hero2`、`all-numeric-hero1` 等统一名称，并新增一个带 saved 的旧 `spine-multi-match-hero1`。断言旧目录不再产生 source，统一目录的 saved/exact 仍按原规则收集。运行：

Run: `uv run pytest -q tests/test_bwpro_export.py`
Expected: 在注册表修改前，新测试因旧目录仍被收集而 FAIL。

- [ ] **Step 2: 精简 BATCHES 与 RESOURCE_ROOTS**

`BATCHES` 仅保留：

```python
BATCHES = (
    "all-numeric-main",
    "all-numeric-hero1",
    "all-numeric-hero2",
    "all-numeric-hero3",
    "all-numeric-scenerio",
    "all-numeric-main-alt",
    "all-numeric-hero1-alt",
    "all-numeric-hero2-alt",
    "all-numeric-hero3-alt",
)
```

`RESOURCE_ROOTS` 为上述名称映射到现有五个 `animation-*` 资源根，其中 scenerio 使用 `animation-scenerio_20261222_140144`。删除旧 batch 名称映射，不删除磁盘目录。

- [ ] **Step 3: 更新使用文档与审计记录**

README 增加迁移命令并说明统一主批次是正式来源：

```bash
uv run python scripts/merge_review_batches.py --output-root output
```

`docs/npk-extraction-audit.md` 增加合并后 315、248、368、295、2 的数量，并注明旧批次仅作历史备份。运行注册表相关测试：

Run: `uv run pytest -q tests/test_bwpro_export.py tests/test_review_merge.py`
Expected: PASS。

- [ ] **Step 4: 提交代码和文档**

```bash
git add src/bwp_extractor/bwpro_export.py tests/test_bwpro_export.py README.md docs/npk-extraction-audit.md
git commit -m "refactor: 统一数字动画复核与导出来源"
git push
```

- [ ] **Step 5: 保存迁移前基线并执行真实迁移**

用 Python 将 `collect_animation_sources(Path("output"))` 的 1062 个 `resource_id` 及全部 saved `(archive, atlas, candidate)` 写入 `output/review-progress-backups/unified-numeric-baseline.json`。随后运行：

```bash
uv run python scripts/merge_review_batches.py --output-root output
```

Expected stdout：五个目标分别为 315、248、368、295、2。

- [ ] **Step 6: 验证 saved、资源集合与 GUI 数据加载**

重新收集来源，断言资源 ID 集合恰为基线的 1062 项，且所有基线 saved 三元组仍存在。实例化五个 `ReviewSession`，核对状态筛选和数量；重点确认 `all-numeric-hero1` 中旧单图 saved 与新增 needs_review 同时可见于各自筛选。

- [ ] **Step 7: 运行增量导出验证正式产物**

```bash
uv run python scripts/export_bwpro_animations.py --output-root output --output output/bwpro-animations --viewer .tools/SpineViewer/SpineViewerCLI.exe --workers 4
```

Expected：`0 exported、1062 skipped、0 failed`；若已有用户在迁移后新增 saved，则只允许导出这些新增项，不得重导已有完整资源。

- [ ] **Step 8: 最终验证与工作区检查**

```bash
uv run pytest -q && git diff --check && git status --short
```

Expected：全部测试 PASS，Git 工作区无未提交代码或文档。`output/` 的迁移结果和备份保留，不提交 Git。
