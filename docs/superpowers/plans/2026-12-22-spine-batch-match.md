# Spine Batch Match Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 实现按 NPK 隔离的单区域贴图批量扫描、命中率汇总和 exact 合并映射。

**Architecture:** 新 `SpineMatchBatch` 读取 entries 和 spine_recovery，逐项复用 `SpineImageMatcher`，自身只负责几何预筛选、状态汇总、异常隔离和合并 names.json。CLI 保持单 atlas 命令不变。

**Tech Stack:** Python >=3.12、uv、Pillow、pytest、现有 OutputStore/SpineImageMatcher。

## Global Constraints

- 仅处理 `spine_recovery.status == "unique"`；其他 pair 为 `skipped`。
- eligible = exact + needs_review + unmatched；exact_rate = exact / eligible，eligible 为零时为 0。
- 合并 names.json 仅含 exact；批量错误不删除旧合并映射，无错误且无 exact 时删除旧合并映射。
- 同一输入必须只有一个 archive；缺清单、多 archive 或无效输入不生成空成功汇总。
- needs_review/unmatched/unsupported/skipped 不导致失败；error 不中断后续项但使命令返回 1。
- 输入只读，输出使用 OutputStore，真实素材不提交。

---

### Task 1: 批量调度、汇总与 CLI

**Files:**
- Create: `src/bwp_extractor/spine_batch.py`
- Create: `tests/test_spine_batch.py`
- Modify: `src/bwp_extractor/cli.py`
- Modify: `tests/test_cli.py`

**Interfaces:**
- Consumes: `SpineImageMatcher(extract_root, output).run(atlas_signature)` 和 `parse_atlas_geometry(data)`。
- Produces: `SpineMatchBatch(extract_root: Path, output: Path).run() -> dict`。
- Produces: `reports/summary.json` 和无错误时的 `manifest/names.json`。

- [x] **Step 1: 写分类、计数和合并映射失败测试**

用真实 atlas/PNG 和最小报告构造 exact、needs_review、unmatched、unsupported、skipped。先实现以下辅助函数：

```python
import json
from PIL import Image, ImageDraw


def make_batch_root(tmp_path):
    root = tmp_path / "extract"
    (root / "manifest").mkdir(parents=True)
    (root / "reports").mkdir()
    (root / "manifest/entries.jsonl").write_text("", encoding="utf-8")
    (root / "reports/run.json").write_text(json.dumps({
        "spine_recovery": {"pairs": []},
    }), encoding="utf-8")
    return root


def add_atlas(root, signature, rotated):
    path = root / "raw/sample.npk"
    path.mkdir(parents=True, exist_ok=True)
    (path / f"{signature}.atlas").write_text(
        "\n17709.png\nsize: 8,8\nformat: RGBA8888\nfilter: Linear,Linear\n"
        f"repeat: none\n17709\n  rotate: {str(rotated).lower()}\n"
        "  xy: 2, 2\n  size: 4, 5\n  orig: 4, 5\n  offset: 0, 0\n",
        encoding="utf-8",
    )
    with (root / "manifest/entries.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "archive": "sample.npk", "signature": signature, "status": "success",
            "kind": "atlas", "raw_path": f"raw/sample.npk/{signature}.atlas",
            "converted_path": None,
        }) + "\n")
    add_pair(root, signature, "unique")


def add_pair(root, signature, status, archive="sample.npk"):
    report_path = root / "reports/run.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["spine_recovery"]["pairs"].append({
        "archive": archive, "atlas": signature, "skeleton": "skeleton",
        "status": status,
    })
    report_path.write_text(json.dumps(report), encoding="utf-8")


def add_png(root, signature, size, bbox):
    path = root / "converted/sample.npk" / f"{signature}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle(
        (bbox[0], bbox[1], bbox[2] - 1, bbox[3] - 1), fill=(255, 0, 0, 255),
    )
    image.save(path)
    with (root / "manifest/entries.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "archive": "sample.npk", "signature": signature, "status": "success",
            "kind": "png", "raw_path": None,
            "converted_path": path.relative_to(root).as_posix(),
        }) + "\n")


def test_batch_counts_and_combines_only_exact(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_atlas(root, "aaaaaaaa", rotated=False)
    add_png(root, "11111111", size=(8, 8), bbox=(2, 2, 6, 7))
    add_atlas(root, "bbbbbbbb", rotated=False)
    add_png(root, "22222222", size=(8, 8), bbox=(2, 2, 6, 6))
    add_atlas(root, "cccccccc", rotated=False)
    add_atlas(root, "dddddddd", rotated=True)
    add_pair(root, "eeeeeeee", status="ambiguous")

    result = SpineMatchBatch(root, tmp_path / "out").run()

    assert result["eligible"] == 3
    assert result["counts"] == {
        "exact": 1, "needs_review": 1, "unmatched": 1,
        "unsupported": 1, "skipped": 1, "error": 0,
    }
    assert result["exact_rate"] == 1 / 3
    assert json.loads((tmp_path / "out/manifest/names.json").read_text()) == {
        "11111111": "17709.png",
    }
```

辅助函数必须生成单区域 atlas、对应 entries/pairs 和真实 PNG；不存在的 PNG 不写入 entries，因此 c 为 unmatched。检查各 atlas 子目录报告均存在。

- [x] **Step 2: 写异常、空 eligible 和 archive 隔离测试**

覆盖：

```python
def test_batch_error_continues_and_preserves_old_mapping(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_pair(root, "deadbeef", status="unique")
    add_atlas(root, "aaaaaaaa", rotated=False)
    add_png(root, "11111111", size=(8, 8), bbox=(2, 2, 6, 7))
    output = tmp_path / "out"
    OutputStore(output).write_json("manifest/names.json", {"old": "old.png"})

    result = SpineMatchBatch(root, output).run()

    assert result["counts"]["error"] == 1
    assert result["counts"]["exact"] == 1
    assert json.loads((output / "manifest/names.json").read_text()) == {"old": "old.png"}


def test_empty_eligible_has_zero_rate_and_removes_stale_mapping(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_pair(root, "eeeeeeee", status="ambiguous")
    output = tmp_path / "out"
    OutputStore(output).write_json("manifest/names.json", {"old": "old.png"})
    result = SpineMatchBatch(root, output).run()
    assert result["eligible"] == result["exact_rate"] == 0
    assert not (output / "manifest/names.json").exists()
```

另测缺 manifest/report 和 pairs 含两个 archive 时抛出 ValueError，且不写 summary。

- [x] **Step 3: 运行测试确认先失败**

Run: `uv run pytest -q tests/test_spine_batch.py`
Expected: FAIL，提示 `bwp_extractor.spine_batch` 不存在。

- [x] **Step 4: 实现预校验与逐项调度**

`run()` 先验证 extract_root、entries.jsonl 和 reports/run.json，再验证所有 pair 只有一个 archive。逐项执行：

```python
if pair["status"] != "unique":
    status = "skipped"
elif not atlas_record_exists:
    status = "error"
else:
    try:
        parse_atlas_geometry(raw_bytes)
    except ValueError as error:
        status = "unsupported" if str(error) == "Unsupported atlas geometry" else "error"
    else:
        status = SpineImageMatcher(extract_root, output / atlas_signature).run(atlas_signature)["status"]
```

任何单 atlas OSError/ValueError 都记为 error 并继续；每项保留 atlas、status、selected、skeleton 和 error。skipped 的 error 字段保存原 pair.status。

- [x] **Step 5: 实现汇总和合并映射**

汇总字段固定为：

```python
{
    "archive": archive,
    "total_pairs": len(pairs),
    "eligible": eligible,
    "counts": dict(counts),
    "exact_rate": exact / eligible if eligible else 0,
    "pairs": results,
}
```

先写 summary。只有 `counts["error"] == 0` 时才更新合并映射：收集所有 `status == "exact"` 的 `selected: page`，无 exact 时删除旧文件；有 error 时保留旧文件且不改写。

- [x] **Step 6: 注册 CLI 并跑相关测试**

新增 `spine-match-batch INPUT --output DIR`，捕获 OSError/ValueError 返回 1；正常汇总后 counts.error 非零返回 1，否则返回 0。测试参数转发、error 状态和退出码。

Run: `uv run pytest -q tests/test_spine_batch.py tests/test_cli.py`
Expected: PASS，既有命令无回归。

- [x] **Step 7: 提交实现**

```bash
git add src/bwp_extractor/spine_batch.py src/bwp_extractor/cli.py tests/test_spine_batch.py tests/test_cli.py
git commit -m "feat: 增加单区域 Spine 批量匹配"
git push
```

---

### Task 2: 五包真实验收与文档

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-12-22-spine-batch-match.md`

- [x] **Step 1: 分别扫描五个真实输出**

```bash
uv run bwp-extractor spine-match-batch output/animation-spine-hero1_20261222_041656 --output output/spine-batch-hero1
uv run bwp-extractor spine-match-batch output/animation-spine-hero2_20261222_041926 --output output/spine-batch-hero2
uv run bwp-extractor spine-match-batch output/animation-spine-hero3_20261222_042354 --output output/spine-batch-hero3
uv run bwp-extractor spine-match-batch output/animation-spine_20261222_134859 --output output/spine-batch-main
uv run bwp-extractor spine-match-batch output/animation-scenerio_20261222_140144 --output output/spine-batch-scenerio
```

记录每条命令退出码和耗时。eligible 必须分别为 41、93、67、100、18，总计 319；不得出现 error。

- [x] **Step 2: 核对汇总与合并映射**

用 Python 逐项断言：五份 summary 的分类计数和 eligible 一致；exact_rate 分母正确；合并 names.json 仅来自对应 archive 的 exact 项；没有 exact 时不存在合并映射；所有报告和缩略图均位于指定输出目录。记录实际 exact、needs_review、unmatched 和总耗时，不把 exact 数写成完整动画数。

- [x] **Step 3: 更新 README 与计划**

增加 spine-match-batch 用法、输出结构、eligible/exact_rate 定义、错误语义和五包实际统计。说明批量只生成候选和映射，完整动画仍需 extract 与 SpineViewer 验证。

- [x] **Step 4: 全量验收并提交**

运行 `uv run pytest -q`、`git diff --check` 和 `git status --short`，确认 output/.tools 未入库，然后：

```bash
git add README.md docs/superpowers/plans/2026-12-22-spine-batch-match.md
git commit -m "docs: 记录单区域批量匹配验收"
git push
```


## 实际验收记录

- 全量自动化测试：208 passed。
- 五包 eligible：41 / 93 / 67 / 100 / 18，总计 319。
- 五包 exact：2 / 5 / 19 / 22 / 3，总计 51，整体 exact_rate 约 15.99%；error 均为 0。
- 五包耗时约：100 / 222 / 209 / 339 / 201 秒。
- 已逐包断言分类计数、exact_rate、合并映射仅含 exact、needs_review/unmatched 报告存在、unsupported/skipped 无旧生成物。
- 审查修复覆盖 archive 隔离、签名路径预检、重复 atlas、非法 JSON 结构、坏 PNG、清理 I/O 异常及磁盘 summary 内容。
