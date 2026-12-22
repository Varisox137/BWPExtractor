# Spine Verify Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 自动验收五个批量结果中的 51 个 exact，并生成逐项报告和人工复核联系表。

**Architecture:** `SpineVerifier` 负责 extract、清单检查、SpineViewer query/export、异常隔离和汇总，薄脚本负责参数。Pillow 只用于导出图片有效性和联系表，不用像素分数自动判定内容正确。

**Tech Stack:** Python >=3.12、uv、Pillow、pytest、SpineViewerCLI v0.17.0、OutputStore。

## Global Constraints

- exported = complete + query 返回 0 且动画非空 + 首帧导出成功且非全透明；不是人工验证成功。
- 单项异常不中断，包级 extract 失败也写报告；全部 exported 才返回 0。
- 已有输出目录默认拒绝覆盖，--reuse 才允许复用。
- 优先 born，否则使用 query 列表第一项。
- shared_exact 和高频第一候选只用于人工排序，不自动接受/排除。
- 子进程使用参数数组，输出路径受 OutputStore 限制，真实素材不提交。

---

### Task 1: 自动验收器与合成测试

**Files:**
- Create: `src/bwp_extractor/spine_verify.py`
- Create: `scripts/verify_spine_batch.py`
- Create: `tests/test_spine_verify.py`

**Interfaces:**
- Produces: `SpineVerifier(batch: Path, npk: Path, output: Path, viewer: Path | None = None, reuse: bool = False).run() -> dict`。
- Produces: `reports/verify.json`、`reports/contact-sheet.png`、`frames/<atlas>.png`。

- [x] **Step 1: 写完整成功与共享统计失败测试**

构造两个 exact 和一个 error，模拟 extract/query/export。先实现以下辅助函数：

```python
import json
from types import SimpleNamespace
from PIL import Image


def make_batch(tmp_path, exact):
    batch = tmp_path / "batch"
    (batch / "reports").mkdir(parents=True)
    (batch / "manifest").mkdir()
    pairs = [{"atlas": atlas, "selected": selected, "status": "exact",
              "skeleton": "skel", "error": None} for atlas, selected in exact]
    (batch / "reports/summary.json").write_text(json.dumps({
        "archive": "sample.npk", "total_pairs": len(pairs),
        "eligible": len(pairs), "counts": {"exact": len(pairs)},
        "exact_rate": 1, "pairs": pairs,
    }), encoding="utf-8")
    (batch / "manifest/names.json").write_text(json.dumps({
        selected: f"{atlas}.png" for atlas, selected in exact
    }), encoding="utf-8")
    (tmp_path / "source.npk").write_bytes(b"npk")
    (tmp_path / "viewer.exe").write_bytes(b"viewer")
    return batch


def fake_spine_tools(command, **kwargs):
    if command[:3] == ["uv", "run", "bwp-extractor"]:
        output = Path(command[command.index("--output") + 1])
        (output / "manifest").mkdir(parents=True, exist_ok=True)
        rows = []
        for atlas in ("aaaaaaaa", "bbbbbbbb", "cccccccc"):
            status = "incomplete" if atlas == "cccccccc" else "complete"
            files = [] if status == "incomplete" else [
                f"curated/spine/{atlas}/{atlas}.atlas",
                f"curated/spine/{atlas}/{atlas}.skel",
                f"curated/spine/{atlas}/{atlas}.png",
            ]
            rows.append({"id": atlas, "status": status, "missing": [], "files": files})
            for relative in files:
                path = output / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"resource")
        (output / "manifest/animations.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8",
        )
        return SimpleNamespace(returncode=0)
    if "query" in command:
        return SimpleNamespace(returncode=0, stdout="Name\tDuration\nborn\t1.1\nidle\t2.0\n")
    if "export" in command:
        target = Path(command[command.index("-o") + 1])
        target.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (10, 10), (255, 0, 0, 255)).save(target)
        return SimpleNamespace(returncode=0)
    raise AssertionError(command)


def test_verify_exports_and_marks_shared_candidates(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[
        ("aaaaaaaa", "shared01"), ("bbbbbbbb", "shared01"), ("cccccccc", "broken00"),
    ])
    output = tmp_path / "verify"
    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", fake_spine_tools)

    result = SpineVerifier(batch, tmp_path / "source.npk", output,
                           viewer=tmp_path / "viewer.exe").run()

    assert result["total"] == 3
    assert result["exported"] == 2
    assert result["error"] == 1
    assert result["shared_exact"] == {"shared01": ["aaaaaaaa", "bbbbbbbb"]}
    assert (output / "reports/contact-sheet.png").is_file()
```

辅助 `make_batch()` 写 summary、合并 names、animations 和 curated 文件；fake query 返回 `Name\tDuration\nborn\t1.1\nidle\t2.0\n`，fake export 用 Pillow 创建非空 PNG。broken00 的清单标为 incomplete，验证后续两项仍处理。

- [x] **Step 2: 写异常与目录保护测试**

覆盖 query 非零、空动画列表、export 非零、全透明图片、已有输出目录拒绝覆盖及 --reuse。fake query 分别返回空表或指定错误，fake export 创建全透明图或返回 1，断言对应项为 error 且其余项为 exported。

已有目录含一个手动文件时默认抛出 ValueError 且不删除文件；reuse=True 时允许继续。缺 summary、空 exact 列表也抛 ValueError。

- [x] **Step 3: 运行测试确认先失败**

Run: `uv run pytest -q tests/test_spine_verify.py`
Expected: FAIL，提示 `bwp_extractor.spine_verify` 不存在。

- [x] **Step 4: 实现预校验与 extract**

`run()` 先校验 batch summary 为对象、archive 唯一、exact 非空、names.json 存在、npk 为文件。输出目录存在且非空且 reuse=False 时拒绝。

调用：

```python
subprocess.run([
    "uv", "run", "bwp-extractor", "extract", str(npk),
    "--output", str(output),
])
```

非零时写 `reports/verify.json`，包含 archive、total、exported=0、error=total、items 错误详情，然后返回汇总。

- [x] **Step 5: 实现单项 query/export**

按每个 atlas 的报告从验收输出读取 raw atlas、raw skeleton 和对应 converted PNG，独立组包；标签使用 `recovered_label()`，避免共享签名和同页名覆盖。结构检查要求 `status == "complete"`、missing 为空、files 全部在 output 内且存在。

`query` 使用 `viewer query skel --animation`；解析 tab 分隔的动画名，优先 born。`export` 使用：

```python
[
    str(viewer), "export", str(skel), "--atlas", str(atlas),
    "-f", "Png", "-o", str(frame), "-a", animation,
    "--time", "0", "--no-progress",
]
```

frame 为 `output/frames/<atlas>.png`。执行后用 Pillow 打开并 `verify()`，再检查尺寸和非全透明。逐项记录 atlas、selected、animation、status、frame、error。

- [x] **Step 6: 实现汇总和联系表**

汇总包含 archive、total、exported、error、items、shared_exact、frequent_top_candidates。shared_exact 仅列出 selected 对应多个 atlas 的项；frequent 从 batch 各 atlas 报告的第一候选计数并降序排列。

联系表顶部只显示一次 archive，每格为 atlas、selected 和导出帧。无导出帧时用文本占位，不伪造图片。汇总写完后返回 dict，任一 error 时脚本退出 1，否则 0。

- [x] **Step 7: 实现薄脚本并提交**

`verify_spine_batch.py` 解析 `batch --npk --output --spine-viewer --reuse`，调用 SpineVerifier。运行：

Run: `uv run pytest -q tests/test_spine_verify.py`

然后：

```bash
git add src/bwp_extractor/spine_verify.py scripts/verify_spine_batch.py tests/test_spine_verify.py
git commit -m "feat: 增加 Spine exact 自动验收"
git push
```

---

### Task 2: 五包真实运行与人工复核

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-12-22-spine-verify.md`

- [x] **Step 1: 并行验收五包**

分别运行：

```bash
uv run python scripts/verify_spine_batch.py output/spine-batch-hero1 \
  --npk E:/yysbwp_data/com.netease.yysbwp/files/netease/g97/Documents/res/spine_hero1.npk \
  --output output/spine-verify-hero1
uv run python scripts/verify_spine_batch.py output/spine-batch-hero2 \
  --npk E:/yysbwp_data/com.netease.yysbwp/files/netease/g97/Documents/res/spine_hero2.npk \
  --output output/spine-verify-hero2
uv run python scripts/verify_spine_batch.py output/spine-batch-hero3 \
  --npk E:/yysbwp_data/com.netease.yysbwp/files/netease/g97/Documents/res/spine_hero3.npk \
  --output output/spine-verify-hero3
uv run python scripts/verify_spine_batch.py output/spine-batch-main \
  --npk E:/yysbwp_data/com.netease.yysbwp/files/netease/g97/Documents/res/spine.npk \
  --output output/spine-verify-main
uv run python scripts/verify_spine_batch.py output/spine-batch-scenerio \
  --npk E:/yysbwp_data/com.netease.yysbwp/files/netease/g97/Documents/res/scenerio.npk \
  --output output/spine-verify-scenerio
```

分别记录退出码和耗时。总数必须为 2、5、19、22、3，合计 51。

- [x] **Step 2: 核对报告并人工查看联系表**

逐包断言 animations 中 exact 对应项的 files 存在、verify.json 计数吻合、frame 路径位于 output 内且可读取。读取五张联系表，记录明显错图、缺件、翻转或透明异常；特别检查共享 exact 和高频第一候选。自动 exported 与人工结论分别记录。

- [x] **Step 3: 更新 README 与计划**

写明自动验收命令、exported 与人工验证的区别、共享/高频列表及五包实际结果。说明 18909 已由用户手动播放确认，其他项不能仅凭导出成功宣称正确。

- [x] **Step 4: 全量验收并提交**

运行 `uv run pytest -q`、`git diff --check` 和 `git status --short`，确认 output/.tools 未入库，然后：

```bash
git add README.md docs/superpowers/plans/2026-12-22-spine-verify.md
git commit -m "docs: 记录 Spine exact 自动验收结果"
git push
```


## 实际验收记录

- 全量自动化测试：223 passed。
- 五包 exact 共 51 项，全部完成 extract、独立消歧组包、SpineViewer 查询和首帧导出，error 均为 0。
- 清单 ID 唯一，archive/atlas/skeleton 来源匹配，帧文件均存在且可读取。
- `18909` 已由用户手动播放确认；其他 exported 项默认 `needs_visual_review`。
- 联系表已检查共享素材和主要渲染结果，未见明显错图、缺件或透明异常。
- hero3 的 `a02fb7d2` corrupt 已记录 warning，其他 extract/JSON/query/export/旧帧错误均按失败处理。
