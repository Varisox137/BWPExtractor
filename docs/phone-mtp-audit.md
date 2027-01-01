# 手机 MTP 资源只读审计

审计日期：2027-01-01

## 只读访问方式

通过 Windows Shell COM 接口枚举 `REDMI K90 Ultra` 的 MTP 文件系统，没有向手机写入、删除或修改任何文件。仅从手机复制少量文件到电脑的 `E:/yysbwp_phone_audit/` 进行分析。

手机上的 `update.ini` 显示版本为 `1.0.365`，与现有 APK 样本版本一致。

## 动画 NPK 比较

以下文件从手机 `Documents/res/` 复制后，与 `E:/yysbwp_data/.../Documents/res/` 中的现有副本逐一计算 SHA-256：

- `spine.npk`
- `spine_hero1.npk`
- `spine_hero2.npk`
- `spine_hero3.npk`
- `scenerio.npk`

五个文件的 SHA-256 均完全相同，说明手机与现有副本没有版本差异。`spine_hero3.npk` 的大小为 419,814,428 字节，两个副本均包含 922 个条目，与既有审计一致。

## 视频资源清单

手机 `Documents/res/video/spine_fx/` 与 E 盘现有副本均包含 180 个文件，文件名集合完全一致。

`subpack_version.json` 另列出 246 个 `scene_preview` 视频条目，但这些不是当前 `spine_fx` 文件集合，不能用来证明现有动画解包不完整。该清单中没有发现当前缺少 `00` 立绘的那些 ID，因此也不能解决基础立绘缺失问题。

## 结论

没有可从手机额外恢复的新 NPK 或视频资源。当前缺少立绘、cut-in 和共享贴图匹配，仍需通过配对消歧、人工复核，以及确认原游戏是否本来就没有对应独立动画来处理。重新复制手机资源不会改变现有结果。

审计复制件保留在 `E:/yysbwp_phone_audit/`，仅用于验证，不需要再次复制整台手机。
