# BWPro 原版动效资源提取改进设计

日期：2026-12-22

## 1. 目标与范围

参考[《【百闻牌】获得形态动画的方法以及简易动态壁纸的实现》](https://www.bilibili.com/opus/1149874616201642002)，在现有 NPK、zlib、KTX 和静态图片流水线之上增加两条能力：

1. 将游戏目录中的 USM 视频无损转封装为 BWPro 更容易消费的 MP4/WebM。
2. 在 NPK 内部路径无法恢复时，根据 atlas 子图名与 skeleton 中的完整字符串证据保守配对，并输出包含完整性和证据的 Spine/BWPro 动画清单。

本轮只修改 BWPExtractor，不修改 BWPro 播放端。目标是形成稳定、可验证的资源交付契约，为下一阶段在 BWPro 接入视频播放和 Spine 运行时提供输入；不声称本轮已经让 BWPro 界面播放 Spine。

不采用文章中的 TrID、PVRTexTool 或 NeoXtractor 作为核心依赖，因为现有项目已经覆盖相应 NPK 解码和纹理转换。Wwise 的 WEM/BNK 音频仍不在本轮范围；文章也明确表示未成功提取。FX、桌布和 NeoX 原生特效不因本设计而宣称可还原。

## 2. 已确认的真实样本事实

- 输入根目录为 `E:/yysbwp_data/com.netease.yysbwp/files/netease/g97/`。
- USM 共 253 个：126 个 `.h264.usm`、126 个 `.vp9.usm`、1 个 `.low.vo9.usm`。前两类自动处理，`vo9` 不靠改名猜测，报告为不支持。
- `Documents/res/video/spine_fx/` 含 90 个 H.264 文件，可直接作为后续异画动效候选。
- `spine_hero1/2/3` 分别有 253、369、299 个 atlas。使用长度前缀的完整子图字符串匹配后，分别有 214、363、277 个 atlas 能唯一配对 skeleton，共 854/921（92.7%），且唯一配对之间没有 skeleton 冲突。
- 其余 atlas 为歧义或无匹配，必须保留未解决状态。
- atlas 中的页面文件名不能推出 NPK 图片条目的 Murmur 签名。atlas 与 skeleton 配对不等于贴图已关联；没有可靠名称映射时，不完整组不得标为完整动画。
- BWPro 已有 timeline、并行组和视觉事件队列，但目前消费静态 PNG，没有 Spine 或视频运行时。
- 本机 PATH 中没有 FFmpeg。

## 3. 方案选择

采用“USM 无损转换 + 保守 Spine 配对 + 统一动画清单”的双轨方案。

不采用以下路径：

- 只做 USM：实现较小，但无法推进普通形态 Spine 资源恢复。
- 本轮同时修改 BWPro 并接入 Spine 运行时：贴图关联仍有缺口，且会同时扩大两个仓库的修改和验收范围。
- 对所有共享子图名做最高分猜测：会把歧义资源伪装成可靠动画，违反现有“未命中保持 unresolved”的安全边界。

## 4. USM 媒体子命令

新增：

```text
uv run bwp-extractor media INPUT --output DIR [--ffmpeg PATH]
```

`INPUT` 可以是单个 USM 或包含 USM 的目录；目录递归枚举，按相对路径稳定排序。默认使用 `imageio-ffmpeg` 提供的 FFmpeg 可执行文件，`--ffmpeg` 允许显式覆盖。项目通过 uv 增加 `imageio-ffmpeg` 依赖，不要求用户另装 Python 包或把 FFmpeg 放入 PATH。

处理规则：

- `.h264.usm` 输出为去掉编解码器标签的 `.mp4`，例如 `2080601.h264.usm` → `2080601.mp4`。
- `.vp9.usm` 同样去掉标签并输出 `.webm`。
- 其他 USM 文件名变体标为 `unsupported`，不生成输出。
- 使用文章所述的无重编码方式：`ffmpeg -i INPUT -c copy OUTPUT`。所有参数以数组传递，不经过 shell。
- 输出位于 `converted/video/<来源相对目录>/`，保留目录区分同名文件；输入永不修改。
- 每个文件先写同目录临时文件，FFmpeg 返回成功后再检查输出非空和容器魔数，并再次用 FFmpeg 读取全部流验证可解复用，最后原子替换正式输出。
- 单文件失败不中断其他文件，但最终退出码为 1。临时失败文件删除，既有已验证输出不被失败的新结果覆盖。

缓存身份包含来源 SHA-256、相对路径、转换器版本、FFmpeg 路径和版本。只有已有输出身份及内容哈希都通过校验时才跳过。

## 5. Spine 配对与资源组

新增独立的 `SpineRecovery` 组件，与现有 `NameResolver` 和 `build_spine_bundle` 协作，不把启发式配对伪造成原始路径恢复。

### 5.1 atlas 解析

解析页面引用和结构化子图名。子图名取自 atlas 区域头，而不是从任意文本中抓取单词；页面路径继续经过现有路径安全检查。

### 5.2 skeleton 候选与证据

- 对 binary 条目检查 Spine 二进制头部的字符串和版本结构，非候选文件不参与配对。
- 收集当前包所有 atlas 的可匹配子图名及其长度。
- 每个 skeleton 只顺序扫描一次，查找“长度前缀 + 完整子图名”，避免简单子字符串和逐 token 全文件重复扫描。
- 某子图名只命中一个 skeleton 时，它构成该 atlas 的唯一证据。

### 5.3 配对判定

- 所有唯一证据指向同一个 skeleton：`unique`，允许自动配对。
- 唯一证据指向多个 skeleton：`conflicting`，不自动配对。
- 没有唯一证据但存在多候选：`ambiguous`，不自动配对。
- 没有任何候选：`unmatched`，不自动配对。
- 一个 skeleton 被多个 atlas 唯一认领时，相关组全部降级为冲突，不做先到先得。

资源标签优先取首个页面文件名 stem；重名时追加 atlas 签名。该标签只用于组织文件，不解释为卡牌 ID、式神 ID 或原始 NPK 路径，`name_status` 不因此改为 `resolved`。

### 5.4 贴图与完整性

贴图仅接受现有显式名称映射或可验证路径候选提供的关联；允许在唯一 basename 匹配时接入页面。不得按文件大小、条目顺序、图片尺寸或最高分猜测贴图。

输出到 `curated/spine/<资源标签>/`：

- atlas 与唯一配对的 skeleton 使用相同资源标签和正确扩展名。
- 已验证页面图片放入同组，保持 atlas 引用。
- 缺 skeleton、缺页面或配对歧义时保留已得文件并记录缺失项；只有 skeleton 与全部页面均存在时，动画条目才是 `complete`。

## 6. BWPro 动画清单与报告

两种流水线分别在自己的输出根目录写入 `manifest/animations.jsonl`，每行包含：

- `schema_version`：当前为 1。
- `id`：视频去掉编解码器标签后的 stem，或 Spine 资源标签；不宣称等于 BWPro 卡牌 ID。
- `type`：`video` 或 `spine`。
- `status`：`complete` 或 `incomplete`。
- `files`：相对于当前输出根目录的成品文件路径。
- `source`：原始相对路径，或 NPK 中 atlas/skeleton 的签名。
- `evidence`：视频编解码器标签，或 Spine 唯一子图证据；歧义时列出候选签名。
- `missing`：缺失 skeleton、页面或其他必要项。

媒体命令另写 `manifest/media.jsonl` 和 `reports/media.json`，记录逐项来源、输出、SHA-256、FFmpeg 身份、状态和错误。Spine 配对统计、冲突、歧义及缺图写入现有 `reports/run.json` 的 `spine_issues` 和新增的 `spine_recovery` 汇总；已有退出码语义不因“缺少名称映射”而额外失败。

## 7. 文件与依赖边界

预计修改：

- `pyproject.toml`、`uv.lock`：加入 `imageio-ffmpeg`。
- `src/bwp_extractor/media.py`：USM 枚举、无损转换、校验、缓存和报告记录。
- `src/bwp_extractor/spine.py`：atlas 子图解析、skeleton 证据索引、配对和资源组输出。
- `src/bwp_extractor/pipeline.py`：接入 SpineRecovery，生成动画清单与恢复汇总。
- `src/bwp_extractor/cli.py`：注册 `media` 子命令和退出码。
- `tests/test_media.py`、`tests/test_spine.py`、`tests/test_cli.py`：覆盖新行为。
- `README.md`：使用、依赖、输出和限制说明。

不新增 BWPro 依赖，不提交 USM、NPK、视频、图片、Spine 成品或真实名称映射。

## 8. 测试与真实验收

自动化测试使用合成数据：

- H.264/VP9 路径映射、未识别变体、递归同名文件、工具缺失、非零退出、临时文件清理、原子替换、缓存命中和来源变化。
- atlas 多区域、唯一配对、共享名称歧义、唯一证据冲突、skeleton 被重复认领、非法页面路径、缺图和非 skeleton binary。
- 动画清单不伪造卡牌映射，只有完整组标记 `complete`。
- 现有全量 pytest 必须保持通过。

真实验收：

1. 对一个真实 H.264 和一个 VP9 USM 执行转换，并用 FFmpeg 完整读取输出验证。
2. 对整个 g97 执行媒体命令，目标为 252 个转换成功、1 个 `vo9` 明确不支持；保留非零汇总报告。
3. 在现有 `spine_hero1/2/3` 输出上运行新流水线并复用已验证纹理，核对 214/363/277 个唯一配对、总计 854 个，且无 skeleton 冲突。
4. 核对歧义、未匹配和缺图均进入报告；没有可靠贴图关联时，不声称生成完整 Spine 动画。
5. 检查 `animations.jsonl` 的路径均存在、均位于输出目录内，视频条目可被下一阶段 BWPro 播放端直接定位。

## 9. 本轮明确限制

- 不实现 BWPro 的 MP4/WebM/Spine 播放控件或事件绑定。
- 不解密或转换 Wwise 音频，不处理加密 script.npk。
- 不还原 NeoX 原生 FX、3D、桌布特效。
- 不猜测 `vo9`、歧义 skeleton 或缺失贴图。
- 不把 854 个唯一 atlas/skeleton 配对宣传为 854 个完整可播放 Spine 动画。
