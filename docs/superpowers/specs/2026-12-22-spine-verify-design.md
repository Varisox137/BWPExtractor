# Spine Exact 资源自动验收设计

日期：2026-12-22

## 目标

对五个批量结果中的 51 个 exact 自动执行完整验收：重新生成完整资源组、检查动画清单、用 SpineViewer 查询动画并导出首帧，最后生成逐项报告和人工复核联系表。

`18909` 已由用户手动复制贴图并确认可正常播放，这是一个真实成功样本，不代表其余 50 个 exact 已验证。现有 curated 和手动复制文件不覆盖。

## 方案选择

采用“每包一次 extract + 每项 query/export + 联系表”。

- 不只做 complete 检查：三文件存在无法证明贴图正确。
- 不用自动像素相似度直接判定正确：首帧姿势和裁切可能不同，自动分数只能辅助，最终仍需人工查看联系表。
- 不为单项失败中断批次：错误可能只影响一个 skeleton 或图片。

## 可复用接口

新增 `SpineVerifier` 和薄启动脚本：

```bash
uv run python scripts/verify_spine_batch.py BATCH_OUTPUT \
  --npk path/to/source.npk --output output/spine-verify-hero1
```

`BATCH_OUTPUT` 是含 `reports/summary.json` 和 `manifest/names.json` 的批量匹配结果。`--spine-viewer` 可覆盖 CLI 路径，默认使用项目内 `.tools/SpineViewer/SpineViewerCLI.exe`。

默认拒绝使用已有验收输出目录，避免覆盖人工修改；显式 `--reuse` 才允许复用缓存。每包使用独立新目录。

## 执行流程

1. 读取批量 summary，校验单 archive 和 exact 列表。
2. 调用 `uv run bwp-extractor extract NPK --output VERIFY_OUTPUT`（不带合并 names.json），在验收输出中生成 raw/converted；失败时记录包级错误，不进入后续单项。若退出码 1 仅由已知 `a02fb7d2` corrupt 导致且无 archive/patch issue，允许继续并写 warning；其他失败仍按包级错误处理。
3. 对每个 exact，按该 atlas 的报告从验收输出读取 raw atlas、raw skeleton 和对应 converted PNG，独立组包并生成 animations.jsonl。标签使用 `recovered_label()`，因此共享签名和同页名不会覆盖；动画 source 保留 archive/atlas/skeleton 三元组。
   - 结构检查要求 `status == "complete"`、missing 为空且 files 全部位于验收目录并实际存在。
   - 执行 `SpineViewerCLI query SKEL --animation`，要求返回 0 且动画列表非空。优先选择 `born`，否则选择列表第一项。
   - 执行 `SpineViewerCLI export SKEL --atlas ATLAS -f Png -o FRAME -a ANIMATION --time 0 --no-progress`，要求返回 0 且 PNG 存在、尺寸非零、alpha 非全透明。每项使用独立临时文件，旧帧不得冒充新导出。
4. 生成 `reports/verify.json` 和 `reports/contact-sheet.png`。

任何单项异常记录 `status`、错误类型和消息后继续。包级 extract 失败也写报告并返回 1。

## 状态口径

- `complete`：结构检查通过。
- `exported`：结构、query 和首帧导出全部通过。
- `error`：缺文件、清单不完整、query/export 失败或导出图片无效。
- `needs_visual_review`：所有 exported 项的默认人工状态；不能自动宣称内容正确。

命令只有在全部 exact 都为 exported 时返回 0，否则返回 1。报告同时给出 total/exported/error 计数，不把 exported 写成完整动画数。

## 共享与高频候选

同一 NPK 内独立 atlas 共用候选池，重复出现是预期现象，既可能是正常共享素材，也可能是几何评分偏差。

报告增加：

- `shared_exact`：同一图片签名被多个 exact atlas 使用。hero3 的 `7b0400bf`（8 组）和 `d0290949`（10 组）、scenerio 的 `eb4c08f6`（2 组）优先人工复核。
- `frequent_top_candidates`：按各 atlas 第一候选出现次数降序列出。已观察到 hero3 的 `7b0400bf` 为 22 个第一候选、主包的 `8874288f` 为 12 个、scenerio 的 `7af806c7` 为 9 个。

重复频率只用于排序人工复核，不自动接受或排除。

## 输出与联系表

```text
<verify-output>/
  raw/
  converted/
  curated/spine/<id>/
  manifest/animations.jsonl
  reports/verify.json
  reports/contact-sheet.png
  frames/<atlas>.png
```

联系表顶部只显示一次 archive，每格包含 atlas、所选图片签名和导出帧，供人工检查人物、贴图、裁切、透明度和明显错误。需要连续动画时再人工用 GUI 或 Frames 复验，首帧通过不代表整段动画正确。

## 测试

使用合成清单、atlas/skel/PNG 和假的 SpineViewer CLI：

- complete/exported/error 分类和后续项继续；
- born 优先及第一动画回退；
- query 非零、空动画、export 非零、空 PNG/全透明；
- 输出目录拒绝覆盖与 --reuse；
- shared_exact 和 frequent_top_candidates 统计；
- 子进程参数数组、路径约束和退出码；
- 联系表可读取且 archive 只显示一次。

全量测试后并行验收五个真实包，核对总数 51，记录 exported/error、共享项和联系表。真实素材不提交。

## 完成标准

- 脚本与合成测试通过，全量测试无回归。
- 51 个 exact 均有逐项结果，包级或单项错误不中断其他项。
- 汇总、共享/高频列表和联系表存在且路径有效。
- 主上下文读取联系表，报告哪些样本通过、哪些需要人工复核；不把自动导出数量等同于人工验证成功数量。
