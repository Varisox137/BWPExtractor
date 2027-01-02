# BWP Extractor

## 安全与权利声明

本项目与网易及《阴阳师：百闻牌》官方无关，也未获得其背书。游戏资源、APK 和相关素材的权利归原权利人所有。本工具仅限学习、研究和个人备份；用户须合法取得文件，并遵守适用法律、用户协议和授权范围，不得用于侵犯版权或作弊。

工具只静态读取用户指定的本地 NPK、目录或 APK，不执行包内脚本，不注入或修改游戏进程，不重打包客户端，也永不修改输入文件。所有输出路径都会清理，禁止绝对路径和 `..` 穿越，写入范围仅限指定输出目录。仓库不提交 APK、NPK、名称映射或提取成品；`samples/` 与 `output/` 均被版本控制忽略。

当前版本不发起网络请求。未来下载器也必须由用户显式触发，并在下载前展示来源、大小和目标位置；提取、检查和增量更新不会隐式联网。

## 安装

要求 Python 3.12 或更高版本，以及 [uv](https://docs.astral.sh/uv/)：

```bash
uv sync
```

PNG、DDS 以及 ETC1 RGB、ETC2 RGB、ETC2/EAC RGBA 这三类 KTX1 可直接处理，不支持其他 ETC 变体。其余 KTX1/KTX2 纹理需要安装 KTX-Software，并确保 `ktx`（或 `ktx.exe`）和 `ktx2ktx2`（或 `ktx2ktx2.exe`）位于 `PATH`；缺少工具或转换失败会写入报告并产生非零退出码。

FFmpeg 由 uv 依赖 `imageio-ffmpeg` 提供，不需要单独安装；也可用 `--ffmpeg` 指定其他可执行文件。

## 使用

先检查输入，再提取到独立目录：

```bash
uv run bwp-extractor inspect path/to/game.apk --platform android
uv run bwp-extractor extract path/to/game.apk --platform android --output output/apk
```

`inspect` 输出条目、状态、类型和包级错误的 JSON 摘要。`extract` 也接受单个 NPK 或包含 NPK 的目录；桌面文件不需要额外平台参数：

```bash
uv run bwp-extractor extract path/to/sticker.npk --output output/desktop-sticker
uv run bwp-extractor extract path/to/spine_hero1.npk --output output/spine_hero1
```

`media` 递归处理目录中的 USM，也可处理单个文件：

```bash
uv run bwp-extractor media E:/yysbwp_data/com.netease.yysbwp/files/netease/g97 --output output/media
```

`.h264.usm` 输出 MP4，`.vp9.usm` 输出 WebM。转换只选择首个视频流并以 `-c copy` 原样复制，不重编码；VP9 通过 bitstream filter 拆分混合 superframe 后封装，音频和其他视频流不进入成品。`vo9` 等其他编码标记记为 `unsupported`。

完整批处理会逐包提取 NPK，随后转换 USM：

```bash
uv run python scripts/extract_all.py E:/yysbwp_data/com.netease.yysbwp/files/netease/g97 \
  --output output/full --cleanup-duplicates
```

所有 NPK 和媒体的 `animation-*` 输出目录都带 `_YYYYMMDD_HHMMSS` 开始时刻；其他 NPK 使用来源相对路径下划线连接并追加同一时刻。没有 `converted/` 的目录改为点开头。`batch-summary.json` 记录来源、最终目录、退出状态、开始时刻、已删除副本及清理错误。`--cleanup-duplicates` 只在新提取已有有效报告、旧新来源 SHA-256 相同且 `raw/`、`converted/` 文件集合相同才删除旧目录；缺清单、包级错误、文件不一致或删除失败都会保留旧目录并继续后续任务。

本轮已在主输出中删除五组核实重复的旧路径+时间目录（spine、spine_hero1/2/3、scenerio），来源 SHA-256 与文件集合均与新 animation 输出一致；其他旧目录未动，也未重复执行完整 52 包工作流。

对局资源样例使用以下单行命令导出：

```bash
uv run python scripts/export_battle_assets.py --gui-root output/Documents_res_gui_20261104_125208 --output output/battle-assets
```

七类资源术语为 `invocations`（灵咒）、`orb`（鬼火）、`assault_boosts`（出击增益）、`player_frames`（牌手头像框）、`turn_start`（回合开始）、`battle_themes`（对局主题）和 `cardbacks`（卡背）。每项的 sprite sheet（`sheet.png`）及 `asset.json` 是正式播放格式，`preview.webm` 仅供预览并使用 VP9 CRF 0 编码；`reports/contact-sheet.png` 汇总全部逻辑帧。可选 `--fps` 默认值为 24，该默认值尚不代表原版时序。

可用 `--names names.json` 提供名称映射。文件为 JSON 对象，键是 8 位十六进制条目签名，值是相对资源路径，例如：

```json
{"0123abcd": "ui/example.png"}
```

名称解析优先使用显式映射和从已解码文本发现的候选路径。未命中项保留稳定的哈希文件名，`name_status` 标为 `unresolved`，不伪造名称，也不视为提取失败。存在基础包和补丁包时，可按从低到高优先级重复传入 `--patch 包相对路径`；重复与冲突会记录在报告中。

`spine-match` 在现有 extract 输出中按几何信息筛选单区域贴图：

```bash
uv run bwp-extractor spine-match output/animation-spine-hero1_20261222_041656 \
  --atlas 001bc587 --output output/spine-match
uv run bwp-extractor spine-match output/animation-spine-hero1_20261222_041656 \
  --atlas 001bc587 --output output/spine-match --select d41f1db8
```

第一版仅支持单页面、单区域、未旋转、`size == orig` 且 offset 为零的 atlas。只有唯一 alpha bbox 与 atlas `xy/size` 完全相等的候选才自动生成 `manifest/names.json`；近似匹配仅生成 `reports/spine-image-match.json` 和前 12 项缩略图 `reports/spine-image-match.png`。缩略图顶部统一显示一次 archive（如 `spine_hero1.npk`），候选标签仅显示签名；JSON 候选另含 `directory` 字段，便于程序追踪 hero1/2/3 的贴图来源。`--select` 表示人工确认，不改变算法证据；随后将该 names.json 传给 `extract --names` 并检查动画清单，必要时用 SpineViewer 验证实际渲染。

`spine-match-batch` 对同一 NPK 中所有唯一配对 atlas 进行批量筛选：

```bash
uv run bwp-extractor spine-match-batch output/animation-spine-hero1_20261222_041656 \
  --output output/spine-batch-hero1
```

每个 atlas 在独立子目录生成报告，`reports/summary.json` 汇总 `exact / needs_review / unmatched / unsupported / skipped / error`。`eligible = exact + needs_review + unmatched`，`exact_rate = exact / eligible`，因此 skipped 和几何 unsupported 不会进入命中率分母。合并 `manifest/names.json` 只包含 exact 项；批量存在 error 时保留旧合并映射，无错误且无 exact 时才移除它。单项 error 不中断后续 atlas，但使命令返回 1。批量结果仍是候选与映射，不是完整动画；完整动画仍需 extract 和 SpineViewer 验证。

`match_spine_multi.py` 是独立的单页多区域联合匹配实验，不修改上述单区域报告或任何 names：

```bash
uv run python scripts/match_spine_multi.py output/animation-spine_20261222_134859 \
  --output output/spine-multi-match-spine --limit 20 --max-regions 20
```

单区域与多区域 atlas 都可使用多匹配评分器。默认最多处理 20 个、每个不超过 20 区域的 atlas；`--max-regions 0` 取消区域上限，重复传入 `--atlas SIGNATURE` 可指定 atlas 并绕过这两个限制。候选按 `missing_regions → outside_alpha → region_error` 排序，分别表示空区域数、atlas 区域外 alpha 总量和区域 bbox 误差。`rotate: true` 使用交换后的打包宽高。每项输出完整 JSON 和 top12 区域框诊断图；只有唯一 `missing=0、region_error=0、outside_alpha=0` 的候选才报告 `exact`，否则保留 `needs_review/unmatched`。单张坏图进入 `candidate_errors`，其余候选继续处理，但该 atlas 不自动选择且命令返回 1。几何 exact 仍不等于语义正确。

数字动画复核先通过以下命令将历史批次合并到五个统一主批次；正式复核与导出只读取 `all-numeric-{main,hero1,hero2,hero3,scenerio}` 及对应的 `all-numeric-{main,hero1,hero2,hero3}-alt`，旧批次仅作历史备份：

```bash
uv run python scripts/merge_review_batches.py --output-root output
```

复核 GUI 保留全部候选，缩略图只在视口附近加载并缓存，滚动时自动继续加载，避免 saved 较多时重复解码全部大图。

`export_bwpro_animations.py` 将上述统一批次中所有人工 `saved` 和算法 `exact` 的数字动画统一导出为 WebM、分页 sprite sheet 与浏览器索引：

```bash
uv run python scripts/export_bwpro_animations.py --output-root output --output output/bwpro-animations --viewer .tools/SpineViewer/SpineViewerCLI.exe
```

每项包含 `animation.json` 和 field 轨道的 `field.webm`、`field.png`；存在适用的 cut-in 候选时追加 `cutin.webm`、`cutin.png`。sprite sheet 每页最多 16 帧、每行 4 列，第二页起依次命名为 `field-02.png`、`field-03.png` 或 `cutin-02.png`、`cutin-03.png`；`animation.json` 的 `tracks.field` 和 `tracks.cutin` 显式记录页面、帧号、固定 `rect`、帧率和循环方式。sprite sheet 及其帧元数据是 BWPro 的正式播放格式，WebM 用于浏览器预览。

每个轨道只通过 SpineViewerCLI `Custom` 渲染一次 WebM，不再直接调用 Spine `Frames`。生成 sheet 时使用项目 `get_ffmpeg_exe()` 定位 ffmpeg，以 `-c:v libvpx-vp9` 将对应 WebM 解码为 `%06d.png` 序列，再按 30 fps 和自然帧序写出 sprite sheet 与帧元数据。

field 优先使用 `battlestand/idle1`；`battlestand/idle1/deck_idle/idle` 循环播放，`born` 等其他轨道单次播放，旧 loop 元数据会迁移且无需重编码。cut-in 优先依次选择 `born_break`、`born`、其他 `born_*`，born 系列允许与 field 回退共用同一真实轨道；只有回退到普通轨道时才排除已选 field，并选择首个非循环轨道，因此 `battlestand/idle1/deck_idle/idle` 不得作为 cut-in。cut-in 始终以 `loop: false` 单次播放。没有适用候选时保留 field，不生成 cut-in 文件；清单以 `cutin_status: missing_cutin` 明确标记。未映射或资源缺失时，播放端应回退静态卡图。

导出使用固定 `2048×2048`、`s=2` 视窗（保持 1024 基准构图并提高像素密度）、带透明背景的 VP9 Profile 0 `yuva420p` 和 `CRF 4`，兼顾画面细节与系统播放器兼容性。清单使用 `schema_version: 2`。全局包含 `animations.json`、`animations.js`、`index.html`、`id-map.json` 与 `reports/export.json`。`index.html` 可直接双击播放，不依赖本地服务器。已有完整产物会跳过，`--force` 可重导，`--atlas`、`--limit` 可缩小范围。

`id-map.json` 为每项保留 field、card_art 和 cut-in 映射，缺省 cut-in 项为 `{"kind": "card", "id": null}`；重复导出不会覆盖已有人工映射。原版数字 ID 与 BWPro 的式神/觉醒卡牌 ID 必须人工确认，未知关系保持 `null`，未确认时不自动启用动画。

`dedup_output.py` 对已有输出按 SHA-256 去重，默认根目录为 `output`，也可显式指定：

```bash
uv run python scripts/dedup_output.py output
```

仅扫描 `animation-*`、`spine-batch-*`、`spine-verify-*` 中的普通文件，不跟随符号链接。相同内容通过同卷硬链接共享 inode，路径、目录结构和清单均保留；替换前复核 canonical 与目标内容，替换后验证内容及设备号/inode，失败时恢复原目标并继续其他项。统计与单项错误写入 `reports/dedup.json`，存在错误时命令返回 1；第二次运行应没有新增 relink 或节省空间。

`review_spine.py` 提供 Tkinter 候选复核界面：

```bash
uv run python scripts/review_spine.py output/spine-batch-hero1 \
  --resources output/animation-spine-hero1_20261222_041656
```

多区域实验输出也可直接复核，例如：

```bash
uv run python scripts/review_spine.py output/spine-multi-match-spine \
  --resources output/animation-spine_20261222_134859
```

程序按单项报告自动识别单区域或多区域格式。多区域候选显示 `missing/matched/region_error/outside`，单区域仍显示 `score/bbox/position_error/size_error`。两种格式都默认高亮 top1，但只有明确保存才记录人工选择，不会把第一名自动记为 selected 或 probable。默认 `needs_review` 只列尚未人工确认的条目，并在 atlas 条目和候选图片两个层面排除同一 NPK 的所有 `spine-batch-*` 与 `spine-multi-match-*` 中已人工 `saved` 的记录；其他 NPK 的 saved 和算法 exact 不参与排除。已保存项移入下拉框的 `saved`，并在其中恢复当时选择的候选，算法状态本身不改写。`misc` 用于暂时不重要的条目，不参与 needs_review 和统一导出。

Spine 组包默认仅对高置信度预乘 alpha PNG 解除预乘，但会对所有 RGBA 图片做 3 像素 RGB 颜色扩散后预览或播放，减少人体小部件的灰黑晕边；颜色扩散阶段不改 alpha 或非零 alpha 像素的 RGB。规范化使用 Pillow C 运算，2048×2048 图片首次处理约 2 秒，之后复用缓存。派生图按源 SHA-256 缓存到 `normalized/spine/<archive>/`，原始 raw、converted 和 manifest 不变；`--no-unpremultiply` 可关闭该处理。检测要求足够多的半透明像素、至少 16 种 alpha、至少 99% 满足 `max(RGB)<=alpha`、至少 1% 接近饱和比例、RGB/alpha 中位数不超过 0.9，且全透明像素至少 99% 为黑色，避免把暗色直通图误判为预乘。

可用 `--spine-viewer` 指定 SpineViewerCLI，`--spine-viewer-gui` 指定 SpineViewer GUI（默认为 CLI 同目录的 `SpineViewer.exe`）。左侧 atlas 按解析出的 `page` 文件名自然排序，忽略大小写，数字按数值比较，同名再按 atlas 保证稳定顺序。候选区通过垂直滚动条访问全部候选，不再截断为前 12 项。`←/→` 切换 atlas，`↑/↓` 在全部可见候选中移动，`Enter` 保存当前选择，`Ctrl+S` 保存并跳到下一未复核组，`Space` 生成首帧预览，`P` 或顶部“播放当前候选”按钮用 SpineViewer GUI 播放当前候选，`F` 循环状态过滤。搜索框和过滤器获得焦点时，普通文本与方向键输入不触发全局快捷键。

播放会自动完成当前候选组包并非阻塞启动 SpineViewer，不写 names、不改 selected、不跳组，也不关闭首帧预览；状态栏只表示已发起加载请求。重复播放会在 SpineViewer 中加载并选中新模型，旧模型由查看器自身管理；SpineViewer 的快速预览模式会忽略外部添加，使用该功能时应切回普通模式。人工保存写当前 atlas 的 `<atlas>/manifest/names.json`，并在 `reports/review-progress.json` 记为 `selected`；batch 根 `manifest/names.json` 始终保留算法 `exact` 映射，人工保存不会修改它，也不能对 `exact` 项执行。算法 `exact` 表示唯一精确几何匹配，人工 `selected` 表示用户明确确认；预览或播放成功不会自动记为 `selected`。共享页名按稳定顺序消歧，预览标签在重启后保持稳定；重启默认进入首个未复核项，`saved` 中恢复当时选择的候选。

`verify_spine_batch.py` 对批量 exact 做自动验收：

```bash
uv run python scripts/verify_spine_batch.py output/spine-batch-hero1 \
  --npk E:/yysbwp_data/com.netease.yysbwp/files/netease/g97/Documents/res/spine_hero1.npk \
  --output output/spine-verify-hero1
```

脚本先执行不带合并 names 的 extract，再按 atlas 的报告和 `recovered_label()` 独立组包，检查 complete 后调用 SpineViewer 查询并导出首帧。每项输出 `frames/<atlas>.png`、`reports/verify.json` 和 `reports/contact-sheet.png`，并标记共享 exact 与高频第一候选。`exported` 只表示结构和导出成功，不等于内容正确；人工查看联系表后才能更新 `visual_status`。默认拒绝覆盖已有输出，`--reuse` 可复用，导出使用独立临时文件避免旧帧误判。若 extract 仅因已知 `a02fb7d2` corrupt 返回 1，会继续验收并记录 warning；其他错误不豁免。

## 输出

```text
<输出目录>/
  raw/                   # 解码并校验后的原始资源，保留完整容器与 mipmap
  converted/             # 第 0 层纹理转换出的 PNG；原 PNG 不二次编码
  converted/video/       # 从 USM 原样复制的 MP4/WebM 视频流
  curated/               # 已解析名称的 cards/ui/other 成品视图
  manifest/entries.jsonl # 每条资源的来源、类型、哈希、输出路径、命名与错误
  manifest/media.jsonl   # media 的来源、编码、状态、SHA-256、输出与错误
  manifest/animations.jsonl # 统一视频与 Spine 动画清单
  reports/run.json       # extract 状态、包错误、Spine 配对、缺失引用与重复项
  reports/media.json     # media 状态汇总
```

`animations.jsonl` 每行包含 `schema_version`、`id`、`type`、`status`、`files`、`source`、`evidence` 和 `missing`。`files` 只列实际写入且位于输出根目录内的文件；失败或缺图条目的状态不会写成 `complete`。

`curated/` 优先使用硬链接，不可用时复制。Spine atlas、skel/json 与引用图片按同组组织；缺失引用保留已得文件并写入 `spine_issues`。未解析名称的 atlas/skeleton 只有在完整子图名提供唯一一致证据时才配对；歧义、冲突、未匹配或重复认领均不猜测骨骼。贴图只接受已解析的精确路径或唯一 basename 关联，缺 skeleton 或任一页面时动画为 `incomplete`。

`extract` 对相同输入重复执行时，只有来源身份、缓存键和已有输出哈希均通过校验才会跳过，已验证资源不会被改写。来源、名称映射、补丁顺序或转换器变化会使相关缓存失效；损坏或被篡改的输出会重新生成。

## 错误与退出码

成功且无包级问题时退出码为 0。存在 `unsupported`、`corrupt`、`conversion_failed` 或加密/未知包等 `archive_issues` 时，批量处理会尽量保留其他有效结果，但最终退出码为 1，详情见 `manifest/entries.jsonl` 和 `reports/run.json`。不要把部分失败目录当作完整提取结果。

当前不支持加密资源、未见的 NPK 变体、iOS、3D 或音频转换；这些限制不会被静默跳过。本工具只生成资源与清单，不实现 BWPro 播放端，也不修改 BWPro。

## 真实验收与已接受限制

在当前官方手机资源上，`texture_card1` 的 2739/2739 张纹理均转换成功且图片可读取。媒体目录共验收 253 个 USM：252 个为 `complete`，其中 126 个 MP4、126 个 WebM；仅 `res/video/battle/open_pack.low.vo9.usm` 为 `unsupported`，因此 media 命令按预期返回 1。代表 MP4 与 WebM 均通过 FFmpeg 二次完整读取并返回 0；WebM 样本仍报告非单调 DTS 诊断，播放端兼容性需另行验证。

`spine_hero1` 的 760/760 项与 `spine_hero2` 的 1107/1107 项均成功。`spine_hero3` 为 921 项成功、1 项失败：签名 `a02fb7d2` 的 1495 字节条目使用未确认的编码，手机与桌面包中的字节完全一致，继续保留失败报告，不生成伪成品，因此第三条 extract 命令按预期返回 1。

三个包的唯一 atlas/skeleton 配对分别为 214、363、277，总计 854，且无重复 skeleton 认领；另有 67 个歧义组。921 条恢复动画清单全部为 `incomplete`，因为缺少可靠页面贴图关联。854 是唯一配对数，不是完整动画数。`spine.npk` 的 3812 项全部成功，948 个唯一配对；`scenerio.npk` 的 1575 项全部成功，239 个唯一配对。上述未匹配贴图的条目均保持 `incomplete` 和 `unresolved`。

小规模贴图实验中，`17709` 的首选候选 `d41f1db8` 得分 5，次优为 34。人工确认后生成的资源组包含 atlas、skel 和 PNG，动画清单为 `complete`；SpineViewer 查询到 `born` 动画（1.1 秒），实际 PNG 导出和贴图检查通过。复核 GUI 的真实保存、重启恢复与 `17709` 的 `born` 预览也已验收。这证明一个完整 Spine 样本已恢复，但不代表其他近似候选可以自动接受。

真实输出首轮去重验收为 31461 files、11301 unique_hashes、15710 relinked_files、9635022230 reclaimable_bytes，`errors=[]`；第二轮 `relinked_files=0`、`reclaimable_bytes=0`、`errors=[]`，确认硬链接去重幂等。

单区域批量复扫共覆盖 319 个 eligible atlas：hero1 为 41（exact 2）、hero2 为 93（exact 5）、hero3 为 67（exact 19）、spine 为 100（exact 22）、scenerio 为 18（exact 3）。合计 exact 51，整体 exact_rate 约 15.99%，五包 error 均为 0；对应耗时约为 100、222、209、339、201 秒。exact 只表示唯一精确几何匹配，不等于完整可播放动画，仍需 extract 和 SpineViewer 验证。

自动验收已对全部 51 个 exact 完成 extract、独立消歧组包、SpineViewer 查询和首帧导出，五包 `error` 均为 0，动画清单 ID 唯一且来源三元组匹配。`18909` 已由用户手动播放确认；其余 exported 项默认仍为 `needs_visual_review`，不把自动导出数量当作人工验证通过数量。hero3 的已知 `a02fb7d2` corrupt 已单独记录 warning，其他错误不豁免。

多区域联合匹配实验已在 `spine.npk` 的 20 组不超过 20 区域 atlas 上复跑：约 65 秒，`exact=0`、`needs_review=20`、`error=0`；每组第一名的 `outside_ratio` 均不超过 0.024%，严格零误差条件没有产生自动接受。另对 112 区域且含旋转区域的 `0105e8f0` 实验约 4 秒，第一名 `outside_ratio≈0.012%`，第二名约 55.69%。这些结果说明排序有明显区分度，但第一名尚未全部经过人工内容确认，不能视作已验证正确或升级为 exact。

其他真实包没有可用的可靠名称映射，相关条目均保持 `unresolved`。用户已接受未知编码与语义分组限制作为当前交付边界；后续取得可靠映射时可再增强名称解析和分组。

## 测试

```bash
uv run pytest -q
```

自动化测试只使用合成数据，不包含版权游戏素材。
