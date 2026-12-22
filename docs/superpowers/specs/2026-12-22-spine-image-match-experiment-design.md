# Spine 贴图自动匹配小规模实验设计

日期：2026-12-22

## 目标

在现有 extract 输出之上实现一个轻量 `spine-match` 命令：利用 atlas 页面尺寸、单区域几何参数与候选 PNG 的 alpha bbox 自动筛选和排名，生成可人工核对的候选报告与缩略图索引，并在确认后生成现有提取器可消费的 `names.json`。

本实验不破解 NPK 原始路径，不实现多区域全自动匹配，也不把近似评分当作可靠匹配。最终必须用 SpineViewer 实际查询和渲染验证，不能仅凭三文件齐全宣布动画恢复成功。

## 方案选择

采用“几何约束筛选 + 人工确认 + SpineViewer 渲染验证”。

- 不采用本轮路径哈希字典破解：适合后续扩大自动化，但需要额外的目录候选生成与命中验证。
- 不采用纯人工遍历：无需新算法，但每个资源需查看上百张图片，效率低。
- 不采用近似分数自动接受：透明边距、旋转和打包方式会造成误差，可能生成内容错误但形式完整的资源组。

## 命令与输入

```bash
uv run bwp-extractor spine-match EXTRACT_OUTPUT \
  --atlas 001bc587 --output output/spine-match

uv run bwp-extractor spine-match EXTRACT_OUTPUT \
  --atlas 001bc587 --output output/spine-match --select d41f1db8
```

`EXTRACT_OUTPUT` 是已经包含 `manifest/entries.jsonl`、raw atlas 和 converted PNG 的目录。实验首先使用 `output/animation-spine-hero1_<时间戳>` 和 atlas 签名 `001bc587`（资源标签 `17709`）。`d41f1db8` 只是当前几何评分最高的真实候选，必须经渲染验证，不预设为正确答案。

## 匹配范围与算法

第一版只自动处理：

- 一个 atlas 页面；
- 一个未旋转区域；
- `size == orig`；
- `offset == (0, 0)`。

其他 atlas 返回明确的 `unsupported`，不自动接受候选。

处理步骤：

1. 从 entries 清单定位 atlas raw 文件及当前 archive 的 converted PNG，避免跨包混选。
2. 按 atlas 页面 `size` 过滤不同尺寸的 PNG。
3. 逐张读取候选 PNG 尺寸和 alpha bbox，不同时保留所有候选的 decoded 图片。
4. 分别计算 bbox 起点、宽高与 atlas `xy/size` 的绝对误差，形成可解释的总分；同时记录各分项，禁止只用不透明的综合“相似度”。
5. 按总分、bbox 明细和签名稳定排序；JSON 报告记录全部有效候选，缩略图索引固定展示前 12 项。

只有满足以下全部条件才自动接受：

- 候选页面尺寸与 atlas 完全一致；
- alpha bbox 与 atlas `xy/size` 完全相等；
- 精确匹配候选只有一个。

没有唯一精确匹配时，状态为 `needs_review`；没有符合页面尺寸的候选时为 `unmatched`。这两种情况都不自动生成名称映射，也不视为命令执行异常。

## 输出

使用 `OutputStore` 写入：

- `reports/spine-image-match.json`：atlas 签名、archive、页面、区域参数、状态、自动选择项、候选签名及评分明细。
- `reports/spine-image-match.png`：排名靠前候选的缩略图索引，标注签名与分数；只用于本地人工核对，不进入 Git。
- `manifest/names.json`：仅在唯一精确匹配或用户显式 `--select <签名>` 时生成，内容为现有 NameResolver 接受的“八位签名 → 页面文件名”对象。

`--select` 只能选择本次报告内的候选；不存在或非法签名明确失败。显式选择表示用户决定，不反写成算法的 `exact` 证据。

输出目录可包含真实素材，继续由 `output/` 和 `samples/` 的忽略规则排除；输入 extract 目录只读。

## SpineViewer 真实验证

候选确认后：

1. 将生成的 `names.json` 传给现有 `extract --names`，输出到新的 `output/spine-demo`，保留原始实验结果。
2. 检查 `manifest/animations.jsonl` 中 `17709` 是否为 `complete`，以及 atlas、skel、PNG 是否同组存在。
3. 使用项目内 `.tools/SpineViewer/SpineViewerCLI.exe query --animation` 查询 skeleton 动画列表。
4. 使用 `SpineViewerCLI export -f Png -a born` 导出实际渲染帧，读取图片检查人物、贴图、裁切和透明度。
5. 若渲染错误，记录候选不成立，不修改报告掩盖失败；若正确，记录第一个完整 Spine 恢复样本。

同时补跑 `Documents/res/spine.npk` 到带开始时刻的 `output/animation-spine_<时间戳>/`。此前缺少该目录只是因为它不在 hero1/2/3 验收范围，并非被代码排除；本次只验证其现有提取和恢复报告能生成，不扩大自动贴图匹配范围。

## 批量工作流与旧副本清理

新增 `scripts/extract_all.py`，把此前一次性的 NPK 逐包运行与媒体转换整理为可复用命令。以 g97 为来源基准时：

- 所有 NPK 输出目录都以开始时刻结尾。Spine 相关包使用 `animation-spine_<时间戳>`、`animation-spine-hero1/2/3_<时间戳>` 和 `animation-scenerio_<时间戳>`；其他包保留“相对路径下划线连接 + 开始时刻”。重复运行需要显式去重时才清理旧副本。
- 没有 `converted/` 的目录仍改为点开头。
- 媒体统一输出到 `animation-media_<开始时刻>`，批量汇总记录每包开始时刻、最终目录和退出状态。

脚本提供显式 `--cleanup-duplicates`。只有在新提取已经生成清单和报告、旧新来源 SHA-256 一致且 `raw/`、`converted/` 文件集合一致时，才删除旧目录；任一条件不满足都保留并报告。清理在新提取之后执行，绝不因新输入缺失或包级错误而删除旧结果。已知 hero3 的单条目 corrupt 不妨碍其余有效结果的去重，但整个工作流仍返回非零。

本轮已在主输出中核实并删除五份旧副本：hero1/2/3、spine 和 scenerio 的旧路径+时间目录与新 animation 目录来源及文件集合完全一致；其他旧目录不动。本轮不重复执行耗时完整 52 包工作流，改用合成数据验证脚本行为。

## 测试

合成测试覆盖：

- 页面尺寸过滤；
- 唯一精确匹配自动接受；
- 多个精确匹配转为 `needs_review`；
- 近似候选只排名、不自动接受；
- 区域旋转、多区域、非零 offset 和 `size != orig` 返回 unsupported；
- `--select` 合法生成映射，非法选择失败；
- 不同 archive 的 PNG 不混选；
- 输出路径安全和缩略图文件可读取。

运行相关测试后，必须跑全量 `uv run pytest -q`。真实样本的输出、映射、缩略图和渲染帧不提交。

## 完成标准

- 新命令及自动化测试通过，现有功能无回归。
- 真实 `17709` 候选报告与缩略图生成。
- 明确记录 `d41f1db8` 或其他最终候选的验证结果。
- 只有实际 SpineViewer 查询和导出均成功、渲染图片经检查合理时，才报告第一个完整 Spine 样本恢复成功。
- `output/animation-spine_<时间戳>/` 已生成并核对报告；未进行匹配的资源仍保持原有 incomplete/unresolved 口径。
