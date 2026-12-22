# 单区域 Spine 贴图批量扫描设计

日期：2026-12-22

## 目标

在现有单 atlas `spine-match` 之上增加批量扫描，按 NPK 统计单区域资源的自动匹配命中率。批量只负责调度、隔离和汇总，不放宽唯一精确匹配与人工选择规则，不实现多区域自动配对。

## 已确认范围

五个真实输出中，满足“唯一 skeleton 配对 + 单页面、单区域、未旋转、size == orig、offset 为零”的 atlas 共 319 个：

- hero1：41
- hero2：93
- hero3：67
- spine：100
- scenerio：18

这些是本轮几何eligible范围。其他唯一配对但几何不支持、配对歧义/冲突/未匹配的资源仍保留原报告，不进入自动映射。

## 方案

新增独立命令：

```bash
uv run bwp-extractor spine-match-batch EXTRACT_OUTPUT --output output/spine-batch-hero1
```

不采用直接修改 `spine-match` 增加隐式全包扫描，因为单 atlas 行为需要保持兼容；也不采用跨 NPK 候选池，因为相同人物或异画可能导致错误配对。

新增 `SpineMatchBatch` 调度器，复用 `SpineImageMatcher` 的单 atlas 解析、评分、精确接受和缩略图行为。

## 分类与汇总

逐项读取 `manifest/entries.jsonl` 和 `reports/run.json` 的 `spine_recovery.pairs`：

- 仅处理 `status == "unique"` 的 pair；其余记为 `skipped`，并保留原因。
- 几何条件不满足记为 `unsupported`，不调用候选图片扫描。
- 满足几何条件后调用现有匹配器，结果沿用 `exact`、`needs_review`、`unmatched`。
- 清单缺文件、图片损坏或其他单 atlas 异常记为 `error`，继续后续 atlas。

`eligible` = `exact + needs_review + unmatched`。`exact_rate = exact / eligible`，eligible 为零时为 0，不将 skipped/unsupported 计入分母。报告同时给出 total_pairs、eligible、skipped、unsupported、error，避免用总资源数夸大命中率。

`needs_review`、`unmatched`、`unsupported` 和 `skipped` 都是正常分析结果，不使命令失败；存在 `error` 时最终返回 1，但仍写完整汇总。

## 输出与隔离

每个 atlas 使用独立子目录，复用现有文件：

```text
<batch-output>/
  reports/summary.json
  manifest/names.json          # 仅合并 exact 项；没有则不存在
  <atlas签名>/
    reports/spine-image-match.json
    reports/spine-image-match.png
    manifest/names.json        # 仅 exact 项存在
```

汇总包含 archive、各项计数、exact_rate、每项状态及错误详情。合并映射只接受 `exact`，不合并 `selected`（批量没有人工选择）或 `needs_review`。不同 NPK 分别运行命令，绝不共享图片候选。

复用输出目录时，汇总和各 atlas 报告必须一致更新；没有 exact 时删除旧的合并 names.json，单个 atlas 未选择时沿用现有旧映射清理规则。异常不删除旧结果。

## 性能与错误处理

第一版按 atlas 顺序执行，保持实现简单和内存有界。每张图片在单次 atlas 分析后关闭，不同时保留所有 decoded 图片。真实批量先测量耗时；只有证明重复解码成为瓶颈时才增加跨 atlas 元数据缓存。

缺 atlas、缺清单或无效输入在调度开始前失败，不生成空成功汇总。单项错误与批次级输入错误分开处理。

## 测试

合成数据覆盖：

- exact、needs_review、unmatched、unsupported、skipped、error 的分类和计数；
- eligible/exact_rate 分母及 eligible 为零；
- 合并映射只含 exact，未选择时清理旧合并映射；
- 同签名不同 archive 不混选；
- 单 atlas 异常不中断后续项；
- 输入错误、CLI 退出码和文件路径安全。

真实验收分别运行五个包，必须满足 eligible 为 41/93/67/100/18、总计 319；记录实际 exact、needs_review、unmatched 和耗时。输出和映射继续被 gitignore。

## 完成标准

- 新命令与合成测试通过，全量测试无回归。
- 五个真实批量汇总均生成且分类计数吻合。
- 合并 names.json 中所有项目均来自对应 NPK 的 exact 结果。
- 不将近似候选、unsupported 或 skipped 写成自动匹配成功。
