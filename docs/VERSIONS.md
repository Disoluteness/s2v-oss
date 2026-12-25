# 版本说明

本文件记录仓库的发布版本，对应 git tag 与 GitHub / Gitee Release。逐条变更明细见 [`CHANGELOG.md`](../CHANGELOG.md)。

> 服务端会另报一个 API 版本（`GET /api/deployment` 的 `app_version`，当前 `1.1.0`），
> 它描述的是**对外接口的形状**，只在端点、字段、错误码变化时前进。
> `1.0.3` 在选择器的输出里新增七维明细字段，全部为纯增量——既有字段（含旧的
> 六键 `score_breakdown`）一字未动，按 `docs/API_STABILITY.md` 的分类属于
> 「无需通知」的一栏，因此 API 版本仍是 `1.1.0`。

---

## 1.0.8 — 2026-12-25

**动效自己画：脚本只说是哪个模板和哪些字，画面归引擎，渲染逐字节可复算。**

`animation` 是一条新的 beta 产线：交一段稿子，过一个故事板关口，本机把每一帧画出来
再编码成 MP4。全程不调模型、不要 API key、不要网络。渲染报告由渲染调用自己写——
没渲染的片子不能过 `render` 关口。

### 新增能力：本地动效（11 → 12 条流水线，31 → 32 个工具）

| 件 | 做什么 |
| --- | --- |
| `packages/motion_kit` | 声明式脚本 `motion_script.v1` + 确定性本地渲染器（Pillow 绘制 + FFmpeg 编码） |
| `animation` 产线 | `intake` → `script` → `motion_script` → `render` → `publish`，三道人工关口 |
| `local_motion_renderer` | 能力类 `motion_graphics`，本地确定性运行时，成本 0 |
| `POST /api/runs/{run_id}/motion-render` | 渲染脚本为 `rendered_video`，落 `motion_render_report.v1` |
| `motion_render_report.v1` | 逐场景帧数、转场位置、编码参数、音轨事实；`allow_placeholder=False` |

### 脚本不是样式表

一份 `motion_script` 只写：画布（偶数宽高、fps、时长）、调色板、以及若干场景——
每个场景点名一个模板并带上它要画的字与数。边距、缓动、字号阶、颜色角色由引擎决定，
所以审核者批的是**版式与文字**，不是一堆像素坐标；脚本里多写一个未知字段会直接校验
失败，而不是被静默忽略成默认值。

11 个模板：`title` / `statement` / `stat` / `bars` / `list` / `compare` / `quote` /
`steps` / `chapter` / `image` / `outro`；4 种转场：`cut` / `dissolve` / `dip` /
`wipe`；4 套调色板：`midnight` / `paper` / `cobalt` / `ember`（构建期校验对比度：
正文 AAA，次要文字与强调色 AA）。

场景必须**铺满**时长：首段从 0 开始、末段等于总时长、相邻首尾相接、每段至少 1.0 秒。
时间线上留个洞，就是没人要求的一帧静止画面。

### 编排器：不编词，也不丢句

`motion_script` 关口由规则化编排器产出：枚举句合成一张 `list` 卡；数字从原句读出
变成 `stat`（`38%`、`平均交付周期缩短`）；标题与片尾不复述正文；放不进单卡的长稿
合并进更长的 `statement` 卡，**绝不丢句**；原文里没有的词一个也不会出现。

### 渲染报告测的是成片

报告由渲染调用在编码成功后写出（阶段 runner 从不伪造它）：`output` 记录实际写出的
资产（宽高、帧数、`h264` / `yuv420p`、字节数、校验和），`settings` 记录真正生效的
编码参数，`timeline` 的场景边界与逐场景帧数**按帧归属实测**——各场景帧数之和必须
等于总帧数，转场落点必须在片内。没给音频就如实写 `has_audio: false`。

颗粒默认关：静态抖动烘进缓存背景层（防暗部渐变 banding，零码率成本），逐帧噪声
改为 `grain=true` 可选——同一支 10 秒 1080×1920 成片由约 44 MB 降到约 1 MB。

### `render` 关口：没有片子就不能批

`render` 是一道人工关口，也是第一位「输出由独立调用产生」的关口。未调用渲染前，
run 停在 `render` 且**没有** `motion_render_report`，关口带着
`motion_render_report_missing` 风险提示开局。审核内核新增一条不变量：批准一个
阶段前，该阶段声明的输出产物必须已经存在（否则 409 `stage_outputs_missing`）。
渲染落库后，内核会刷新该待审请求的产物快照，审核者批准的就是他刚看到的报告。

### 未变更项

无新表、无迁移（37 张表，head `20261109_0023`）、无新权限键（`run:write` +
run 作用域）、无新增对外错误码（`stage_outputs_missing` 属于审核关口错误码，
不扩充公开 `ErrorCode` 目录）。`motion_script.v1` 与 `motion_render_report.v1`
注册进产物 Schema Registry。门禁新增第 32 节（15 项），总项数 440 → 455 /
444 → 459；测试 950 → 989 passed。

---

## 1.0.7 — 2026-12-14

**参考片先量再说：节奏是量出来的，测不到就说测不到。**

`cinematic` 原本的输入只有「情绪 + 素材 + 音乐」。本版在分析之后、选镜头之前插入
一道**参考片关口**：把一支参考视频拆成结构、节奏和可测的视觉事实，再让选镜头阶段
照着它剪。全程只用本机 FFmpeg，不调模型。

### 新增能力：参考视频简报（工具仍 31 条，流水线仍 11 条）

| 件 | 做什么 |
| --- | --- |
| `packages/reference_kit` | 复用 media analysis 的 probe / 切点 / 音频能量，产出结构 + 节奏 + 技术事实 |
| `cinematic.reference` | `analysis` 之后的人工关口（8 → 9 阶段），输出 `reference_video_brief` |
| `reference_video_brief.v1` | 状态与测量互相校验；`allow_placeholder=False` |

### 四种状态，没有第五种

- `ok` —— 至少两个镜头，带切点速率与中位镜头长度；
- `flat` —— 量到了，但整支只有一个连续镜头：它约束观感，不约束剪辑节奏；
- `unavailable` —— 没有参考片，或本机没有 ffmpeg；
- `failed` —— 给了，但读不出来。

简报永远是简报：`unavailable` / `failed` 不带任何分段与节奏，并给出可读原因。
把「没人量过」写成「量了但没发现」是最糟的一种诚实。

### 节奏标签带着它的数字

`cuts_per_minute`、中位 / 最短 / 最长镜头、`cut_density_trend` 和产生标签的
`label_rule` 一起出现。审核者可以不同意「fast」这个标签，而不必怀疑测量本身。

### 分段切在参考片自己的停顿处

最多 4 段，边界取最长几段**音频静音的中点**；没有音轨时不均分成「三幕」，
而是给一段并写明原因。镜头按起点归属到段：各段镜头数之和等于总镜头数，
跨段镜头不会被数两遍。

### 阈值的两遍复查

FFmpeg 的 scene score 是直方图距离：两个纯色卡之间的硬切实测只有 0.17 / 0.08，
而文档示例阈值是 0.30。先按 0.30 找；**什么都没找到**时再按 0.10 复查一遍，
并把真正生效的阈值写进 `visual.scene_threshold`。少报一个切点会把三镜参考片
报成「单镜到底」——那是这份简报里最坏的一种错。

### 参考片是 run 的资产，不是客户端给的路径

参考片由 run 已导入的资产按 `role: reference`（或 `asset_type: reference_video`）
识别；分析时由持有存储的运行时临时落盘，结束后删除。跨 run / 跨租户的资产解析为
「不属于本 run」的原因，不会借用别人的片子。没有这个标记的素材**不会**因为「它也是
视频」就被当参考片。

### 声明它没测什么

`not_measured` 随简报一起走：镜头内容与主体、运镜、硬切以外的转场、色彩与调色、
音乐与人声的语义。这里没有模型，简报也不会假装有。

### 未变更项

无新表、无迁移、无新端点、无新错误码、无新环境变量；OpenAPI 计数仍 126 / 158，
工具目录仍 31 条。`cinematic` 从 8 阶段变 9 阶段，是 beta 线内部的阶段变化，
稳定面契约未动。门禁新增第 31 节（7 项），总项数 433 → 440 / 437 → 444。

---

## 1.0.6 — 2026-12-14

**解释器产线加研究阶段：有来源才写，没来源就说没来源。**

`animated_explainer` 原本是「拿到主题直接写脚本」。本版在 `intake` 与 `plan` 之间
插入一道**研究关口**：先找证据，再决定怎么写。它是一道人工关口，因为
「这个事实站不站得住」恰好是审核者能判断、系统不能代劳的事。

### 新增能力：网络研究（30 → 31 工具，流水线仍 11 条）

| 件 | 做什么 |
| --- | --- |
| `packages/research_kit` | 检索 → 按 URL 去重 → 稳定排序 → 简报；`urllib` 直连，不加 SDK 依赖 |
| `tavily_web_research` | 能力类 `web_research`，`api` 运行时；缺 `TAVILY_API_KEY` 即 `unavailable` |
| `animated_explainer.research` | 挡在 `plan` 之前的人工关口，输出 `research_brief` |
| `research_brief.v1` | 状态与来源互相校验：`ok` 必须有链接，其余状态不许有链接 |

### 四种状态，没有第五种

`research_status` 只允许四个值，每个都说真话：

- `ok` —— 检索到了，带链接；
- `empty` —— 检索了，没有结果；
- `disabled` —— 没配密钥，根本没有检索；
- `failed` —— 检索失败，`notes` 里带原因。

**没有「ok 但空列表」这一种**：`research_brief.v1` 的校验器直接拒绝它。
这是「不编造事实」里机器能查的那一半。

### 不合成结论

简报只搬运搜索服务返回的标题、摘要、链接与时间（`published_at` / `fetched_at`），
系统不写「事实句」。审核者看到的是「哪句话来自哪一页」，而不是系统替他总结完的论断。
链接必须是绝对 http(s)：provider 返回的相对路径或其它协议一律丢弃，不修补。

### 缺密钥不是故障

没配 `TAVILY_API_KEY` 时，预检把研究阶段标成 `degraded` 而不是 `blocked`，
run 照常推进到研究关口，等人确认「这次不查资料，按已知信息继续」。
把可选能力做成硬依赖，等于要求每个部署先买搜索额度才能用解释器产线。

### 未变更项

无新表、无迁移、无新端点、无新错误码。`animated_explainer` 从 9 阶段变 10 阶段，
是 beta 线内部的阶段变化，稳定面契约未动；OpenAPI 计数仍是 126 / 158。

---

## 1.0.5 — 2026-12-09

**素材检索与纪录片蒙太奇：不接任何付费生成模型，也能用有许可的素材出片。**

前几版把「生成」这条线做厚了，但素材剪辑那几条线一直缺最后一环：`clip_selection`
只是目录里的名字，没有实现；`documentary_montage` 连定义都还没有。本版补上这一环，
而且刻意把它做成**离线**的——检索是字面匹配，出片是 FFmpeg，全程零 API key。

### 新增能力：本地素材库（29 → 30 工具，10 → 11 条流水线）

| 件 | 做什么 |
| --- | --- |
| `packages/footage_kit` | manifest 驱动的检索：关键词 + 标签字面匹配，打分权重公开；同一 query 永远同一排序 |
| `local_footage_library` | 能力类 `asset_search`，`local` 运行时，无环境变量；manifest 每条素材**必须**声明 `license` |
| `POST /api/runs/{id}/footage-search` | 检索 → 导入为 run 资产（`footage_clip`，带 license / attribution / score / matched_terms）→ 落 `footage_search_report` |
| `documentary_montage` | 7 阶段 / 2 道关口：检索选片 → 分析 → 剪辑方案 → 蒙太奇渲染 → 终审 → 打包 |

### 许可不是装饰

- manifest 里缺 `license` 的条目**加载失败**，不是「默认无版权」；
- CC-BY 系列缺 `attribution` 同样加载失败——不可署名的素材不能用；
- 检索请求可带 `license_allowlist`，把「这片子只能用什么许可」写进请求而不是记在脑子里；
- 报告逐条列出 `licences` 与 `attribution_required_for`，终审关口的审核项就是
  「字幕与署名对得上许可」。

### 蒙太奇：窗口显式声明

`edit-tools` 新增 `montage` 操作，`EditToolRequest.segments` 按时间线顺序声明每段
（`source_asset_id` + `start_seconds` + `duration_seconds`）。**窗口不靠资产顺序隐含**，
因为「第几段是哪个镜头」正是最容易出错、也最需要被审计的一步。

渲染时逐段 trim，再统一缩放/补边到同一画布、同一帧率后 concat——不同来源的镜头
几何与帧率本来就不一致，不归一化直接拼，后半段会花屏或冻帧。

成片是**纯画面**：产物 metadata 写 `montage_audio: "dropped"` 并给
`montage_audio_dropped` 警告。档案素材常带同期声，报告不写清楚，审核者就无法区分
「这一版没做声音」和「素材本来没有声音」。

### 说清楚「没有」

`documentary_montage` **不声明 `tts`、不声明 `avatar_video`**。这条线不做旁白，
声明了就是承诺兑现不了的事——P3 的渲染前校验存在的原因。配乐、字幕、调色全部是
可选能力，缺省时在剪辑方案里记为「无」，不假装做过。

### 样例素材

`footage_library/manifest.json` 登记 6 条合成片段，许可写成 `generated-sample`，
描述里明说「非 stock」。仓库不存二进制：`scripts/materialize_sample_footage.py`
用 FFmpeg lavfi 按需生成（约 4 秒）。要换成自己的素材，改 manifest 即可。

### 发布前修掉的缺陷

这一版自审时抓到一批，均已修并补了测试。

**必修改正：**

- **manifest 写错曾让整站 500**。`DatabaseStore` 每请求构造，`load_optional()`
  遇到「存在但不合法的 manifest」会抛异常，异常从依赖层冒出，所有用到 store 的端点
  一起 500。现在缺文件与写错同待遇：降级为 `unavailable`，解析错误进 `notes`；
  严格语义只留在 `load()`。**许可校验越严格，越不能把一次笔误升级成整站故障。**
- **时长目标曾替零命中素材背书**。候选门槛是 `score > 0`，时长契合无条件加分，
  于是关键词一个都没命中的素材照样以 `duration-fit: 1.00` 进候选。改为「有关键词
  时必须命中至少一个词」，时长只做同分排序。
- **被过滤器筛掉的条目曾静默消失**。画幅与许可白名单筛掉的条目不进候选也不进
  `skipped`，空结果却把原因归到「关键词是字面匹配」。报告新增 `filtered_out`
  （带 `aspect_ratio_filtered:` / `license_filtered:`）与 `unmatched_entries`，
  空结果的说明按真实原因生成。

**评审跟进：**

- **归一化两侧同源**。`normalize_token()` 现在同时用于标签装载、查询词、许可白名单
  比对与 CC-BY 判定：查询侧折 `_`→`-` 而 manifest 侧不折，曾让标签 `b_roll` 用自己
  的名字查不到，也让 `CC BY 4.0` 躲过 `cc-by-4.0` 白名单。空白与下划线折叠成 `-`，
  标题/描述仍按子串匹配（折空白会拆掉 `calm dawn`），所以只有下划线替换共享。
- **manifest 按 mtime 缓存**。键是 `(路径, mtime_ns, 大小)`，连「不合法」这个结果
  也缓存——每请求重解析整份 manifest 是每请求构造 store 的直接代价。
- **蒙太奇窗口的两条纪律**：起点越过素材末尾**拒绝**；时长超过剩余长度**夹取并
  记录** `montage_window_adjustments`（请求值 / 交付值 / 素材时长）+ 警告
  `montage_windows_clamped_to_clip_length`。原先两件事都静默发生，片子就是比窗口
  之和短。
- **丢音轨要写在报告里**：`montage_audio: "dropped"` + `montage_audio_dropped` 警告。
  档案素材常带同期声，「我们没做声音」和「素材没有声音」必须能分开。
- **检索必须说明在找什么**：`query` 或至少一个 `tags` 必填（工具目录的 `required`
  原先写着 `query` 必填，请求模型却接受空串并列出整库）。浏览模式下 `reason` 也不再
  假称「按时长排序」——那时排序其实是 id。
- **素材资产复用键带 `library_key`**：换库后同 `footage_id` 不再复用上一个库的字节与许可。
- **`segments` 上限 64**：N 段等于 N 个 ffmpeg 输入 + 一条 filtergraph。
- **测试补上蒙太奇存在的理由**：一竖一横、25/30fps 混剪断言统一画布，另覆盖窗口
  越界、夹取记录、跨库不复用、窗口上限、空查询拒绝。

### 未变更项

无新表、无迁移、无新错误码。新增一个端点（OpenAPI 125 → 126 path / 157 → 158 operation），
其余字段全部为增量。

---

## 1.0.4 — 2026-11-25

**增强类工具：调色 / 响度归一 / 画中画，全部本地 FFmpeg 实现。**

P1 的三条素材剪辑产线（`talking_head` / `podcast_repurpose` / `cinematic`）早已把
`color_grading` 与 `audio_processing` 声明为可选能力，但目录里没有对应工具——预检里
它们只能显示「不可用」。本版把三件增强工具填进目录，预检立即转绿，且每件都可执行。

### 新增工具（26 → 29）

| 工具 | 能力 | 做什么 |
| --- | --- | --- |
| `ffmpeg_color_grade` | `color_grading`（新增能力类） | 五个命名预设（warm / cool / high_contrast / filmic / vivid）+ 强度旋钮，`eq` + `colorbalance` 滤镜链 |
| `ffmpeg_loudness_normalize` | `audio_processing`（新增能力类） | `loudnorm` 到目标 LUFS（默认 -16），**视频流直接 copy 不重编码** |
| `ffmpeg_picture_in_picture` | `video_composition`（既有能力） | 第二路视频缩放后 overlay 到底板上，五档位置 + 缩放比 + 边距；保留底板音轨 |

### 执行与审计

三个操作走既有 `POST /api/runs/{id}/edit-tools` 端点（`EditOperation` 枚举新增三个值，
`EditToolRequest` 新增 `grade_preset` / `grade_strength` / `target_loudness_lufs` /
`pip_position` / `pip_scale` / `pip_margin` 可选字段）。**调用记录与产物 producer 按
操作映射到对应的目录工具**——审计日志说「调色是 ffmpeg_color_grade 做的」，
而不是笼统记在 `ffmpeg_edit_tools` 名下。

### 未变更项

无新表、无迁移、无新端点、无新错误码。既有操作的请求/响应形状一字未动
（新字段全部可选、缺省即旧行为）。

---

## 1.0.3 — 2026-11-23

**选择器可解释化：把「为什么是它」写进输出。**

现有选择器能把候选筛对（资格筛选 + 质量分排序），但总分说不清「为什么是它」。
本版把打分重组成七个可解释的维度，每条候选都带维度明细与最强维度，
决策日志（1.0.1 引入）直接引用这份明细——审计时不用再翻执行计划产物。

### 七个维度

| 维度 | 判什么 | 来源 |
| --- | --- | --- |
| `task_fit` 任务契合 | 用户显式指定的工具 / 供应商偏好 + 质量模式偏置 + `best_for` 命中 | 既有信号重组 |
| `quality` 输出质量 | 质量档位（production 140 → preview 35） | 既有信号重组 |
| `control` 控制能力 | `deterministic`（同输入同输出，可复现可干预） | 从 quality 拆出 |
| `reliability` 可靠性 | 工具可用性（available 600 / degraded 350 / 不可用 -1000） | 从 availability 改名 |
| `cost` 成本 | 预估成本越低分越高 | 既有信号重组 |
| `latency` 延迟 | 预期延迟越低分越高 | 既有信号重组 |
| `continuity` 连续性 | 与 run 已声明的供应商保持一致（视觉一致性） | **新增** |

### 兼容承诺（这是本版最重要的一句话）

重组**只分组、不改值**：默认权重（全 1.0）下，七维加权和与旧六键总分**逐位相等**，
排序与选择结果不变。旧的 `score_breakdown` 六键原样保留——按旧文档写的客户端
看到的数字与升级前完全一致。新增的只有 `dimension_scores`（七键）、
`strongest_dimension`、`dimension_weights`，出现在工具候选、执行计划选项与
决策日志候选里。`selector_version` 升到 `1.1`。

### 权重可配置

run 输入带 `dimension_weights`（dict）即可按维度调整或关闭（权重 0 = 该维度
不参与总分，但信号仍在 `dimension_scores` 里照算，供审计对照）。未知键被忽略，
拼错维度名不会静默改变选择。

### 连续性维度

run 输入可声明 `continuity_provider`（单一供应商贯穿多个能力，+90）或
`continuity_providers`（按能力映射，+45）。不声明则恒为 0——既有选择不受影响。

### 未变更项

不新增表、不新增迁移、不新增端点、不新增错误码。`RunCreate` **新增三个可选字段**
（`dimension_weights` / `continuity_provider` / `continuity_providers`，纯增量，
不传即与旧行为完全一致）；既有 JSON 字段与数值一字未动。

---

## 1.0.2 — 2026-11-16

**渲染前承诺校验：把「带动画的 PPT」挡在渲染前。**

一条 run 的计划可以描述素材永远交付不了的运动——「动感、运镜丰富」的片子如果
几乎全由静态图拼成，渲染出来就是幻灯片。等人在成片里发现问题，唯一的修复方式
是重新计划。本版在合成之前把「计划声称的」与「素材能支撑的」对一遍，
代价只是让人类确认一次。

### 六个信号

全部从 run 已有的产物推导（shot_list / execution_plan / edit_plan / media_analysis），
不引入新模型、不新增二进制依赖：

| # | 信号 | 判什么 | 最高严重度 |
| --- | --- | --- | --- |
| 1 | `static_shot_share` | 静态图镜头占比 vs 声称的运动期望 | critical |
| 2 | `avg_shot_duration` | 平均镜头时长过长 + 声称运动为主 | critical |
| 3 | `missing_intent_share` | 镜头没有任何运镜 / 转场说明的比例 | warning |
| 4 | `text_screen_share` | 字幕 + 标题承载的画面时间占比 | warning |
| 5 | `duplicate_composition_share` | 相邻镜头复用同一画面的比例 | warning |
| 6 | `shot_density` | 镜头数 / 目标时长比不足以支撑宣称的节奏 | critical |

阈值随信号写在响应里（`observed` / `threshold`），审核者不需要重新推导结论。

### 闸门行为

- critical 信号存在时，`POST /api/runs/{run_id}/compose` 返回
  **409 `pre_render_check_not_acknowledged`**，`detail.signals` 携带全部证据；
- 同一请求带 `accept_quality_risk: true` 重发即放行——确认是人给的，不是重试；
- warning 永不拦截，只出现在检查产物里；
- 每次尝试都落一份 `pre_render_check` 产物：`blocked`（被拦）、
  `confirmed_with_risk`（接受风险后渲染）、`pass`（无 critical）。被拦的尝试也留证据；
- 确认接受风险写进决策日志（类别 `pre_render_risk`，与既有四类并列；
  人工裁决的置信度保持为空，与 P2 的约定一致）；
- 后台合成 job 走同一个闸门：被拦时 job 失败、错误码为闸门码、**不自动重试**——
  重试解决不了需要人的决定。

### 不会误报的约定

产物给不出结论时**不出信号、不拦截**：没有镜头清单、素材类型不可知、计划没有
声明运动期望，对应信号直接缺席。声称的运动期望必须由计划显式给出
（execution_plan 的 `motion_expectation`），不从被判断的镜头里反推——
用被审者自己的话审自己，检查就形同虚设。错误码目录 28 → **29**。

### 未变更项

- 不新增表、不新增迁移、不新增工具目录条目、不改变既有 JSON 字段与错误码。
- 闸门挂在 `compose_video` 的 ffmpeg 可用性检查之后、预算闸门之前，既有闸门顺序不变。

### 升级

无数据库变更。重建 api 与 worker（两侧都含闸门代码）：

```bash
docker compose build api worker
docker compose up -d api worker
```

升级后确认：

- `GET /api/error-codes` 含 `pre_render_check_not_acknowledged`（409 / gate / 不可重试）；
- `GET /openapi.json` 的 `ComposeVideoRequest` 含 `accept_quality_risk` 字段；
- 既有 run 的合成行为不变：没有矛盾信号的 run 渲染照旧，无新产物、无新决策记录。

### 已知限制

| 限制 | 说明 |
| --- | --- |
| 六个信号依赖产物字段齐全 | 产物缺字段时信号静默缺席（不误报），意味着覆盖随上游产物质量浮动 |
| 「声称的运动期望」目前只能由计划显式声明 | 上游未声明时，信号 1 / 2 / 6 退化为提示而非拦截 |
| 阈值是全局常量，不按产线区分 | 纪录片式的长镜头产线需要未来按 pipeline 覆盖阈值 |
| 部署门禁无法演练 critical 分支 | 公开 API 不能注入矛盾产物，拦截行为由仓库测试证明；部署门禁验证词汇与确认字段已发布 |
| 重复构图用文本 / 资产引用判等 | 画面级相似（同一素材不同裁切）检测不到 |

---

## 1.0.1 — 2026-11-09

**供应商密钥可以在网页上维护；新增三条素材剪辑流水线，以及可审计的决策日志。**

这一版把三件原本只能从代码或 `curl` 里读出来的事搬到了台面上：
凭据在哪里维护、素材按什么标准选、以及选择背后的理由。

### 新增：供应商密钥页

更换 `DASHSCOPE_API_KEY` 这类密钥，不必再改 `.env` 并重启进程。
凭据可以存放在数据库中（`/api/provider-credentials` 提供新增、更新、查询、检查与加密托管），
且**库内凭据优先于环境变量**，保存即生效。本次把这个能力接入界面。

`/settings` 页面（供应商密钥），能力如下：

| 能力 | 说明 |
| --- | --- |
| 列表 | 供应商、备注、状态、密钥掩码、存储方式（明文 / 加密托管）、上次检查结果 |
| 新增 | 选供应商自动带出变量名（`dashscope` → `DASHSCOPE_API_KEY`，`elevenlabs` → `ELEVENLABS_API_KEY`，`kling` → 两个变量），也可自定义 |
| 改密钥 | 复用同一表单，只填要换的变量，留空表示保持不变 |
| 启停 | 一键停用 / 启用，停用后该供应商的工具降级为 `unavailable` |
| 可用性检查 | 显示结论、变量名、缺失依赖、受影响工具状态 |
| 加密托管 | 配合 `SECRET_ENCRYPTION_KEY` 把明文凭据迁入加密存储 |

仪表盘工具栏同时新增「供应商密钥」入口。

#### 供应商密钥：通过 API 维护

同一套能力也提供 HTTP 接口，便于脚本化、批量初始化或在 CI 中执行。所有请求需要 `provider:manage`
权限，身份放在 `Authorization: Bearer <api_key>`：

| 操作 | 端点 |
| --- | --- |
| 列表（可按 `provider` / `status` 过滤） | `GET /api/provider-credentials` |
| 新增 | `POST /api/provider-credentials` |
| 查看单条 | `GET /api/provider-credentials/{credential_id}` |
| 更新：换密钥、改备注、启停 | `PATCH /api/provider-credentials/{credential_id}` |
| 可用性检查 | `POST /api/provider-credentials/{credential_id}/check` |
| 迁入加密存储 | `POST /api/provider-credentials/{credential_id}/rotate` |

凭据只支持停用，**没有删除端点**——历史记录保留，便于审计。

```bash
BASE=http://localhost:18080       # compose 默认 18080；本机 make api 直接跑则是 8080
AUTH="Authorization: Bearer $S2V_API_KEY"

# 新增：provider 必填，secret_values 的键名必须与工具目录一致
curl -s -X POST "$BASE/api/provider-credentials" -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"provider":"dashscope","label":"primary","secret_values":{"DASHSCOPE_API_KEY":"sk-..."}}'

# 换密钥：只传要改的变量，其余保持不变
curl -s -X PATCH "$BASE/api/provider-credentials/<credential_id>" -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"secret_values":{"DASHSCOPE_API_KEY":"sk-..."}}'

# 停用 / 启用
curl -s -X PATCH "$BASE/api/provider-credentials/<credential_id>" -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"status":"disabled"}'

# 检查配置完整性：该供应商有哪些工具就绪、缺什么依赖
curl -s -X POST "$BASE/api/provider-credentials/<credential_id>/check" -H "$AUTH"
```

几点读响应时要知道：

- `secret_preview` 只返回掩码（如 `{"DASHSCOPE_API_KEY": "sk-...4f60"}`），完整密钥不会回显。
- `secret_source` 说明密钥材料存在哪里：`inline`（库内明文）、`vault`（加密存储）、`mixed`（迁移未完成）、
  `locked`（当前密钥解不开）、`none`。
- `/check` 校验的是**配置完整性**，不是密钥能否被供应商接受——它按解析后的密钥重建一次工具目录，
  在 `tool_statuses` 里报告工具状态与缺失依赖，**不发起真实的网络请求**。
- `/rotate` 需要先配置 `SECRET_ENCRYPTION_KEY`；未配置时返回
  `503 insecure_secret_configuration`。这是提示而非故障，明文凭据照常工作。

访问 `/settings` 需要 `provider:manage` 权限（团队 owner 或 admin）。

### 新增：三条素材剪辑流水线

此前的产线偏「生成」：写脚本、配图、配音、合成。输入已有素材的只有
`source_clip_factory` 一条通用线，它回答的是「哪一段有意思」。本次补三条目标明确的线，
共用同一套 ingest → analysis → clip_selection → edit → export 内核，差别在**选片判据**：

| 流水线 | 输入 | 选片判据 | 硬要求 |
| --- | --- | --- | --- |
| `talking_head` | 真人出镜素材（访谈、课程、vlog） | 观点是否完整、开头是否有钩子、口误与停顿的密度 | 转写与字幕（按口播格式传播，默认静音观看） |
| `podcast_repurpose` | 长音频（播客、访谈录音） | 片段能否独立成立、金句密度、是否从句首开始 | 转写（没有真实转写就无法选片，占位转写直接判失败） |
| `cinematic` | 素材 + 音乐（品牌片、预告） | 情绪契合度、画面强度、与节拍的贴合 | 无（调色为可选，缺失时按平色记录） |

三条线均为 `beta`，`GET /api/pipelines` 的目录从 7 条变为 10 条。

### 新增：决策审计日志

新端点 `GET /api/runs/{run_id}/decision-log`，四个写入点：

| 记录什么 | 触发时机 | 谁 |
| --- | --- | --- |
| 工具选择 | 执行计划生成 / 重算 | 系统 |
| 审核裁决 | 关口上提交通过、打回、重开 | 审核人 |
| 质量降级接受 | 启动时接受低于声明画质的运行 | 操作人 |
| 首次付费确认 | 确认或撤销某供应商的首次付费调用 | 操作人 |

此前一个 run 出问题时，能从系统里读到的只有两件事：发生了什么（`event_logs`）、
谁改了什么（`audit_logs`）。真正被追问的第三件事——「为什么这里选了 A 而不是 B」——
过去只存在于执行计划的 JSON 里，计划被重算一次就没了。现在每个选择连同它的
备选与理由一起落库。

每条记录带四样东西：**选了什么**（`chosen`）、**放弃了什么**（`candidates`，
含各自的分数与排序位）、**差距有多大**（`confidence`）、**为什么**（`rationale`）。
被跳过或被阻塞的能力同样有记录——「这条片子为什么没有背景音乐」的答案在跳过项里，
不在成功项里。

关于 `confidence`：它是**差距度量，不是概率**。`0.0` 表示与次优并列，`1.0` 表示没有
对手，`confidence_basis` 会写明用的是哪一种度量（`score_margin` / `uncontested`）。
人工裁决的这条字段保持为空——审核人给出的是结论，不是偏好排序，
造一个数字会让人误读成系统对判断的置信度。

读取语义：

- 默认视图按 `(category, subject)` 去重，回答「这个 run 现在相信什么」；
- `include_history=true` 返回全部追加记录，回答「它中途改过什么主意」；
- `category=` 只收窄条目，返回的 `categories` 始终按整本账计算（否则筛选片会被自己筛掉）；
- `count` 是本次返回条数、`total` 是同一查询在库里的总数，`truncated` 表示被 `limit` 截断
  ——沉默的截断会被读成完整；
- 只有 `GET`。一份能被编辑的记录不是证据。

### 未变更项

- 不新增工具目录条目：三条线只用既有能力（`media_analysis` / `speech_to_text` /
  `clip_selection` / `subtitle_generation` / `clip_export`）。
- 已有 7 条流水线的定义一字未动。
- 不改变任何既有 JSON 字段与错误码。

### 数据层变更

新增一张表 `run_decisions`（migration `20261109_0023`，全库 36 → 37 张表）。
upgrade → downgrade → upgrade 往返已验证。

### 升级

```bash
docker compose build api worker
docker compose run --rm api alembic upgrade head
docker compose up -d api worker
```

迁移必须用 `run --rm`（`exec` 跑的是**旧镜像里**的迁移目录，会提示「已是最新」却什么也没做）。
api 与 worker 一并重建：两侧共用同一份存储层代码，只升一侧会让进程间的代码版本对不上。

### 升级后确认

- `/settings` 能看到当前生效的凭据（密钥以掩码显示）。停用其中一条后，该供应商的工具变为
  `unavailable`，启用后恢复——整个过程不需要重启服务。
- `GET /api/pipelines` 返回 10 条，其中 `talking_head` / `podcast_repurpose` / `cinematic`
  的 `status` 为 `beta`，且每条都带 `stages` 与 `entrypoint_stage_key`；
- `GET /api/deployment` 的 `migration.head` 为 `20261109_0023`、`pending` 为空、
  `table_count` 为 37；
- 随便挑一个跑过的 run 请求 `GET /api/runs/{run_id}/decision-log`，`count` 应大于 0，
  且选中的条目带 `candidates` 与 `rationale`。

### 已知限制

| 限制 | 说明 |
| --- | --- |
| 凭据只能停用，没有删除端点 | 历史记录保留以便审计，停用后密钥仍在库内 |
| `/check` 不发起真实网络请求 | 它校验的是配置完整性，密钥是否被供应商接受要等真实调用才知道 |
| 三条线都没有人脸检测与说话人分离 | 构图与说话人标签是人工决策，不是自动跟踪结果 |
| `cinematic` 暂无自动调色 | 调色工具尚未提供，计划里记录平色，不会假装已调色 |
| 无 21:9 渲染配置 | 宽幅输出用 16:9 加信箱边，并在导出元数据里记录 |
| 静音裁剪基于音频能量时间线，不是 VAD 模型 | 长环境停顿可能残留，需人工微调 |
| 升级前产生的 run 没有决策日志 | 日志只在写入点追加，不做历史回填；老 run 的 `count` 为 0 |
| 决策日志不记录「谁重跑了阶段」 | 那是 `audit_logs` 的职责，两本账刻意分开，不互相复制 |
| 超长 run 需要按 `category` 分批读 | 单次上限 200 条且无分页游标；被截断时响应中的 `truncated` 为真、`total` 给出真实条数 |

---

## 1.0.0 — 2026-11-03

**首个开源版本。**

### 包含内容

- **流水线**：7 条（其中两条标记 `beta`），工具目录 29 个工具。
- **审核关口**：五道人工关口（plan / script / storyboard / asset_review / final_review），
  批准即锁定产物版本，决策只增不改，重跑作废下游旧关口。
- **对外接口**：124 个路径 / 156 个操作；统一失败信封 `{"detail": {code, message, ...}}`；
  API key 鉴权、幂等键、Webhook（HMAC 签名）、嵌入工作台（无状态签名令牌）。
- **多租户与权限**：23 个权限键（其中 7 个租户级）、团队配额、租户范围守卫。
- **数据层**：36 张表，迁移 head `20261012_0022`。
- **测试**：812 项。
- **接入面**：REST API、Python / TypeScript SDK、`s2v` CLI、Webhook、可嵌入工作台，
  以及 `skills/s2v-pipeline/`（面向 AI 编程工具的流水线技能）。
- **运维**：部署 runbook、预检与门禁脚本、备份 / 恢复脚本。
- **许可**：Apache License 2.0，clean-room 实现。

### 已知限制

| 限制 | 说明 |
| --- | --- |
| 未配置供应商密钥时，相关工具显示 `unavailable`，run 停在审核关口 | 设计行为，不是故障 |
| 数字人成本估算返回 0 | 预算闸门对该阶段暂无保护，配额维度不受影响 |
| `wan2.2-s2v` 要求音频 < 20 秒且 < 15MB，平台不自动切段 | 长脚本需调用方预切 |
| `/api/assets/{id}/download` 对 wav 可能返回 500 | 改用 `/api/assets/{id}/content` 签名链接 |
| 供应商 4xx 统一归类为 `input.invalid_or_missing` | 无法从错误码区分「参数错」与「密钥错」 |
| HTML / Canvas 预览是预览渲染器 | 最终 MP4 编码始终走 FFmpeg |

以上与 README「已知边界」一节保持一致。
