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
  orb/friends_battle_fire_partical_02/
    asset.json
    animation.webm
    sheet.png
    frames/00000.png ...
  turn_start/common_roundlight_hilai_1/
    asset.json
    animation.webm
    sheet.png
    frames/00.png ...
  reports/
    contact-sheet.png
    export.json
```

`index.json` 使用以下固定顶级类别：

- `invocations`
- `orb`
- `assault_boosts`
- `player_frames`
- `turn_start`
- `battle_themes`
- `cardbacks`

每条索引记录保留 `name`、`category`、`source_archive`、`source_entry`、`metadata_path`、`texture_references`、`frame_count`、`status` 和 `notes`。`status` 只允许 `indexed`、`exported`、`unresolved`、`unsupported`。未确认对应关系的条目必须为 `unresolved`，不能伪造原始路径。

每个 `asset.json` 记录原始名称、类别、帧率、是否循环、画布大小、帧数、每帧文件名与持续时间，以及源 archive/entry。`sheet.png` 是正式播放使用的 sprite sheet；对应元数据至少包含 `image`、`frame_width`、`frame_height`、`columns`、`frame_count`、`fps`、`loop` 和固定帧矩形。需要多页时显式记录页号和帧到页的映射。WebM 只用于人工预览，使用带 alpha 的 VP9 `yuva420p`，保留原始宽高比，不使用固定 2048 视窗拉伸 UI 素材。

## 命名约定

类别名、代码标识和资源目录以 BWPro `docs/terminology.md` 为准：鬼火使用 `orb`，出击加成使用 `assault_boosts`，回合开始播报使用视觉事件 `turn_start`，灵咒使用 `invocations`，牌手头像框归入 `player_frames`。原始资源名（如 `friends_battle_fire_partical_02`）仅作为来源标识保留，不用它反向创造 BWPro 术语。回合结束按钮在主题与布局元数据中使用 `end_turn`。卡背与动态卡背统一归入 `cardbacks`，与 BWPro GUI 的 `cardbacks/` 资源目录一致，并以 `animated: true/false` 区分动态与静态。

## 索引与分类

扫描现有 GUI、FX、scene 等输出中的 XML、plist 和 JSON，提取：

- TexturePacker frame 名称、纹理元数据、frame 数量及矩形；
- 粒子配置中的纹理引用和动画参数；
- 界面布局中的对局 UI 路径；
- 场景和材质配置中的背景、主题与纹理引用。

先按明确语义规则分类，例如 `friends_battle_fire` 归入 `orb`、`combat/bg_lingzhou` 归入 `invocations`、出击加成 UI 归入 `assault_boosts`、`touxiangkuang` 归入 `player_frames`、`common_roundlight` 归入 `turn_start`，`battle` 场景路径归入 `battle_themes`。无法可靠归类的条目留在 `unresolved`，不为了填满类别而模糊匹配。

纹理定位优先使用路径与哈希证据；证据不足时，可用 metadata 尺寸筛选候选，再经图像内容人工确认。两个首期样例已通过后一方式确定唯一纹理。尺寸相同但内容未确认的纹理只能列为 `unresolved` 候选，不能自动导出为正式资源。

## TexturePacker 导出

解析 plist 的 `frames` 与 `metadata`：

- `textureRect` 使用原始纹理坐标；`textureRotated=true` 时先交换裁剪宽高，再逆时针旋转 90°，还原后必须等于 `spriteSize`；
- `spriteOffset` 按未裁剪中心到裁剪中心的位移换算：left=(source_width-sprite_width)/2+offset_x，top=(source_height-sprite_height)/2-offset_y；
- 再按换算后的左上角与 `spriteSourceSize` 放回逻辑画布，RGBA 直接复制，不以 sprite 自身作为二次 alpha mask；
- 同一动画所有帧使用统一逻辑画布，不能逐帧按非透明 bbox 改变构图；
- 保留 alpha，不沿用式神动画的 unpremultiply、固定视窗或固定缩放参数。

帧率首期使用 24 fps，鬼火循环播放；回合光效默认单次播放。该默认值必须写入 `asset.json`，后续从代码或布局证据确认原帧率后再修订，不能宣称 24 fps 就是原版时序。

## 后续阶段

第二期沿用相同结构扩展到灵咒、出击加成、头像框、更多播报、对战主题，以及卡背和动态卡背。静态卡背输出 PNG 与来源元数据，动态卡背输出 sprite sheet、帧清单和预览 WebM；只有 confirmed 的动态关系才设置 `animated: true`。粒子 XML 与材质 JSON 先保存配置和纹理依赖；通用 NeoX 粒子渲染器单独设计，不用简单帧拼接冒充所有粒子效果。

关联文档 `docs/animation-cutin-export-requirements.md` 规定的既有 `bwpro-animations` field/cut-in 轨道补全和 sprite sheet 输出是独立后续工作，不以本期对局 UI 资源替代。本期复用其“WebM 仅供预览、sprite sheet 用于正式播放、固定帧矩形、未映射不启用”的兼容原则；代码轨道名使用 `cutin`。

第三期处理 `script.npk`：先实现 `hash_mode=2` 索引和 LZ4 block 解包，再分别研究 NXS 解密、Python opcode 与反编译。只有实际恢复出的代码或配置才用于 BWPro 参考。

## 验证

- 单元测试覆盖矩形裁剪、旋转、offset、统一画布、alpha 和索引状态。
- 两个样例的帧数分别为 9 和 plist 实际帧数；所有 PNG 均可解码，WebM 可完整解码且含 alpha。
- 联系表同时展示原始裁剪帧与逻辑画布，检查旋转、错位和拉伸。
- sprite sheet 的页号、列数、固定帧矩形与 `asset.json` 一致，正式播放不依赖 WebM 解码。
- `index.json` 七个固定类别齐全，所有未解析项都有来源和原因。
- 全量 `pytest` 与 `git diff --check` 通过。
