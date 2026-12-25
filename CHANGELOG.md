# Changelog

本文件记录对外可见的变更。格式沿用 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循语义化版本。

服务端版本由 `apps/api/app/version.py` 的 `APP_VERSION` 单独持有，并发布在
`GET /openapi.json` 的 `info.version` 与 `GET /api/deployment` 的 `app_version`。
两个 SDK（`s2v` / `s2v-client`）**独立演进**，各自的版本不出现在这里。

仓库的**发布版本**（`1.0.x`，对应 git tag）与**服务端 API 版本**（`1.1.0`，只在接口形状
变化时前进）是两条轴，所以发布日期更新的 `1.0.1` 排在 `1.1.0` 之上。

从 `1.0.0` 起，稳定面的兼容规则由 `docs/API_STABILITY.md` 约束；本文件只记录
「已经发生的变更」，不预测。

## [1.0.8] - 2026-12-25

### Added

- **本地动效产线 `animation`**（P8 第一步；流水线 11 → 12，工具 31 → 32，OpenAPI 126 → 127 paths / 158 → 159 operations）：
  - 新包 `packages/motion_kit`：声明式动效脚本 `motion_script.v1` + 确定性本地渲染器。
    Pillow 逐帧绘制、FFmpeg 编码 H.264（yuv420p），**无模型、无 API key、无网络**；
    同一脚本、同一字体、同一 FFmpeg 构建产出**逐字节相同**的文件。
  - 脚本只描述「画什么字、用哪个模板、谁强调」：11 个模板（`title` / `statement` /
    `stat` / `bars` / `list` / `compare` / `quote` / `steps` / `chapter` / `image` /
    `outro`）、4 种转场（`cut` / `dissolve` / `dip` / `wipe`）、4 套调色板
    （`midnight` / `paper` / `cobalt` / `ember`）。边距、缓动、字号阶、色比归引擎；
    未知字段与试图钉像素的脚本一律校验失败，而不是被忽略。
  - 场景**无缝平铺**运行时：必须 `1..n` 有序、首段从 0 开始、末段等于总时长、相邻首尾
    相接、每段 ≥1.0 秒；画布必须为偶数（480–2160），fps 24–60。
  - 词表闭合校验：`emphasis` 必须真的出现在 `text` 里且不重复；`stat.value` 必须能被
    `decimals` 如实显示；柱状图标签唯一且高亮不越界；调色板按对比度构建期校验
    （正文 AAA、次要文字与强调色 AA）。
  - 中文排版：汉字逐字断行、拉丁词不拆；行首不放闭合标点、行尾不放开启标点；
    `fit_text` 在角色字号范围内收字，并避免末行落单字。
  - **规则化编排器**（`motion_script` 阶段）：从已批准的 `spoken_script` 组稿，
    枚举句合成一张 `list`、数字从原句读出成 `stat`、标题/片尾不复述正文；
    长稿放不进单卡时**合并进更长的 statement 卡，绝不丢句**，也不编造任何原文没有的词。
  - **渲染报告 `motion_render_report.v1`**：只由渲染调用写出，记录实际编码出来的
    画面与时间线——逐场景帧数之和等于总帧数、转场落点在片内、`has_audio` 与所给音频
    自洽；`allow_placeholder=False`。报告的时间线按**帧归属**实测，不照抄脚本名义时间。
  - 新工具 `local_motion_renderer`（能力类 `motion_graphics`，本地确定性运行时；
    依赖 `ffmpeg` / `ffprobe`，成本 0）。
  - 新端点 `POST /api/runs/{run_id}/motion-render`：按 `motion_script_artifact_id` 渲染，
    可叠加 run 内的旁白 / 音乐资产（`bgm_volume`）并调 `crf` / `preset` / `grain`；
    返回 `invocation` + `rendered_video` 资产 + `motion_render_report` 产物。
    跨 run 的脚本 / 音频资产一律 400，不存在的 run 返回 404。
  - `animation` 产线 5 阶段：`intake` → `script`（人工关口）→ `motion_script`
    （人工关口）→ `render`（人工关口）→ `publish`；`motion_graphics` 与 `storage`
    是必需能力，`llm_generation` / `tts` / `subtitle_generation` /
    `music_generation` / `image_generation` 全部可选——没配任何 key 也能出片。
  - `render` 关口**从不伪造报告**：阶段 runner 不写产物，未调用渲染前停留并给出
    `motion_render_report_missing` 风险提示；渲染调用落库后自动刷新该关口的评审快照
    （`stage.review.scope_refreshed`），审核者批的正是他刚看到的报告。
  - 门禁新增第 32 节（15 项：工具与产线形状 / 免 key 能力划分 / 脚本与故事板关口 /
    故事板由已批准台词编排 / 数字与枚举来自原句 / 关口不伪造报告 / 未渲染不可批 /
    渲染三件套 / 报告与成片自洽 / 无音轨如实记录 / 完成态产物 / 两个负例）；
    总项数 440 → 455 / 444 → 459。
  - 无新表、无迁移（37 张表，head `20261109_0023`）、无新权限键（`run:write` +
    run 作用域）、无新增对外错误码（`local_motion_renderer` 走 `motion_graphics`）。
  - 新策略文档 `docs/pipeline-strategies/animation.md`。

### Changed

- **审核内核**：批准 / 带修改批准一个阶段前，校验该阶段**声明的输出产物**确实已经
  存在（`stage_outputs_missing`，409）。此前阶段输出总由 runner 在开单前写入，这条
  不变量是隐式的；动效线的 `render` 产物来自独立调用，若不校验，审核者可以在片子
  还不存在时批准渲染关口并让 run 直接变成 `completed`。
- 动效渲染的**颗粒默认关闭**：静态抖动烘进缓存背景层（防暗部渐变 banding，零码率
  成本），逐帧噪声改为可选（`grain=true`）。同一支 10 秒 1080×1920 成片由约 44 MB
  降到约 1 MB，渲染也更快。
- `scripts/verify_review_loop.py`：pipeline 钉值 10 → 12（旧值在 1.0.7 前已滞后于
  实有 11 条，一并修正）、工具钉值 31 → 32（新增本地动效渲染器）；`call()` 增加
  `timeout` 参数（渲染调用用 300 秒）。

## [1.0.7] - 2026-12-14

### Added

- **参考视频简报**（P7 第二步；`cinematic` 8 → 9 阶段；无新工具 / 新表 / 新端点）：
  - 新包 `packages/reference_kit`：把参考片拆成**结构 / 节奏 / 可测视觉事实**。
    复用 `packages/media_analysis_kit` 的既有测量（probe + 场景切点 + 音频能量），
    **不调用任何模型**，也不推断镜头内容。
  - 四种状态，没有第五种：`ok`（≥2 镜）/ `flat`（量到了，但只有一个连续镜头——
    它约束的是观感不是剪辑节奏）/ `unavailable`（没有参考片，或本机没有 ffmpeg）/
    `failed`（给了但读不出来）。任何情况都返回简报，不抛异常。
  - 节奏标签**带着它的数字与规则**（`cuts_per_minute` / 中位镜头长度 / `label_rule` /
    `cut_density_trend`），审核者可以不同意标签而不必怀疑测量。
  - 分段切在**参考片自己的音频停顿**处（最多 4 段）；镜头按起点归属到段，
    各段镜头数之和等于总镜头数——不重复计数，也不把静音片均分成「三幕」。
  - 场景切点两遍：先按 FFmpeg 文档的 0.30，**什么都没找到**时再按 0.10 复查，
    并把真正生效的阈值写进 `visual.scene_threshold`（实测两个色块硬切只有
    0.17 / 0.08，只看 0.30 会把三镜参考片报成「单镜到底」）。
  - `not_measured` 随简报一起走：镜头内容与主体、运镜、硬切以外的转场、
    色彩与调色、音乐与人声的语义——这些它**从没测过**。
  - `cinematic` 在 `analysis` 之后插入 `reference` 人工关口（8 → 9 阶段），
    `clip_selection` 把它列为必需输入：先量节奏，再选镜头。
  - 参考片是 **run 里已导入的资产**，按 `role: reference`（或
    `asset_type: reference_video`）识别——客户端**永远不传文件路径**，
    由持有存储的运行时把它临时落盘并在分析结束后删除；跨 run / 跨租户的资产
    解析为「不属于本 run」的原因，而不是借用别人的片子。
  - 新产物 `reference_video_brief.v1`：`ok` 至少 2 镜且分段铺满时长、各段镜头数
    与总镜头数一致；`flat` 恰好 1 镜 1 段；`unavailable` / `failed` 不许带任何测量
    且必须给出原因。`allow_placeholder=False`——占位符会让「没人量过」冒充测量结果。
  - 门禁新增第 31 节（7 项：产线形状 / 选镜头依赖参考简报 / 素材关口仍在前 /
    run 停在 reference / 未测量不带分段与节奏 / 声明未测项 / 关口待审）；
    总项数 433 → 440 / 437 → 444。
  - 无新表、无迁移、无新端点、无新错误码、无新环境变量；OpenAPI 计数不变（126 / 158），
    工具目录仍 31 条。

## [1.0.6] - 2026-12-14

### Added

- **研究阶段与来源简报**（P7，工具目录 30 → 31；流水线仍 11 条）：
  - 新包 `packages/research_kit`：`WebResearcher` 负责「检索 → 去重 → 排序 → 简报」，
    用 `urllib` 直连搜索 API，不引入 SDK 依赖。状态只允许四种：`ok`（有来源）/
    `empty`（查了但没有）/ `disabled`（没配密钥）/ `failed`（检索失败）——
    **没有「ok 但空列表」**。
  - 新工具 `tavily_web_research`（能力类 `web_research`，`api` 运行时）：
    缺 `TAVILY_API_KEY` 时 `unavailable`，`missing_dependencies` 如实记录
    `env:TAVILY_API_KEY`；配了密钥时 `available`。
  - `animated_explainer` 在 `intake` 与 `plan` 之间插入 `research` 人工关口
    （9 → 10 阶段）：输出 `research_brief`，`plan` 把它列为必需输入。
    研究是**可选能力**——缺密钥时预检标 `degraded` 而不是 `blocked`，run 照常
    推进到关口，等人确认「这次不查资料」后继续。
  - 新产物 `research_brief.v1`：`ok` 必须至少一条来源且每条都是绝对 http(s) 链接；
    `disabled` / `empty` / `failed` 一律不许带来源。状态与内容互相校验，
    不允许把「没查」写成「查过」，也不允许把来源挂在「未启用」上。
  - 简报只搬运 provider 返回的标题、摘要、链接与时间（`published_at` / `fetched_at`），
    **不合成结论句**：审核者能看到哪句话来自哪一页。
  - 门禁新增第 30 节（6 项：工具与依赖 / 产线关口 / run 停在研究 / 状态与来源自洽 /
    disabled 有解释 / 批准后推进到 plan）；第 25 节工具钉值 30 → 31，
    总项数 427 → 433 / 431 → 437。
  - 无新表、无迁移、无新端点、无新错误码；OpenAPI 计数不变（126 / 158）。

## [1.0.5] - 2026-12-09

### Added

- **素材检索与纪录片蒙太奇**（P6，零 key 出片；工具目录 29 → 30，流水线 10 → 11）：
  - 新包 `packages/footage_kit`：manifest 驱动、离线、确定性检索。关键词与标签**字面匹配**
    （不做 embedding / 向量索引），打分权重公开可复算：标签命中 8 / 标题 3 / 描述 1 /
    整句命中 6、3 / 时长契合 3；排序按 `(-score, footage_id)`，同一 query 永远同一顺序。
  - 新工具 `local_footage_library`（新能力类 `asset_search`，`local`，无环境变量）：
    `footage_library/manifest.json` 是唯一契约，每条素材**必须**声明 `license`；
    CC-BY 系列缺 `attribution` 直接加载失败。文件缺失的条目进 `skipped` 并带原因，
    不静默消失。
  - 新端点 `POST /api/runs/{run_id}/footage-search`（`asset:write` / run 范围）：
    检索 → 把匹配素材按「复制 + 记来源」导入为 run 资产（`footage_clip`，带
    license / attribution / source_url / score / matched_terms）→ 落
    `footage_search_report` 产物（含 `source_assets`，下游 `media-analysis` 可直接指认它）。
    同一素材重复检索复用既有资产，不重复导入。
  - `edit-tools` 新增 `montage` 操作：`EditToolRequest.segments` 显式声明每段窗口
    （`source_asset_id` + `start_seconds` + `duration_seconds`），FFmpeg 逐段 trim 后
    归一化画布与帧率再 concat；产物 `asset_type` 为 `rendered_video`，可被发布阶段直接包装。
  - 新流水线 `documentary_montage`（beta，7 阶段 / 2 道人工关口）：intake →
    **footage_search（关口：选片 + 许可）** → analysis → edit → export_clips →
    **final_review（关口：字幕与署名对得上许可）** → publish。**不声明 `tts` / `avatar_video`**：
    这条线不做旁白，声明了就是承诺兑现不了的事。
  - 样例素材 `footage_library/manifest.json`（6 条合成片段，`license: generated-sample`，
    明确标注非 stock）；`scripts/materialize_sample_footage.py` 用 FFmpeg lavfi 按需生成，
    仓库不存二进制。
  - 门禁新增第 29 节（6 项：工具与能力在册 / 产线关口 / 契约暴露 / 检索实跑带许可 /
    空结果可解释 / 蒙太奇缺窗口 400）；第 25 节工具钉值 29 → 30，总项数 421 → 427 / 425 → 431。
  - 无新表、无迁移、无新错误码；OpenAPI 125 → 126 path / 157 → 158 operation。

### Fixed

- **manifest 写错不再让整站 500**：`DatabaseStore` 是**每请求**构造的，而
  `FootageLibrary.load_optional()` 在 manifest 存在但不合法时抛异常，异常从依赖层
  冒出，所有用到 store 的端点都变成 500。现在「缺 manifest」与「manifest 写错」
  同样降级为 `search_status: "unavailable"` 并把解析错误写进 `notes`；严格语义留在
  `load()`。**越是严格的许可校验，越不能把一次笔误升级成整站故障。**
- **时长目标不再替零命中素材背书**：候选门槛原本是 `score > 0`，而时长契合会无条件
  加分，于是「关键词一个都没命中」的素材照样以 `duration-fit: 1.00` 进候选。门槛改为
  「有关键词/标签时必须命中至少一个词」；时长只做同分排序。
- **被过滤器筛掉的条目不再静默消失**：`aspect_ratio` 与 `license_allowlist` 命中的
  条目原本既不进候选也不进 `skipped`，空结果还怪「关键词是字面匹配」——归因错了。
  报告新增 `filtered_out`（逐条带 `aspect_ratio_filtered:` / `license_filtered:` 原因）
  与 `unmatched_entries`（比对过但没命中的条数），空结果的 `notes` 按真实原因生成。
- **标签与许可在两侧用同一个归一化函数**：查询侧原本把 `_` 折成 `-`，manifest 侧只
  转小写，于是标签 `b_roll` 用自己的名字查不到；同样的不对称让 `CC BY 4.0` 躲过
  `cc-by-4.0` 白名单——报告还会怪关键词。现在 `normalize_token()` 同时用于标签装载、
  查询词、白名单比对与 CC-BY 判定，`ATTRIBUTION_LICENCE_PREFIXES` 只留归一化后的形式。
- **manifest 不再每请求重解析**：`DatabaseStore` 每请求构造库，意味着每个 HTTP 调用都
  重读重校验整份 manifest。改为按 `(路径, mtime_ns, 大小)` 缓存解析结果（含「不合法」
  这一结果），文件一改就失效；每进程只留最近 8 份。
- **蒙太奇窗口不再超出素材而无声截短**：批了 3 秒、素材只剩 1 秒时，原本静默交付
  1 秒。现在起点越过素材末尾直接拒绝（`montage segment N starts at … but … is only …`），
  超过剩余长度则夹取并记录 `montage_window_adjustments`（请求值 / 交付值 / 素材时长），
  同时给 `montage_windows_clamped_to_clip_length` 警告。
- **蒙太奇丢音轨要说明白**：`montage` 是纯画面（`-an` + `a=0`），而档案素材常带同期声。
  产物 metadata 现在写 `montage_audio: "dropped"`，报告警告
  `montage_audio_dropped`——让审核者能区分「我们没做声音」和「素材本来没声音」。
- **检索必须说明它在找什么**：工具目录把 `query` 写成必填，而请求模型接受空字符串，
  空查询会把整库列出来。现在 `query` 或至少一个 `tags` 必须给出（`provide a non-empty
  query or at least one tag`），目录的 `required` 改为 `[]` 并在字段说明里写清这条联合约束。
- **浏览模式的 `reason` 说了真话**：无关键词也无时长目标时，排序其实是 `footage_id`，
  原来却写 `listed by duration fit`。现在分三种：命中词 / 只有时长契合 / 按 id 排序。
- **素材资产复用键加上 `library_key`**：原本只按 `footage_id`，换库后同 id 会复用上一
  个库的字节与许可。改按 `(library_key, footage_id)` 复用。
- **`segments` 有上限**：`EditToolRequest.segments` 加 `max_length=64`——N 段等于 N 个
  ffmpeg 输入加一条 filtergraph，无上限会把写错的请求变成卡住的 worker。
- **蒙太奇的测试补上它存在的理由**：新增一竖一横、25/30fps 混剪，断言输出统一为
  320×180；另补窗口越界拒绝、夹取记录、跨库不复用、窗口数上限、空查询拒绝的测试。

## [1.0.4] - 2026-11-25

### Added

- **增强类工具**（P5，工具目录 26 → 29，全部本地 FFmpeg 实现）：
  - `ffmpeg_color_grade`（新能力类 `color_grading`）：五个命名预设 + 强度旋钮，
    `eq` + `colorbalance` 滤镜链。
  - `ffmpeg_loudness_normalize`（新能力类 `audio_processing`）：`loudnorm` 到目标 LUFS
    （默认 -16），视频流直接 copy 不重编码。
  - `ffmpeg_picture_in_picture`（挂既有 `video_composition`）：第二路视频缩放后
    overlay 到底板，五档位置 + 缩放比 + 边距，保留底板音轨。
  - 三个操作走既有 `edit-tools` 端点：`EditOperation` 新增三个值，
    `EditToolRequest` 新增六个可选字段；调用记录与产物 producer 按操作映射到
    对应目录工具（审计可指认到具体工具）。
  - 修复 `_parse_filter_names` 在 ffmpeg 9 下解析不出任何滤镜的既有缺陷
    （ffmpeg 9 改了 `-filters` 输出格式，旧规则只解析出图例行）。
  - 门禁新增工具目录钉值检查（第 25 节 +1 项，总项数 420 → 421 / 424 → 425）。
  - 无新表、无迁移、无新端点、无新错误码。

## [1.0.3] - 2026-11-23

### Added

- **选择器可解释化**（P4，`selector_version` 1.0 → 1.1）：
  - 打分重组成七个可解释维度：任务契合 / 输出质量 / 控制能力 / 可靠性 / 成本 / 延迟 / 连续性；
    每条候选新增 `dimension_scores`（七键）、`strongest_dimension`、`dimension_weights`，
    出现在工具候选、执行计划选项与决策日志候选里。
  - **重组只分组、不改值**：默认权重下七维加权和与旧六键总分逐位相等，排序与选择结果不变；
    旧 `score_breakdown` 六键原样保留（兼容承诺）。
  - `dimension_weights` 可按 run 配置，权重 0 关闭维度（信号仍算出，供审计对照）；未知键忽略。
  - 新维度 `continuity`：run 声明 `continuity_provider`（+90）或 `continuity_providers`（按能力 +45）
    即可与已选供应商保持一致；不声明恒为 0。
  - run-board 决策面板的工具选择摘要显示最强维度（中文）。

## [1.0.2] - 2026-11-16

### Added

- **渲染前承诺校验**（P3，`pre_render_check.v1`，新错误码 `pre_render_check_not_acknowledged`）：
  - 合成前把「计划声称的」与「素材能支撑的」对一遍，六个信号全部从既有产物推导，不引入新模型：
    静态图镜头占比、平均镜头时长、镜头意图缺失比例、文字承载比例、重复构图比例、镜头数 / 目标时长比。
  - 存在 **critical** 信号（如静态图为主却声称运动画面）时 `/compose` 返回 **409** 并附全部证据；
    显式带 `accept_quality_risk: true` 重发同一请求才放行。warning 只提示、永不拦截。
  - 每次尝试落一份 `pre_render_check` 产物（`blocked` / `confirmed_with_risk` / `pass`），被拦的尝试也留证据；
    确认接受风险会写进决策日志（新类别 `pre_render_risk`，人工裁决置信度留空）。
  - 宽松取字段、缺数据不误报：产物给不出结论时不出信号、不拦截——证据缺失不能伪造冲突。
  - 错误码目录 28 → **29**；无新表、无迁移；后台合成 job 走同一闸门，被拦时 job 失败且不自动重试。

## [1.0.1] - 2026-11-09

### Added

- **三条素材剪辑流水线**（`talking_head` / `podcast_repurpose` / `cinematic`）：
  - 与 `source_clip_factory` 共用 ingest → analysis → clip_selection → edit → export 内核，差别在**选片判据**：真人出镜看「观点完整 + 开头钩子 + 口误密度」，播客音频看「片段能否独立成立 + 金句密度」，情绪剪辑看「情绪契合 + 画面强度 + 节拍贴合」。
  - `podcast_repurpose` 把转写列为**必需**能力：没有真实转写就选不出有意义的片段，占位转写会让该阶段失败，而不是产出空剪辑。
  - `cinematic` 把调色列为**可选**能力，缺失时计划记录平色、不假装已调色；`final_review` 的审核项包含「声称运动为主、实际多为静态图」的对照。
  - 目录从 7 条变为 10 条（1 条 production、1 条 draft、8 条 beta）。不新增表、不新增迁移、不新增工具目录条目，已有 7 条流水线的定义未动。
  - 后续批次（渲染前承诺校验、选择器可解释化等）见 `docs/CAPABILITY_GAP_PLAN.md`。
- **决策审计日志**（`GET /api/runs/{run_id}/decision-log`，新表 `run_decisions`，migration `20261109_0023`）：
  - 记录四类选择：工具选择（系统）、审核裁决（人）、质量降级接受（人）、首次付费确认（人）。每条带 `chosen` / `candidates` / `confidence` / `rationale`，即「选了什么、放弃了什么、差距多大、为什么」。
  - 被跳过与被阻塞的能力同样落库：`blocked` / `skip_optional` 的条目才是「为什么这条片子没有背景音乐」的答案。
  - `confidence` 是**分数差距**（`score_margin` / `uncontested`），不是概率；人工裁决一律为空——审核人给的是结论，不是偏好排序。
  - 读语义：默认按 `(category, subject)` 去重（当前相信什么），`include_history=true` 返回全部追加（中途改过什么主意），`category=` 只收窄条目、不影响分类清单；`count` / `total` / `truncated` 三个字段让被 `limit` 截断的读取明确说自己被截断。只有一个 `GET`，因为能被编辑的记录不是证据。
  - 新增表 1 张、迁移 1 个（upgrade → downgrade → upgrade 往返已验证）；既有端点、字段、错误码一字未动，OpenAPI 从 124 path / 156 operation 变为 125 / 157。
- **供应商密钥可在页面上维护**（`/settings`）：
  - 新增一个 HTML 页面，把已有的 `/api/provider-credentials` 列表、新增、更新、启停、可用性检查、加密托管全部搬到浏览器里，不必再手写 curl。
  - 页面照抄工具目录里的变量名（`DASHSCOPE_API_KEY` / `ELEVENLABS_API_KEY` / `KLING_ACCESS_KEY`），避免「名字填错但不报错」这一类静默故障。
  - **不改任何 JSON 契约**：页面是 `include_in_schema=False` 的 HTML 路由（与 `/dashboard`、`/team` 同类），端点、字段、错误码一字未动。
  - 这次改动暴露了一条本来就成立、但过去只能从代码读出来的事实：库内凭据**优先于** `.env`，且 api 与 worker 都是每请求 / 每轮重建 store，所以**保存即生效，不需要重启**。停用一条凭据后，下一轮工具目录立刻把它降级为 `unavailable`。

### Fixed

- **文档：示例地址不再自相矛盾**。README（中英双语）里的每一条请求示例统一为 compose 暴露的宿主机端口 `http://localhost:18080`，并在首次出现处标明「`make api` 直接在本机跑仍是 `8080`」；同时补上 CLI 的连接地址解析顺序（`--base-url` > `S2V_BASE_URL` > 本地配置，`s2v config set base-url` 一次写入）。此前示例混用 `8080`，照抄连不上 compose 起的服务。`sdk/*/README.md` 与 `docs/VERSIONS.md` 同步。

## [1.1.0] - 2026-10-13

V1.1 能力补齐里程碑（`docs/V1.1_CAPABILITY_PLAN.md`）完整落地（T93–T97）。
**这是兼容性承诺（`docs/API_STABILITY.md`，ADR-006）生效后的第一个次版本**：
本节全部为**增量**变更——新增端点、新增可选请求字段、新增错误码、目录扩充；
稳定面的既有形状一字未动。**从 `1.0.0` 升级不需要任何集成方改动**，只需重建 api 镜像
（部署侧需将 migration 升至 `20261012_0022`）。

### Added

- 媒体分析高级项（T93）：
  - `media_analysis_report.v1` 的 `scenes` 由「整段一个窗口」升级为 FFmpeg 场景检测产出的**精确镜头边界**（每条带 `detection_method` / `confidence` / 检测阈值；检测不可用时回退整段条目并写明原因）。
  - 每个源资产报告新增 `scene_cut_count` / `scene_cuts` / `scene_detection_threshold` / `scene_boundary_count` / `audio_energy`（分窗 RMS 响度时间线与静音/响亮分段）。
  - `media_summary` 新增 `scene_cut_count` / `scene_boundary_count` / `audio` 块 / `transcript_engine`，且 `has_transcript` 改为反映真实转写状态。
  - `video_analysis_brief` 新增 `clip_planning_inputs.scene_boundary_available`；`scene_boundary_detection_pending` 限制只在确实没有边界时出现。
  - ASR 转写：新工具 `dashscope_asr`（qwen3-asr-flash，复用既有 `DASHSCOPE_API_KEY`，不引入新 provider）。转写需要 `provider_options.asr.audio_url` 指向引擎可达的音频；不可用时 `transcript.status` 仍为 `unavailable` 并记录具体原因。
  - `POST /api/runs/{run_id}/media-analysis` 请求体新增 5 个可选开关：`detect_scenes` / `scene_threshold` / `analyze_audio` / `audio_window_seconds` / `transcribe_audio`（全部默认开启，不传即获得完整分析）。
- 两条新 pipeline（T94，均为 `beta`）：
  - `localization_dub`：输入视频 → 转写分析 → 本地化方案（目标语言 / 术语表 / 配音选角 / 口型策略）→ 翻译配音稿 → 配音生成 → 重合成 → 导出。
  - `hybrid_story`：用户素材权威 + AI 补充素材——故事大纲明确「用户素材 / AI 补充」切分，素材接入、补充生成后混合合成。
  - 新增 3 个 artifact schema：`localization_plan.v1` / `dubbing_manifest.v1` / `story_outline.v1`；`spoken_script.v1` / `shot_list.v1` / `source_asset_manifest.v1` 补充占位负载许可（占位形如 `{"stage_key", "status": "placeholder"}`，与 `edit_plan.v1` 等既有 manifest 类一致；真实负载校验不变）。
  - `GET /api/pipelines` 目录 5 → **7** 条；Web 工作台下拉与标签同步。
- 列表受控排序（T95）：
  - 六个分页列表端点新增可选 `sort` 查询参数：`GET /api/audit-logs` / `/api/idempotency-keys` / `/api/api-keys` / `/api/webhooks` / `/api/webhooks/{id}/deliveries` / `/api/external-integrations`。
  - 语法：逗号分隔多字段，`-` 前缀降序（如 `sort=status,-created_at`）；每个端点声明允许排序的字段白名单与文档化默认序。
  - 未知字段、主键 `id`、重复字段、空 token 一律 **422 `validation_error`**，不静默回退服务器默认序。
  - 末尾隐式追加主键作决胜键，offset 分页在非唯一排序键上不再漏行 / 重行；`sort=-created_at` 与不传参数（含并列顺序）完全一致。
  - **不传 `sort` 时行为与旧版字节级相同**——这是纯增量、向后兼容的变更。
- 用户名密码登录与可撤销会话（T96）：
  - 新端点：`POST /api/auth/login`、`POST /api/auth/logout`（吊销当前会话，幂等）、
    `GET /api/auth/session`（自省），以及 `POST /api/users/{user_id}/password`
    （设置 / 更换登录密码，`member:manage` 租户级；设新密码会使该用户既有会话立即失效）。
  - 会话令牌形如 `Bearer s2v_sess_<handle>.<secret>`；明文只在登录响应出现一次，
    存储只留查询前缀 + 混入 `API_KEY_PEPPER` 的 SHA-256 摘要（轮换 pepper 会同时作废
    API key 与登录会话，仍是单一紧急开关）。TTL 默认 72 小时（`SESSION_TTL_HOURS` 可调）。
  - 密码散列用标准库 `hashlib.scrypt`（逐哈希随机盐，成本参数内嵌在存储串中，升级无需迁移）；
    未设密码的用户不能登录，既有身份路径不受影响。
  - 身份优先级：**API key → 登录会话 → 受信头 → 默认 actor**。不出示任何凭据的请求行为
    与 `1.0.0` 完全一致。错误码目录 26 → **28**（新增 `auth_invalid_credentials` / `session_invalid`）。
  - 维护模式豁免 `/api/auth`：维护窗口停的是租户写，不是「证明你是谁」。
  - migration `20261012_0022`（`users` 加 `password_hash` / `password_updated_at` 两列 +
    新表 `user_sessions`），全库 35 → **36** 张表。
- 租户隔离收敛（T97）：
  - 新增 app 级租户守卫：路径寻址的资源（项目 / run / 资产 / 任务 / 工具调用 / 评审 / 品牌 /
    样式 / 集合 / 凭据 / webhook / 团队 / 用户等 18 类 id）必须属于调用方租户，否则返回与
    「资源不存在」**完全相同**的 404（同状态、同信封、同文案）——不泄露存在性。
  - 登录会话与嵌入令牌身份按各自租户比较；嵌入令牌的 project/run 钉定语义不变。
  - 项目子资源创建（品牌套件 / 样式预设 / 资产集合 / 集合条目 / run）继承父项目租户；
    项目创建跟随调用方租户。单租户部署行为与 `1.0.0` 一致。
  - `GET /api/projects` 与 `GET /api/provider-credentials`（含单个读取）此前不按租户过滤，
    现已收敛；这两个列表在 `1.0.0` 是多租户下的已知信息泄露面。

### Changed

- `scenes[].detection_method` 在场景检测产出时取值为 `ffmpeg_scene_detection`（此前恒为 `ffprobe_full_asset_interval_sampling`）。按 `detection_method` 做分支的调用方需要兼容两种取值；`video_analysis_brief` 的 `candidate_windows[].basis` 同步跟随。
- 工具目录 25 → 26（`dashscope_asr`，其 fallback 为既有 `local_transcript_placeholder`）。

## [1.0.0] - 2026-10-12

V1.0 完整生产版。不新增能力，把已能运行的系统变成**可以对外承诺**的系统。

### Added

- `docs/API_STABILITY.md`：稳定面 / 实验面划分、兼容规则表、弃用流程（ADR-006）。
- `docs/RELEASE_CHECKLIST.md`：发布前清单、回归基线、回滚触发条件。
- `examples/`：三条端到端示例（`curl` / Python SDK / TypeScript SDK）。
- `tests/test_release.py`：把版本与契约冻结写成断言。
- 部署门禁新增第 25 节「发布契约冻结」（只走 HTTP）。

### Changed

- `info.version` 与 `app_version` 由 `0.9.0` 抬至 **`1.0.0`**。这是一次**承诺生效**而非行为变更：
  稳定面的形状不变，变的是「可否无公告改动」的答案。

### Compatibility

- 无端点增删、无字段增删、无错误码增删、无 migration、无新依赖、无新环境变量。
- 既有集成方**无需任何改动**即可升级到 `1.0.0`。

## [0.9.0] - 2026-10-12

V8 规模化运行与企业治理版（T86–T90）。

### Added

- **V8.5 Deployment**（T90）：`GET /api/deployment` 部署姿态自省；**维护模式**（开关存
  `deployment_settings` 而非 `.env`，只停写不停读，`/api/deployment*` 与 `/api/provider-callbacks*`
  两条写豁免）；生产 compose `docker-compose.prod.yml`；K8s 部署模板 `infra/deploy/k8s/`；
  `scripts/backup.sh` / `scripts/restore.sh`；`scripts/deployment_preflight.py`；`docs/DEPLOYMENT.md`。
  新表 `deployment_settings`（`20261012_0021`）。权限键 `deployment:read` / `deployment:manage`；
  错误码 `maintenance_mode`（503，`retryable = true`）。
- **V8.4 Security**（T89）：provider 密钥落盘加密（`encrypted_secrets` + AES-256-GCM 的
  `SecretBox`，`SECRET_ENCRYPTION_KEY` 为空即关闭）；5 条 `provider-credentials*` 端点由开放改为
  `provider:manage` 受控；供应商回调加 HMAC 签名校验；上传编码长度 / 大小 / 类型 / 魔数四道检查；
  资产签名链接 TTL 夹取与生产默认密钥拒签。新表 `encrypted_secrets`（`20261012_0020`）。
  新依赖 `cryptography>=43`。
- **V8.3 Quota / Billing**（T88）：团队周期配额（`calendar_month` / `rolling_30d` / `lifetime`，
  窗口在读取时算）+ 硬/软闸门 + 单 run 一次性豁免；用量归因 `usage_ledger_entries → runs →
  projects.team_id`。新表 `team_quotas` + `projects.team_id`（`20261012_0019`）。
- **V8.2 Observability**（T87）：`/metrics`（免鉴权、不进 OpenAPI）；`LOG_FORMAT=json` 与
  `X-Request-Id`；`GET /api/projects/{id}/observability` 四视图面板。
- **V8.1 Worker Scaling**（T86）：`background_jobs` 增加队列 / 优先级 / 租约 / 退避列
  （`20261010_0018`）；worker 支持 `--role`；可重试失败自动指数退避、耗尽进死信并可 requeue；
  RUNNING 超时收割。

### Changed

- OpenAPI `info.version` 由 `0.8.0` 抬至 `0.9.0`。
- 5 条 `provider-credentials*` 端点由免鉴权改为需要 `provider:manage`（**破坏性**：未持该权限的
  调用方会开始收到 403）。

## [0.8.0] - 2026-10-11

V7 SDK 与平台嵌入版（T80–T84）。

### Added

- **HTTP API v1 契约**（T80）：统一失败信封 `{"detail": {code, message, ...}}`、稳定错误码目录
  `GET /api/error-codes`、幂等键（`Idempotency-Key` + 重放标记）、`Page[T]` 分页、OpenAPI 每个
  operation 声明错误响应模型。
- **Python / TypeScript SDK**（T81）：`s2v` / `s2v-client`，可插拔 Transport，自动幂等键。
- **Webhook**（T82）：`GET /api/webhook-events` 事件目录；事务性 outbox；`X-S2V-Signature`
  签名（HMAC-SHA256，时间戳在签名串内）；指数退避、`abandoned` 可重投、连续失败自动停用。
- **可嵌入工作台**（T83）：无状态签名令牌、上下文钉定、双层 scope 裁剪。
- **CLI**（T84）：`s2v` 命令行，退出码 `0/1/2/3/4` 为脚本契约。

### Changed

- OpenAPI `info.version` 由 `0.6.0` 抬至 `0.8.0`（V6 同期发布的 0.7.0 见下）。

## [0.7.0] - 2026-10-10

V6 Web Studio 与团队协作版（T74–T79、T85）。

### Added

- 审核体系（T74）：审核请求 / 决策 / 评论 / 由「要求修改」派生的待办。
- 风险闸门（T75 / T76）：provider 降级不得静默；预算预留与首次付费确认。
- 资产库（T78）：集合、来源与授权、从 run 沉淀、复用到 run。
- 团队与权限（T79）：团队 / 成员 / 项目成员 / 审计流水 / 权限矩阵。
- 审核附件（T85，V6.6）：审核请求 ↔ 资产挂载。

## [0.6.0] - 2026-10-09

V5 高质量合成与渲染版。

### Added

- 合成与渲染管线：渲染配置、画布渲染、质量门禁、发布包。

## [0.5.0]

V4 素材理解与创意规划版。

### Added

- 素材理解（媒体分析）与创意规划（proposal）。

## [0.4.0]

V3 多 Pipeline 产品矩阵版。

### Added

- 四条 pipeline：`avatar_spokesperson`、`animated_explainer`、`source_clip_factory`、`screen_demo`。

## [0.3.0]

V2 Provider 与 Tool 生态版。

### Added

- provider adapter、工具契约、能力预检、fallback 评分、凭证管理。

## [0.2.0]

V1 生产级编排内核版。

### Added

- Pipeline DSL、artifact schema、manifest action、run 状态机、成本与用量账本、错误分类。

## [0.1.0]

V0 MVP 闭环版。

### Added

- 第一个可用闭环：脚本 → 规划 → 生成 → 合成，一个口播广告 pipeline 与 Web 工作台雏形。
