# BWPro 动画统一导出设计

日期：2026-12-30

## 目标

把五个 Spine 批次中所有人工 saved 与算法 exact 的可用动画统一导出为可直接播放的目录，并为后续 BWPro 引入提供稳定清单。

## ID 与映射事实

- 当前数字资源 ID 主要呈现“前三位式神 + 后两位资源类型”的结构；4–5 位的 `00` 多为式神卡，其他编号多为专属牌，6–7 位多为异画，另有少量 8–9 位扩展形式，不能简单截断强制归类。
- BWPro 使用自己的 `100xxx` 式神 ID 与八位卡牌 ID，和资源数字 ID 不是同一编号体系，必须由用户通过独立 `id-map.json` 确认。
- BWPro 当前只有通用出牌动画，没有专用觉醒 cut-in 播放入口。

## 来源与去重

- saved 来自各 atlas 的 `manifest/names.json` 与 `reports/review-progress.json`；exact 来自 batch 根 `manifest/names.json` 和单项 exact 报告。
- 仅接受页面名称为纯数字的资源，目录名保留前导零。
- 同一数字 ID 的多来源按 saved 优先、批次固定顺序取第一项，其他来源记录到 duplicates，不静默合并。

## 产物

```text
output/bwpro-animations/
  index.html
  animations.js
  id-map.json
  reports/export.json
  28105/
    animation.json
    cutin.webm
    field.webm
```

- `cutin.webm`：优先 `born_break`、`born`、其他 born_*，最后回退第一项；单次播放。
- `field.webm`：优先 `battlestand`、`idle1`，最后回退第一项；浏览器循环播放。
- 使用 ReviewSession 的规范化组包，复用预乘 alpha 修复与缓存。
- 统一 `fixed-view w=1024,h=1024,x=0,y=0,s=1`，不按帧改变视窗。清单保留 `source_rect=[0,0,1024,1024]`、`target=art_window` 和 `fit=cover`，供 BWPro 后续映射到实际布局。
- `animation.json` 记录 archive/atlas/skeleton/candidate/status、两个 track、loop、fps 和视窗。
- `animations.js` 内嵌数据，`index.html` 直接双击即可播放，不依赖 file:// fetch 或本地服务器。
- `id-map.json` 只生成缺失模板，不覆盖用户映射。

## 验证

- 合成测试覆盖 saved/exact 收集、非数字过滤、重复来源、track 选择、固定视窗导出参数、HTML/映射文件不覆盖。
- 真实 28105/25805 样本播放验证后，后台导出全部 saved+exact；报告 succeeded/failed/skipped/duplicates/errors。
- BWPro 侧实施计划写入 `D:/Programming/BWPro/docs/animation-integration-plan.md`，不修改 BWPro 代码。
