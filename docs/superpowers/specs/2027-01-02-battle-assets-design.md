# 对局资源索引与首批动画导出设计

## 目标

利用现有 NPK 解包结果中的 plist、粒子 XML、界面布局和 JSON，建立对局资源分类索引，并完整交付两个可由 BWPro 复用的透明动画样例：

- `friends_battle_fire_partical_02`：9 帧鬼火粒子；
- `common_roundlight_hilai_1`：回合光效序列帧。

首期不重跑全量 NPK 解包，不修改原始 `animation-*` 输出，不直接修改 BWPro。

## 已确认输入

- `Documents_res_gui_20261104_125208/raw/gui.npk/1b3bd23c.text` 包含鬼火动画的 9 个 TexturePacker frame、裁剪矩形、旋转、offset 和 1024×512 元数据；对应纹理为同目录 `f353c292.png`，尺寸与 9 个火焰帧内容均已复核。
- `Documents_res_gui_20261104_125208/raw/gui.npk/84a83a27.text` 包含回合光效序列帧；对应纹理为同目录 `9af0d477.png`，486×448，与 plist 尺寸和圆环序列一致。
- `gui/ui/combat/bg_lingzhou.png`、`bg_buff_slice.png` 等条目证明灵咒和出击 UI 有元数据入口。
- GUI 中还存在头像框、回合按钮和主题相关条目，但原始路径哈希与 NPK 条目签名之间仍需通过索引和文件内容继续对应，不能仅按文件名猜测磁盘路径。

## 产物

在 `output/battle-assets/` 新建独立产物区：

```text
battle-assets/
  index.json
  ghost-fire/friends_battle_fire_partical_02/
    asset.json
    animation.webm
    frames/00000.png ...
  round-announcement/common_roundlight_hilai_1/
    asset.json
    animation.webm
    frames/00.png ...
  reports/
    contact-sheet.png
    export.json
```

`index.json` 使用以下固定顶级类别：

- `invocations`
- `ghost_fire`
- `combat_buffs`
- `player_frames`
- `round_announcements`
- `battle_themes`

每条索引记录保留 `name`、`category`、`source_archive`、`source_entry`、`metadata_path`、`texture_references`、`frame_count`、`status` 和 `notes`。`status` 只允许 `indexed`、`exported`、`unresolved`、`unsupported`。未确认对应关系的条目必须为 `unresolved`，不能伪造原始路径。

每个 `asset.json` 记录原始名称、类别、帧率、是否循环、画布大小、帧数、每帧文件名与持续时间，以及源 archive/entry。WebM 使用带 alpha 的 VP9 `yuva420p`，保留原始宽高比，不使用固定 2048 视窗拉伸 UI 素材。

## 索引与分类

扫描现有 GUI、FX、scene 等输出中的 XML、plist 和 JSON，提取：

- TexturePacker frame 名称、纹理元数据、frame 数量及矩形；
- 粒子配置中的纹理引用和动画参数；
- 界面布局中的对局 UI 路径；
- 场景和材质配置中的背景、主题与纹理引用。

先按明确语义规则分类，例如 `friends_battle_fire`、`combat/bg_lingzhou`、`touxiangkuang`、`common_roundlight`、`battle` 场景路径。无法可靠归类的条目留在 `unresolved`，不为了填满类别而模糊匹配。

纹理定位优先使用路径与哈希证据；证据不足时，可用 metadata 尺寸筛选候选，再经图像内容人工确认。两个首期样例已通过后一方式确定唯一纹理。尺寸相同但内容未确认的纹理只能列为 `unresolved` 候选，不能自动导出为正式资源。

## TexturePacker 导出

解析 plist 的 `frames` 与 `metadata`：

- `textureRect` 使用原始纹理坐标，支持 `textureRotated`；
- 每帧先按矩形裁剪，旋转帧转回未旋转方向；
- 再按 `spriteOffset`、`spriteSize` 与 `spriteSourceSize` 放回逻辑画布；
- 同一动画所有帧使用统一逻辑画布，不能逐帧按非透明 bbox 改变构图；
- 保留 alpha，不沿用式神动画的 unpremultiply、固定视窗或固定缩放参数。

帧率首期使用 24 fps，鬼火循环播放；回合光效默认单次播放。该默认值必须写入 `asset.json`，后续从代码或布局证据确认原帧率后再修订，不能宣称 24 fps 就是原版时序。

## 后续阶段

第二期沿用相同结构扩展到灵咒、出击加成、头像框、更多播报和对战主题。粒子 XML 与材质 JSON 先保存配置和纹理依赖；通用 NeoX 粒子渲染器单独设计，不用简单帧拼接冒充所有粒子效果。

第三期处理 `script.npk`：先实现 `hash_mode=2` 索引和 LZ4 block 解包，再分别研究 NXS 解密、Python opcode 与反编译。只有实际恢复出的代码或配置才用于 BWPro 参考。

## 验证

- 单元测试覆盖矩形裁剪、旋转、offset、统一画布、alpha 和索引状态。
- 两个样例的帧数分别为 9 和 plist 实际帧数；所有 PNG 均可解码，WebM 可完整解码且含 alpha。
- 联系表同时展示原始裁剪帧与逻辑画布，检查旋转、错位和拉伸。
- `index.json` 六个固定类别齐全，所有未解析项都有来源和原因。
- 全量 `pytest` 与 `git diff --check` 通过。
