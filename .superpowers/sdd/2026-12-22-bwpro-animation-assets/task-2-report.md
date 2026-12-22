# Task 2 Report: Spine 结构解析与唯一证据配对

## 状态与提交

- 状态：完成。
- 实现提交：`392e64c` (`feat: 增加 Spine 唯一证据配对`)。
- 分支：`feature/bwpro-animation-assets`。

## 修改

### `src/bwp_extractor/spine.py`

- 新增冻结数据类 `AtlasInfo` 与 `SpinePair`，字段和类型与简报一致。
- 新增 `parse_atlas()`：复用 `parse_atlas_pages()` 收集页面；仅将“无缩进的一行，下一缩进行以 `rotate:` 或 `bounds:` 开头”识别为区域头。
- 新增 `is_spine_skeleton()`：以 varint 长度依次读取前两个 Spine 字符串，支持可选 NUL 终止符；第二个字符串必须完整匹配 `\d+\.\d+\.\d+`。长度越界、varint 越界、非 UTF-8、空长度和非法版本均返回 `False`。
- 新增 `recover_spine_pairs()`：
  - 先收集 atlas 区域 token，再逐个验证 skeleton；每个有效 skeleton 只进行一次逐字节证据扫描。
  - 只有当前字节等于某区域 UTF-8 字节长度加一，且后续完整字节序列等于该区域名时，才记录证据。
  - 以 token 到 skeleton 集合的索引计算唯一认领集和全部候选集。
  - 唯一认领集恰有一个时暂列 `unique`；多个为 `conflicting`；无唯一认领但有候选为 `ambiguous`；其余为 `unmatched`。
  - 同一 skeleton 被多个 atlas 暂列 `unique` 时，将所有相关组改为 `conflicting`，并清空 skeleton 配对。
  - atlas、evidence、candidates 均排序输出。
- 未改动 `build_spine_bundle()`、路径安全逻辑、`pipeline.py`、`media.py` 或 CLI。

### `tests/test_spine.py`

- 新增简报指定的 atlas/skeleton 合成辅助函数，字符串长度前缀严格使用 UTF-8 字节长度加一。
- 新增 `rotate:` 与 `bounds:` 两种区域头解析测试，以及 unmatched 断言。
- 新增唯一证据、共享证据歧义、多个唯一证据冲突、重复认领冲突测试。
- 新增完整区域名测试，防止把 `part_extra` 中的子串当成 `part` 证据。
- 新增截断、非法版本、非 UTF-8 skeleton 输入测试。
- 保留并通过全部既有 bundle、路径穿越和原子替换测试。

## 决策

- `evidence` 记录 atlas 中所有实际匹配到有效 skeleton 的区域 token，而非仅记录最终唯一 token；`candidates` 记录共享任一证据的全部有效 skeleton。两者都只用于解释结果，不参与猜测配对。
- 非 `unique` 状态的 `skeleton` 一律为 `None`，包括重复认领后升级的 `conflicting`，避免下游误用未确认配对。
- 证据扫描严格按简报使用单字节长度前缀；不匹配时保守落入 `ambiguous` 或 `unmatched`，不使用文件名、大小、顺序、图片尺寸或最高分等替代信号。

## 测试命令与真实输出

### RED：接口尚不存在

命令：

```bash
uv run pytest -q tests/test_spine.py
```

真实结果：退出码 2，收集阶段按预期失败：

```text
ImportError: cannot import name 'is_spine_skeleton' from 'bwp_extractor.spine'
1 error in 0.12s
```

### 实现后的中间运行

命令：

```bash
uv run pytest -q tests/test_spine.py
```

真实结果：退出码 1，`20 passed` 前有一项失败：

```text
FAILED tests/test_spine.py::test_rejects_malformed_spine_skeletons[\x05hash\x073.6.52-extra]
AssertionError: assert not True
1 failed, 20 passed in 0.30s
```

原因是测试 fixture 的长度前缀写为 `0x07`，实际只声明 `3.6.52`，后面的 `-extra` 不属于版本字符串。将前缀修正为完整 `3.6.52-extra` 所需的 `0x0d` 后重跑；未为该失败修改生产代码。

### GREEN：Spine 专项

命令：

```bash
uv run pytest -q tests/test_spine.py
```

真实输出：

```text
.....................                                                    [100%]
21 passed in 0.25s
```

### 全量回归

命令：

```bash
uv run pytest -q
```

真实输出：

```text
........................................................................ [ 55%]
..........................................................               [100%]
130 passed in 1.68s
```

### Diff 检查

命令：

```bash
git diff --check
```

真实结果：退出码 0，无输出。

## Concerns

无。
