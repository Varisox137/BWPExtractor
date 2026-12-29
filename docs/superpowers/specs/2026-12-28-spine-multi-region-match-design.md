# Spine 单页多区域联合匹配实验设计

日期：2026-12-28

## 目标

新增独立、只读的实验命令，对单页面、多区域 atlas 的候选 PNG 做整页联合评分，并输出报告与区域诊断图。不得修改现有单区域 `spine-match`、`spine-match-batch`、names、人工进度或原始资源。

真实数据中多区域配对有 1722 组，其中 1683 组含 `rotate: true`，因此旋转区域是首版必需能力。对全部 197504 个真实区域的只读检查确认：`rotate: true` 时交换打包宽高后，所有区域均位于页面范围内。

## 解析与坐标

- 新增独立解析器，读取 page、page size 和每个 region 的 `name/xy/size/orig/offset/rotate`。
- 首版只接受单页面、至少两个区域、旧式 `xy/size` 格式；多页面或缺少必要字段记为 unsupported，不影响其他 atlas。
- PIL 与 atlas 均按左上角坐标处理。未旋转区域的打包宽高为 `size`；旋转区域的打包宽高为 `(height, width)`。`orig/offset` 保留在报告中，但不参与页内区域定位。
- 只处理与 page size 完全相同且具有 alpha 通道可求值的候选图片。

## 联合评分

每张候选图只产生一个整页结果：

1. 将每个 atlas 区域裁出，求 alpha bbox。空区域记为 missing；正确裁切区域的局部 bbox 应覆盖整个打包矩形。
2. `region_error` 为所有区域局部 bbox 与 `(0, 0, packed_width, packed_height)` 四边绝对误差之和；`matched_regions` 为误差为零的区域数。
3. 将所有打包矩形的并集作为 expected mask。统计 expected mask 外的 alpha 总量 `outside_alpha` 及其占全图 alpha 总量的 `outside_ratio`。
4. 候选按 `(missing_regions, outside_alpha, region_error, -matched_regions, signature)` 排序。真实实验表明，错误整页插画可产生零 bbox 误差，而正确稀疏页面的区域外 alpha 通常更接近零，因此区域外内容优先于 bbox 误差。
5. `missing_regions == 0`、`region_error == 0` 且 `outside_alpha == 0` 为几何精确候选。只有唯一精确候选时报告 `exact`；有其他候选时报告 `needs_review`，否则 `unmatched`。

精确条件只表示 atlas 几何完全一致，不表示角色内容已由语义验证。实验不写 names，也不自动覆盖人工选择。

## 输出与界面

命令：

```bash
uv run python scripts/match_spine_multi.py EXTRACT_ROOT --output OUTPUT \
  --limit 20 --max-regions 20
```

- `--atlas SIGNATURE` 可重复指定；显式 atlas 不受 limit/max-regions 限制。
- 默认按报告原顺序选择最多 20 个、每个不超过 20 区域的多区域 atlas；`--max-regions 0` 取消区域数上限。
- 每个 atlas 输出 `reports/spine-multi-match.json` 和 `reports/spine-multi-match.png`；根目录输出 `reports/summary.json`。
- JSON 保留完整候选指标和区域几何；PNG 对前 12 名绘制 expected 区域框、签名、missing/error/outside 指标。
- 单项解析错误记为 error 并继续；单张候选图片异常记录到 `candidate_errors`，其余候选仍评分并生成报告，但该 atlas 状态为 error、selected 为空。unsupported 不进入 eligible。任何错误使脚本最终返回 1，但报告仍完整写出。

## 验证

- 合成 atlas/PNG 覆盖未旋转、旋转、trim/offset、尺寸不符、缺区域、区域外像素、唯一 exact、候选并列与错误隔离。
- 验证旋转区域使用交换后的打包尺寸，且实验不写 names。
- 运行聚焦和全量 pytest、`git diff --check`。
- 在真实数据上先跑默认 20 组，检查 exact/needs_review/unmatched、候选集中度和诊断图；再选取若干超过 20 区域的样本验证性能与有效性。真实结果只作为实验结论，不扩大自动接受范围。
