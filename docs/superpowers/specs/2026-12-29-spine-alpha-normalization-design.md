# Spine 预乘 Alpha 规范化设计

日期：2026-12-29

## 根因与证据

hero2 `28105` 的 ASTC RGBA 贴图中，99.84% 半透明像素满足 `max(RGB) <= alpha`，透明像素 RGB 几乎全为 0。解除预乘后，脸部小部件的灰黑晕边在局部对照中明显消失，而深色线条保留。查看器 `--force-premul/--pma/--force-mipmap` 单独使用不能充分修复。

## 目标

在 Spine 复核组包前，自动把高置信度预乘 RGBA PNG 转成直通 alpha，供首帧预览、SpineViewer 播放和 curated 组包使用。原始 raw、converted、manifest 和匹配置信度不变。

## 识别与转换

- 至少 32 个半透明像素和 16 种半透明 alpha，否则不自动处理。
- `max(RGB) <= alpha` 的半透明像素比例至少 99%。
- 至少 1% 半透明像素满足 `max(RGB)/alpha >= 0.95`，排除均匀暗色直通图，同时覆盖饱和边缘稀少的预乘贴图。
- 半透明像素 `max(RGB)/alpha` 的中位数不超过 0.9，避免把本身较暗的直通图误判为预乘。
- 若存在全透明像素，至少 99% 必须为黑色 RGB=0。
- 仅对符合上述条件的图片解除预乘：`RGB' = round(RGB * 255 / alpha)`，每通道截断到 255，alpha 不变；全透明像素保持 RGBA=0。
- 所有 RGBA 图片都执行透明 RGB 扩散，包括未触发预乘解除的直通图；不因此改变直通图的可见颜色解释。无实际内容变化时不写缓存并返回原路径。

## 缓存与边界

- 按源文件 SHA-256 在批次 `normalized/spine/<archive>/<sha256>.png` 缓存；源内容变化产生新路径，不覆盖旧语义。
- 使用 OutputStore 原子写入；缓存只含派生 PNG，不写名称映射或人工进度。缓存读取先验证 PNG，损坏时自动重建。源哈希和解码使用同一字节快照。
- 比例统计使用紧凑直方图，像素转换使用 bytearray，避免全尺寸 Python float/元组列表造成高内存峰值。
- ReviewSession 默认开启，`review_spine.py --no-unpremultiply` 可关闭。
- 本批只接入复核/预览/播放，不全局重写 TextureConverter，不自动处理其他 UI 或原始资源。

## 验证

- 合成预乘、直通、暗色直通、像素数量不足和缓存复用测试。
- 验证 ReviewSession 组包使用规范化 PNG，关闭选项时使用原图。
- 对真实 `28105` 重新导出并检查脸部小区域；确认原 converted SHA-256 不变。
- 检查其他资源包样本，运行全量测试和代码审查。
