# 墨核 MoCore

> 私有化部署的长篇网文写作智能体 —— 把「八环节流水线 + 四本账 + 门控」装进你自己的 NAS。

墨核 MoCore 是一套可以跑在 **NAS（飞牛 fnOS / 群晖 / Unraid 等）/ Docker / 本地** 的小说写作软件：
书稿以纯文本（Markdown + YAML + JSONL）存在你自己的目录里，手机、平板、电脑浏览器打开的都是同一份；
模型 API 完全自选（OpenAI 兼容 / Anthropic / Ollama 本地），不绑定任何云服务。

> 当前状态：**v1.0 已齐（M0–M7）：M0 骨架 + M1 模型与流水线底座 + M2 开书五环节 + M3 章节四环节 + M4 四本账（记忆库）+ M5 门控收尾与导出 + M6 规则包可编辑 / 快照备份 / PWA + M7 一键推进 / TXT 旧稿导入 / 手动新增章节**——模型服务（服务商增删改查、Key 加密、连通性测试与模型发现、任务路由）、模型网关（OpenAI 兼容 / Anthropic / Ollama 流式）、五个开书环节（构思 → 深化构思 → 人物种子 → 分卷架构 → 章目录）、章节四环节（章框架 → 初稿 → 审查 → 定稿，逐章推进 + 章节工作区）、门控 G01–G11 全部落地（含 G07 结构废片、G10 人名一致软提示）、四类锚点锁定、四本账（人物 / 事实 / 伏笔 / 摘要）的定稿归纳 → 待确认 → 确认 / 驳回 → 注入后续章节上下文与记忆库页面，全书 / 单章 TXT、单章 Markdown 导出，内置规则包可在界面逐份改写（写入数据目录覆盖同名内置），作品级 zip 快照可随时创建 / 恢复 / 删除，以及可「添加到主屏幕」的 PWA（离线只缓存前端壳，接口与书稿永远直连你的 NAS）；一键推进（单步 / 自动确认连续写到指定章数，遇门控拦截 / 熔断 / 出错自动暂停）与 TXT 旧稿导入（按「第 N 章」自动切章作为新书续写，可手动新增章节接着写）——v1.0 的完整闭环已走通。
>
> **M9 已落地（滚动分章）**：章目录阶段改为「分章规划」——一次只排接下来 30 章一批（第 1–30 章 → 第 31–60 章 → …），确认后写入章节目录，本批全部定稿后再排下一批；「卷级期待清单」（≤ 5 行）挪到分卷架构阶段一并产出。第 2 批起自动带上上一批交接、上批末 5 章、最近定稿章结尾与四本账已确认条目。旧版全书章目录与 TXT 导入项目保持 legacy 模式，不迁移、行为不变（详见 `docs/06-滚动分章设计.md`）。
>
> **M10 已落地（正文直接改）**：产物卡头「✎ 直接改」进入直改模式，点任意段落 / 列表项 / 引用块原地编辑，不改上下文、不跳底部；选区工具条的「✎ 直接改」可直接打开选区所在段落并预选原选区文字；「✎ 编辑全文」保留为整章重写兜底。失焦或 ⌘/Ctrl+Enter 自动保存，保存后 6 秒内可撤销（撤销同样产生新 rev）；每次保存 `rev + 1` 并自动重跑门控，不调用模型、不消耗额度。已确认的初稿 / 审查 / 定稿 / 书级产物也允许直接改，保存后保持 `confirmed`，门控只提示不回退；当前产物有未应用的 AI 修改清单时先提示应用或清空，避免 rev 冲突。
>
> **v1.1 起（M8 已落地）**：局部打磨（划词工具条 → 右侧停靠面板「💬 讨论 / ✏️ 改写 / 📋 修改清单」→ 改好的片段先攒进清单 → 「应用全部」一次写盘，版本号只 +1、门控只重跑一次；桌面停靠不遮正文、手机底部抽屉；讨论走「审查」路由、改写走「定稿」路由）+ 章节工作区「🔊 朗读」（浏览器内置 Web Speech API，不消耗模型额度）。模型网关修复：DeepSeek 思考模式 `max_tokens` 按官方默认给足（high 64K / max 128K），长环节（章目录等）不再因思维链耗尽 8K 额度而报「模型没有返回任何正文」；空输出报错按 `finish_reason` 区分原因并给出下一步建议。

## 能做什么

- **三条长篇线路**：爽感线 / 质感线 / 情感女频线，各自独立的规则包与字数、节奏参数
- **八环节流水线**：构思 → 深化 → 人物种子 → 分卷 → 分章规划（章目录，每批 30 章）→ 章框架 → 初稿 → 审查 → 定稿，每步停在「待确认」
- **四类锚点**：文风锚定卡 / 人物基准 / 主线方向 / 伏笔边界
- **四本账**：人物 · 事实 · 伏笔 · 摘要，定稿回写、待确认才注入
- **程序门控**：G01–G11（初稿前置硬门、错章、空壳框架、薄章、熔断、钩子重复……）
- **模型路由**：首次启动预置 DeepSeek（Key 自填）为默认路由，可按任务换成任意模型或本地 Ollama
- **NAS 优先**：单容器 + 单数据卷 `/data`，`docker compose up -d` 一条命令；书稿目录默认 `/data/novels`
- **局部打磨**：选中正文一段即可「讨论」或「改写」；多处改写攒进「修改清单」，一次「应用全部」写回（版本号只 +1、门控只重跑一次）；面板桌面停靠右侧、手机底部抽屉
- **正文直接改**：卡片头「✎ 直接改」点段落原位编辑，失焦自动保存 + 6 秒撤销；选区工具条也能直接落在所选段落；已确认产物可改且保持确认状态；不调用模型
- **语音朗读**：章节工作区一键朗读当前产物（浏览器内置语音，不耗 token；音色随设备）

## 文档

| 文档 | 内容 |
|---|---|
| [docs/01-调研分析与产品需求文档.md](docs/01-调研分析与产品需求文档.md) | 糖糖写作拆解、8 个开源对标、PRD（FR 清单、线路参数、门控阈值、验收标准、排期） |
| [docs/02-技术方案设计.md](docs/02-技术方案设计.md) | 架构、技术选型、部署（含飞牛 fnOS）、数据目录、流水线引擎、模型网关、REST/SSE API |
| [docs/03-UI设计规范.md](docs/03-UI设计规范.md) | 设计 Tokens、七个页面线框、组件规范、响应式与文案 |
| [docs/04-UI高保真原型.html](docs/04-UI高保真原型.html) | 单文件可交互原型（浏览器直接打开） |
| [docs/05-飞牛NAS部署指南.md](docs/05-飞牛NAS部署指南.md) | 飞牛 fnOS 部署指南：界面版 / SSH 源码构建两条路线、首次配置、5 分钟冒烟验收清单、FAQ、反代 HTTPS（含界面粘贴版 [fnos-compose.yml](docs/fnos-compose.yml)） |
| [docs/06-滚动分章设计.md](docs/06-滚动分章设计.md) | 章目录改为每批 30 章滚动分章的设计与实现（M9） |
| [docs/07-直接编辑设计.md](docs/07-直接编辑设计.md) | 正文原位直改、选区快捷入口、编辑全文兜底、撤销与已确认产物编辑规则（M10） |
| [docs/08-多端打包指南-Windows与飞牛.md](docs/08-多端打包指南-Windows与飞牛.md) | Windows 桌面端（Tauri 2 + PyInstaller）与飞牛 fnOS 应用（fnpack .fpk）的打包、构建、安装与验证清单（M11） |

## 已实现

### M0 工程骨架

| 模块 | 说明 |
|---|---|
| 首次初始化 | 访问首页进入 `/setup`：创建管理员（用户名 ≥ 2 位，密码 ≥ 8 位）、确认书稿目录；同时写入 `providers.yaml`（预置 `pv_deepseek`，Key 待填）与 `routes.yaml`（10 条默认任务路由） |
| 登录态 | Cookie `mc_session`（HttpOnly、SameSite=lax、30 天），密码 PBKDF2-SHA256 24 万次迭代存储 |
| 书架 | 作品卡片（按线路配色封面、线路/状态标签、章数·字数、当前阶段与进度条）、“一句话开新书”入口、空态、骨架屏 |
| 新建作品 | 书名可留空（未填则为「未命名作品」）、一句话脑洞、三线路选择（爽感 / 质感 / 情感女频） |
| 存储设置 | 查看数据目录 / 书稿目录 / 磁盘占用，修改书稿目录（持久化到 `<data>/app.yaml`，校验可写；已建作品不自动搬迁） |
| 数据落地 | 每部作品一个目录 `<books_dir>/prj_xxxxxx/`：`project.yaml` + `anchors/ stages/ chapters/ ledger/ snapshots/ exports/ .mocore/`；全局设置与自定义规则覆盖在 `<data_dir>/settings/`、`<data_dir>/rules/`；SQLite（WAL）只存用户与会话 |
| 前端 | Vue 3 + TypeScript + Vite + Pinia + vue-router；构建产物由后端同源托管（SPA 回退），手机/平板/桌面自适应 |
| 容器 | 多阶段 Dockerfile：Node 22 构建前端 → Python 3.12 运行；单卷 `/data`，端口 8787，带健康检查 |

### M1 模型服务与「构思 → 深化」流水线

| 模块 | 说明 |
|---|---|
| 模型服务管理 | `/settings/models`：服务商卡片（协议、Base URL、Key 掩码、模型 chips）、新增 / 编辑 / 删除（被路由引用时拒绝并提示）；内置 DeepSeek / Kimi / 通义千问 / 豆包 / 智谱 / MiniMax / OpenAI / Anthropic / Ollama 模板，模型可手填或自动发现。DeepSeek 模板为官方当前 `deepseek-flash`（V4.1 Flash）/ `deepseek-v4-pro`（V4 Pro），Base URL `https://api.deepseek.com`，1M 上下文 / 384K 输出，支持思考与非思考模式；旧版 `deepseek-chat` / `deepseek-reasoner` 配置首次启动自动迁移 |
| API Key 加密 | AES-256-GCM，密文 `enc:v1:` + 随机 nonce，AAD 绑定 `provider:{id}`；主密钥取 `MOCORE_MASTER_KEY`（base64 32 字节），未设置则自动生成 `<data>/settings/.master_key`（0600）；界面与日志只出现掩码 `sk-****abcd` |
| 连通性测试 / 模型发现 | 测试连接返回可用状态与耗时；OpenAI 兼容走 `/models`（不支持时退化为 1-token 对话探测），Ollama 走 `/api/tags`，Anthropic 走 1-token 探测 |
| 任务路由 | `[统一模型]` / `[按任务精细分配]` 一键切换；10 个任务（构思、深化、人物种子、分卷架构、章目录、章框架、初稿、审查、定稿、摘要）各自可选服务商 + 模型；DeepSeek 服务商可按任务设思考模式（默认（思考·高）/ 非思考 / 思考·高 / 思考·最高，对应官方 `thinking.type` 与 `reasoning_effort: high / max`）；改完即保存，校验服务商/模型存在 |
| 模型网关 | 统一异步流式接口：OpenAI 兼容（`/chat/completions`，解析 `delta.content` 与 `reasoning_content` 思考流）、Anthropic（`/v1/messages`）、Ollama（`/api/chat` NDJSON）；**DeepSeek 对齐官方当前接口**：按任务发送 `thinking: {type: enabled/disabled}` 与 `reasoning_effort: high|max`（思考模式下不传 temperature）；首 token 前对 429 / 5xx / 网络错误自动重试 2 次 |
| 规则包 | `backend/app/rules/builtin/`：构思、深化各含 1 份通用 + 3 条线路（爽感 / 质感 / 情感）规则文件，深化另带文风锚定卡规范；生成时按「通用 → 线路 → 文风卡规范」拼成系统提示词。同名文件若在 `<data_dir>/rules/` 有自定义覆盖，则优先读自定义（M6） |
| 工作台 | `/projects/:id/workspace`：九环节步进器 + 三栏（作品信息与四锚点 / 产出流 / 记忆库概览：四本账计数、待确认数与「打开记忆库」入口）；流式输出实时渲染 Markdown，思考过程只显示字数不入稿；生成中可随时停止；产物卡分「未开始 / 生成中 / 待确认 / 被拦截 / 已确认」五态；底部输入框写修改意见即带上一版产物重做；已确认产物折叠展示可展开全文 |
| G01 深化缺项门控 | 深化产物必须具备故事核四问、红海检测、书名与简介、前三章方向、文风锚定卡五个小节且正文 ≥ 200 字，缺项则停在「被拦截」，不能确认，只能重新生成或提修改意见补齐 |
| 文风锚定卡 | 深化构思确认时自动把「文风锚定卡」小节内容写入 `anchors/style.md`（带 locked_at / rev 头信息），左侧锚点区显示「已锁定」 |
| 书稿落地 | `<书稿目录>/prj_xxxxxx/stages/01-idea.md`、`02-concept.md`（YAML frontmatter：stage / title / status / rev / model / updated_at / word_count）；状态在 `.mocore/pipeline.json`（与产物文件自动对账）；每次生成追加 `.mocore/usage.jsonl`（token、耗时、字数） |

### M2 开书五环节：人物种子 → 分卷架构 → 章目录

| 模块 | 说明 |
|---|---|
| 人物种子（`03-seeds.md`） | 主角卡（不变特征 / 可变表现）、核心配角（1–3 位）、对手与压力、人物关系张力；确认后把「主角卡 + 核心配角」锁定为人物基准 `anchors/characters.md` |
| 分卷架构（`04-plan-volumes.md`） | 分卷总览（表格：卷号 / 卷名 / 章节范围 / 预估字数 / 定位）、每卷目标、卷末高潮、主线方向（一句话主线 + 阶段目标）、伏笔边界（可埋伏笔 + 禁止提前泄露）、卷级期待清单（≤ 5 行）；确认后锁定 `anchors/mainline.md` 与 `anchors/foreshadow.md`，并写出 `stages/06-plan-expectations.md`（`source: plan_volumes`） |
| 分章规划 / 章目录（`05-plan-chapters.md`，M9 滚动分章） | 一次只排 30 章一批：本批目标、分章规划（逐章 `第 N 章 标题｜一句话看点｜章末钩子类型`，必须恰好连续覆盖本批 `start–end`；可含 `### 第 X 卷 卷名`）、看点分布、批次交接；当前批镜像到 `stages/05-plan-chapters.md`，每批存档 `stages/chapter-plans/batch-NNN_SSSS-EEEE.md`，批次清单 `.mocore/chapter_batches.json`；确认后本批才写入章节目录，第 2 批起带上一批交接 / 上批末 5 章 / 最近定稿章结尾 / 四本账；旧版全书目录与 TXT 导入保持 legacy 原行为 |
| G02 规划缺项门控 | 分卷架构：六个必填小节（含卷级期待清单）+ 正文 ≥ 300 字 + 期待清单非空且 ≤ 5 行；分章规划批次：四个必填小节 + 正文 ≥ 600 字 + 恰好连续覆盖本批 30 章、每章三段齐全、钩子 ∈ 悬念/悬置/反转/情绪/期待/危机；legacy 章目录仍按旧门控（≥ 400 字 + 期待清单 ≤ 5 行）→ 不通过停在「被拦截」，不能确认 |
| 环节前置与两步确认 | 每个环节需先确认最近一个前序环节才能开始（分卷架构确认后才排章目录）；已确认环节只读，待确认 / 被拦截环节可继续修改 |
| 手动编辑产物 | 产物卡头「✎ 直接改」段落原位编辑（失焦自动保存 + 6 秒撤销；不调用模型），选区工具条「✎ 直接改」直接定位所选段落；「✎ 编辑全文」改整篇 Markdown 兜底。所有状态（含已确认）都可编辑：已确认保存后保持 `confirmed`，门控只提示不回退；保存走 `rev` 乐观锁（冲突保留编辑内容），版本号 +1 并自动重跑门控 |
| 规则包 | 新增 `character_seed_*`、`plan_volumes_*`、`plan_chapters_*` 各 1 份通用 + 3 条线路规则（共 12 份，累计 21 份）；生成时自动附上已确认的前置产物（深化 / 人物种子 / 分卷） |
| 四类锚点全部落地 | 文风锚定卡（深化确认）、人物基准（人物种子确认）、主线方向与伏笔边界（分卷架构确认），工作台左栏实时显示「已锁定」状态；`GET /pipeline` 返回 `anchors` |
| 工作台通用化 | 九环节步进器前五步全部可点；产物卡按「未开始 / 生成中 / 待确认 / 被拦截 / 已确认」五态渲染；Markdown 渲染补齐表格与逐行换行（分卷表格、逐章目录不再挤成一段） |

### M3 章节四环节：章框架 → 初稿 → 审查 → 定稿

| 模块 | 说明 |
|---|---|
| 章节索引 | `.mocore/chapters.json`（version 2）只收录「已确认批次」与手工新增章节（`batch_no` / `source`）：滚动模式在确认每批分章规划时 `merge_batch_items` 追加该批（第 1 批 1–30、第 2 批 31–60…），未确认批次不进目录也不阻塞已规划章节；legacy 仍在确认章目录时解析 `05-plan-chapters.md` 全量重建；每章一个目录 `chapters/0001-碎玉牌/`，内含 `frame.md`、`draft.md`、`review.md`、`final.md` 与 `meta.yaml` |
| 章框架（`chapter_frame`） | 本章目标 / 承接上章 / 场景节拍 / 冲突与阻碍 / 转折与兑现 / 章末钩子 / 伏笔与回收 / 出场人物 + `本章对应规划：第 N 章《标题》`；**G04** 错章、**G05** 空壳框架（缺节或不足 300 字）拦截 |
| 初稿（`draft`） | 按已确认的章框架 + 四个锚点 + 上一章结尾写正文；**G03** 初稿前置硬门（框架未确认或未过 G04/G05 直接 409 不调模型）、**G06** 薄章（爽感 1800 / 质感 2500 / 情感 2200 非空白字）、**G09** 软拦截（本章钩子与前两章都相同 → 黄牌提示但不拦确认） |
| 审查（`review`） | 审稿人视角：钩子兑现、节奏、人物走形、锚点冲突，给出定稿修改建议（不拦门控，低温度 0.3） |
| 定稿（`finalize`） | 带审查报告修订初稿产出定稿；**G11** 定稿字数不得少于初稿；确认后写入 `final.md` 并把书稿的章数 / 字数同步到 `project.yaml`（书架实时可见） |
| G08 熔断 | 同一章同一环节同一门控连续 3 次失败 → 状态转 `needs_human`（熔断），停止再调模型；手动编辑补齐并通过门控，或修改意见重做通过后解除 |
| 章节工作区 | `/projects/:id/chapters/:no`：左侧章节目录（按卷分组、定稿 / 进行中 / 未开始圆点）、顶部四环节步进器与上一章 / 下一章、中栏产物卡五态 + 门控 / 熔断 / 软拦截提示 + 修改意见 + 手动编辑、右栏本章看点 / 规划钩子 / 邻章与本章记忆库（定稿后一键归纳账本、条目确认 / 驳回 / 重新确认、打开记忆库，窄屏在主栏底部给入口）；工作台点击章节环节或「进入章节工作区 →」直达，定稿后给「下一章」按钮 |
| 规则包 | 新增 `chapter_frame_*`（通用 + 3 线路）、`draft_*`（通用 + 3 线路）、`review_*`（通用 + 3 线路）、`finalize_common`，共 13 份（累计 34 份）；章节上下文 = 本书信息 + 本章规划（看点 / 钩子 / 上下一章）+ 四个锚点 + 环节素材（上一章结尾 600/800 字、框架、初稿、审查报告），修改重做时再附上一版产物与作者意见 |
| 温度策略 | 章框架 0.7 / 初稿 0.95 / 审查 0.3 / 定稿 0.6；`usage.jsonl` 每行多带一个 `chapter` 字段 |

### M4 四本账（记忆库）

| 模块 | 说明 |
|---|---|
| 四本账存储 | 每部作品 `ledger/` 下四个 JSONL：`characters.jsonl`（人物：姓名 / 别名 / 身份 / 阵营 / 不变特征 / 可变表现 / 当前状态 / 关系 / 首次与最近出场章 / 状态）、`facts.jsonl`（事实：主体 · 谓语 · 客体 / 发生章 / 有效或作废 / 标签 / 备注）、`foreshadows.jsonl`（伏笔：名称 / 埋下章 / 隐藏·待收·已收·放弃 / 预计回收章 / 回收方向 / 禁泄信息 / 回收章）、`summaries.jsonl`（章节摘要：事件 / 人物变化 / 主线推进 / 伏笔处理 / 章末钩子）；每行一条 JSON、原子写，条目带 `confirm`（pending / confirmed / rejected）、`origin`（extract / manual）、`source_chapter` 与取代关系 `supersedes` / `superseded_by` |
| 定稿后归纳 | 章节定稿确认后，在章节工作区右栏点「从本章定稿归纳账本 →」：用「章节摘要」任务的模型（温度 0.2）+ 新增规则包 `summary_common.md`（累计 35 份），读定稿正文、人物基准、已登记人物名单、已有伏笔与已摘要章节，输出一份 JSON 增量（人物 / 事实 / 伏笔 / 本章摘要）落为**待确认**；非 JSON 输出返回 422 且不落任何条目；重做归纳时先清掉本章上次未确认的归纳条目，已确认或已驳回的不会重复建议；`usage.jsonl` 记 `stage: ledger` |
| 待确认 → 确认 / 驳回 | 只有**已确认**的条目会进入后续章节上下文，待确认与已驳回的不注入；确认 / 驳回 / 重新确认均幂等；确认摘要时另写出 `chapters/NNNN-标题/summary.yaml`；记忆库页支持编辑（走 `PATCH`）、删除（前端两段式确认）、「＋ 手动新增」（人物 / 事实 / 伏笔 / 摘要，手动新增直接生效） |
| 取代规则 | 同名人物 / 同名伏笔或同章摘要出现新确认条目时，旧条目自动挂 `superseded_by`（不再生效），新条目记 `supersedes`；删除取代者会恢复旧条目的有效性；上下文只取「已确认且未被取代」的条目 |
| 上下文注入 | 章节生成（章框架 / 初稿 / 审查 / 定稿）时自动追加「## 记忆库」块：人物卡 ≤ 12 行、有效事实最近 15 条、待收伏笔 ≤ 10 条、最近 3 章摘要，只取来源章早于当前章的条目（手动条目视为全书通用）；SSE `meta` 事件带 `ledger: {characters, facts, foreshadows, summaries}` 计数；当前章未确认前，`context_block` 不含本章条目 |
| 记忆库页面 | `/projects/:id/ledger`：四个账本页签（总数 + 待确认圆点）、关键词搜索（人名 / 关键词 / 章号，防抖）、确认态筛选（全部 / 待确认 / 已确认 / 已驳回）、顶部显示「待确认 N」与归纳所用「章节摘要」模型、条目卡按账本类型展示字段与来源（第 N 章归纳 / 手动录入 · 时间 · 已被取代）、操作确认生效 / 驳回 / 重新确认 / 编辑 / 删除，窄屏自适应 |
| 章节与工作台接入 | 章节工作区右栏显示待确认数、四本账计数、归纳入口（定稿未确认时提示、未归纳时按钮、已归纳显示待确认数 + 重新归纳）、本章条目列表与确认 / 驳回 / 重新确认、底部「打开记忆库 →」；工作台右栏显示全书四本账计数与待确认数 + 入口 |

### M5 MVP 收尾：G07 结构废片 / G10 人名一致 / TXT 导出

| 模块 | 说明 |
|---|---|
| G07 结构废片（程序规则） | 初稿 / 定稿都跑：① 流程话术（「以下是本章正文」「写作思路」「本章小结」「作为 AI」「如需调整」「（约 2000 字）」等）；② 提纲式（正文里 `##` / 列表 / 「第 N 拍」「场景一」类行 ≥ 4 且占比 ≥ 30%）；③ 无成段场景（最长段落 < 80 字且段落中位数 ≤ 28 字或段落 ≥ 10）；④ 残句（≥ 10 字却无句末标点的段落 ≥ 4 且占比 ≥ 35%）→ 任一项命中即拦截（可计入 G08 熔断），提示重出整章；初稿里 G07 先于 G06 判定（提纲 / 流程话术先按结构废片退回） |
| G07 轻量模型判定 | 程序规则通过但有「疑似信号」（短段偏多 / 句末标点收尾率低 / 最长段 80–120 字 / 疑似提纲行）时，用「审查」任务的模型（温度 0，`max_tokens 300`，**强制关闭思考**避免思维链占满额度）按新增规则包 `g07_judge_common.md`（累计 36 份）判一次，输出 `{"pass": bool, "reasons": [...]}`；判 `false` → G07 拦截（消息标「轻量模型判定」）；判定器报错 / 解析失败 / 路由未配置一律放行，不因判定器故障卡作者；`usage.jsonl` 记 `stage: g07_judge`。正常正文不触发判定调用 |
| G10 人名一致（软提示） | 初稿 / 定稿检查两类问题：① 疑似未登记人名——带说话 / 动作提示（说 / 道 / 冷笑 / 皱眉 / 低头…）的 2–3 字人名出现 ≥ 2 次，且不在「已登记人名」里（人物基准 `anchors/characters.md` 的姓名 + 已确认且未被取代的账本人物姓名与别名），自动排除身份称呼（管事 / 执事 / 长老 / 弟子…）与副词、常用词；② 已登记为死亡 / 失踪的人物（账本 `status`）在更后面的章节正文里再次出现 → 提示。不硬拦：状态仍是「待确认」，章节页黄色软提示条列出全部提示（`gate.notices`），可直接确认 |
| 软提示共存 | 同一环节可同时给出 G09（钩子重复）与 G10（人名一致）：`gate` 取第一条软提示（保持既有语义），`gate.notices` 列出全部；章节页逐条渲染黄色软提示条（「写修改意见改正人名」/「写修改意见换个钩子」+ 直接确认说明） |
| 全书 TXT 导出 | `GET /api/projects/{id}/export/txt`：只导出已定稿（`finalize` 已确认）的章节，按章号排序；格式为 `《书名》` + `全书 N 章 · 共 M 字` + 每章 `第 N 章 标题` 单独成行、正文去掉 Markdown 一级标题行；响应带 `Content-Disposition: attachment`（RFC 5987 中文文件名），同时在 `<书稿目录>/prj_xxxxxx/exports/` 留一份 `<书名>-全书.txt` 副本；没有定稿章节时 409 |
| 单章导出 | `GET /api/projects/{id}/export/chapters/{no}?format=txt|md`：`txt` 为投稿格式（`第 N 章 标题` + 正文），`md` 为定稿原文（Markdown，带 `# 第 N 章 标题`）；同样在 `exports/` 留副本（`第0001章-标题.txt / .md`）；未定稿 409、不在章目录 404、格式不支持 422 |
| 前端导出入口 | 工作台顶栏「导出全书 TXT」（有定稿章节才可点，成功后 toast 提示文件名）；章节页顶栏「导出本章 TXT」（定稿后才可点），定稿产物卡展开后另有「导出本章 TXT / 导出本章 MD」；下载走 `fetch` + Blob（`src/download.ts`，按 `filename*` 保存中文文件名，失败 toast 显示后端原因） |

### M6 v1.0（一）：规则包可编辑 / 快照备份 / PWA

| 模块 | 说明 |
|---|---|
| 规则包自定义覆盖 | 读取顺序：`<data_dir>/rules/<同名文件>` 优先，否则用内置 `app/rules/builtin/<同名文件>`；删掉覆盖文件即恢复内置。只影响被改的那一份（例如只改爽感线初稿，不影响质感线 / 情感女频线或其它环节），下一次生成 / 修订立即生效。`GET /api/rules` 列出 36 份规则包（按环节排序，带标题、线路、是否已自定义、大小、更新时间、自定义目录），`GET /api/rules/{name}` 返回当前内容与内置原文，`PUT /api/rules/{name}` 保存（必须第一行是 `# 标题`，非空且 ≤ 30000 字；与内置一致视为恢复内置并删覆盖文件），`DELETE /api/rules/{name}` 恢复内置；`name` 只接受内置文件名，其余（含路径穿越）一律 404 |
| 规则包页面 | `/settings/rules`（书架顶栏「规则包」、模型服务页顶栏「规则包」可进）：左侧按环节分组列出 36 份（线路、文件名、已自定义徽标），右侧 Markdown 编辑器 + 字数计数 + 有未保存修改提示 / 撤销修改 / 保存自定义 / 恢复内置（两步确认），切换规则包时丢弃未保存改动并 toast 提示 |
| 快照备份（服务） | `app/services/snapshots.py`：把 `project.yaml`、`anchors/ stages/ chapters/ ledger/`、`.mocore/pipeline.json · chapters.json · usage.jsonl` 打包成 `<书稿目录>/snapshots/snap-YYYYMMDD-HHMMSS.zip`（重名加 `-02` 序号），索引写 `.mocore/snapshots.json`（id / 文件 / 时间 / 备注 / 大小 / 文件数 / 定稿章数与字数）；每个作品最多保留 30 份，超出自动删最旧的（连同文件）。恢复时先把 zip 解到临时目录并校验条目（拒绝绝对路径 / `..` / 盘符），再整体替换书稿目录内容，保留 `snapshots/`、`exports/` 与索引本身；损坏的 zip 返回 422 |
| 快照接口 | `GET /api/projects/{id}/snapshots`（新的在前，带 `exists`、`max`）· `POST /api/projects/{id}/snapshots`（`{note?}`，201）· `POST /api/projects/{id}/snapshots/{snap_id}/restore`（返回 `{snapshot, project}`）· `DELETE /api/projects/{id}/snapshots/{snap_id}`；不存在 / 非法 id 404，作品不存在 404 |
| 快照页面 | `/projects/:id/snapshots`（工作台顶栏「快照」进入）：顶部说明条 + 备注输入 + 「创建快照」；列表卡片显示备注（未填显示「未填写备注」）、已定稿章数与字数、时间、快照 id、大小与文件数；「恢复此快照」（两步确认，红字提示会覆盖当前书稿）与「删除」（两步确认）；空状态有引导文案；恢复成功后直接用返回的作品信息刷新标题与列表 |
| PWA | `frontend/public/`：`manifest.webmanifest`（墨核 MoCore / 墨核、standalone、`start_url` 与 `scope` 为 `/`、背景 `#f3eee3`、主题 `#1f1d1a`、192 / 512 / maskable 512 图标）、`icons/`（朱砂「墨」印图标 192 / 512 / maskable-512 / apple-touch-icon 180）、`sw.js`（`mocore-shell-v1`：预缓存 `/`、`/index.html`、manifest 与图标；导航请求网络优先、断网回退缓存壳；`/assets/` 与图标缓存优先运行时回填；**`/api/` 一律直连网络不缓存**；`activate` 清旧版本缓存）；`index.html` 补 manifest / theme-color / apple-touch-icon / iOS 独立应用 meta；`src/main.ts` 仅生产构建注册 Service Worker |
| 离线降级 | 断网打开已缓存的前端壳时：`api()` 统一抛「无法连接墨核服务…」可读提示；路由守卫放行到登录页并显示黄色离线提示条 + 「重试连接」按钮，恢复联网后重试可继续登录 / 回到书架（书稿与生成必须联网，不做离线编辑） |

### M7 v1.0（二）：一键推进 / TXT 旧稿导入 / 手动新增章节

| 模块 | 说明 |
|---|---|
| 一键推进（服务） | `app/services/auto.py`：`next_step` 按当前状态找出下一个可执行步骤——先开书五环节（构思 → 深化构思 → 人物种子 → 分卷架构 → 章目录），确认完再按章目录顺序逐章走四环节（章框架 → 初稿 → 审查 → 定稿）；返回 `{kind, stage, name, chapter, chapter_title, status, action}`，`action ∈ generate / await_confirm / blocked / needs_human / busy`；滚动分章模式下全部已规划章节定稿后返回下一步 `{kind:"stage", stage:"plan_chapters", batch:{no,start,end,range_label}, status:"pending", action:"generate"}`（排下一批），`max_chapters` 在排下一批前同样生效，步骤事件带 `batch`。`prepare_auto` 校验：同一作品同时只允许一次推进（内存锁 `_running`，SSE 流 `finally` 释放），`max_chapters` 取 1–20，下一步已被拦截 / 熔断 / 正在生成 / 已全部定稿时直接 409。不引入 tasks 任务队列表与 token 预算；四本账不自动归纳（每章定稿后到章节页右栏手动「从本章定稿归纳账本」） |
| 一键推进策略 | `auto_confirm=false`（默认）：只生成下一个待做步骤，产出后停在「待确认」等作者确认；门控拦截 / 熔断 / 模型错误同样停下；若下一步本就是「待确认」则 0 步直接停。`auto_confirm=true`：门控通过的环节 / 章节自动确认，连续推进直到本次定稿 `max_chapters` 章停（`chapters_done`）或 `completed / blocked / needs_human / busy / error / max_steps`（步数上限 `max(40, max_chapters*6+10)`）；已处于 awaiting_confirm 的步骤在自动模式下直接确认后继续；只按本次新定稿章数计上限（开书五环节不计入）。每章定稿发 `chapter_done`（`no / title / word_count / finalized_total / finalized_this_run`） |
| 一键推进接口 | `GET /api/projects/{id}/auto/next` → `{next, all_done, project, running}`；`POST /api/projects/{id}/auto/advance` body `{auto_confirm?: bool=false, max_chapters?: int=1}` → SSE：`meta` → 每步 `step_start{index,kind,stage,name,chapter,chapter_title}` → `delta` / `thinking` / `gate` → `step_done{status: awaiting_confirm\|blocked\|needs_human\|error, word_count, gate, message?}` →（自动确认时）`confirmed` → `chapter_done` → 最后 `stop{reason: awaiting_confirm\|completed\|chapters_done\|blocked\|needs_human\|busy\|error\|max_steps, message, next, project, steps, finalized_this_run}`；`max_chapters` 越界 422，作品不存在 404，正在推进 / 已被拦截 / 熔断 / 已全部定稿 409。每一步照常写产物、过门控、锁锚点、记 `usage.jsonl` |
| 一键推进界面 | 工作台顶栏「⚡ 一键推进」按钮（章节卡片里也有入口）→ `components/AutoAdvanceModal.vue`：打开先读 `/auto/next` 显示下一步与状态；两种模式单选（单步：生成下一处停下等你看 / 自动确认：一路往下写 + 本次最多定稿 1–20 章）；开始后实时列出每一步（①②… 开书·环节 / 第 N 章《标题》·环节 + 字数 + 状态）并显示当前输出的尾部；结束后展示结果条（本次推进完成 / 已生成等待确认 / 被门控拦截 / 触发熔断 / 全书已全部定稿 / 已手动停止 等）与「关闭 / 完成」，结束时静默刷新工作台并聚焦到该看的环节。已全部定稿、下一步被拦截 / 熔断 / 正在生成时禁用开始并说明原因 |
| TXT 旧稿导入（服务） | `app/services/importer.py`：请求用 JSON + base64（`content_b64`，不依赖 multipart），单文件上限 20 MB、最多 3000 章；解码顺序 UTF-16（带 BOM）→ UTF-8（含 BOM）→ GB18030；切章规则：行首「第 N 章 / 第N章 / 第二章 / 第 3 章 标题 / 第 2 章：标题 / 序章 / 序言 / 楔子 / 引子 / 序幕 / 尾声 / 后记 / 终章 / 番外一…」，标题行 ≤ 40 字且不以句末标点结尾；普通章没写标题记为「无题」；章节按出现顺序重新编号 1..N；空章跳过并给 warnings；开头 ≥ 50 字的非章节文字作为「序章」插入，不足 50 字忽略（提示「开头 N 字的书名 / 简介信息已忽略」） |
| TXT 导入结果 | 导入时创建新作品（`as_new`：书名默认取文件名可改、选一条线路、一句话脑洞可留空），每章写 `chapters/NNNN-标题/final.md`（`status: confirmed`、`edited: manual`、`source: txt-import`，计入字数），开书五环节与每章四环节在 state 里全部标为 `confirmed`（`skipped: imported`），`plan_chapters` 合成「章目录（导入自旧稿）」产物，`project.yaml` 更新 `status: writing`、`current_stage: chapter_frame`、`chapter_count`、`word_count` 并记录 `imported_from{filename, encoding, chapters, word_count, imported_at}`；作品摘要接口带 `imported_from`。导入后即可导出全书 / 单章 TXT 与 MD，也可继续写（`/auto/next` 指向下一章的章框架） |
| TXT 导入接口 | `POST /api/projects/import-txt/preview` body `{filename, content_b64}` → `{filename, suggest_name, encoding, size, chapter_count, word_count, chapters[前 12 章 {no,title,word_count}], more_chapters, preamble_chars, warnings}`；`POST /api/projects/import-txt` body `{filename, content_b64, name, genre_line, idea}` → `{project, imported{filename, encoding, chapters, word_count, warnings, chapter_titles[前 5]}}`；空内容 / 非法 base64 / 没有章节标题 / 线路非法 422 |
| TXT 导入界面 | 书架顶栏「导入 TXT」与空书架「导入 TXT 旧稿」→ `components/ImportTxtModal.vue`：选择或拖入 TXT → 预览显示编码 / 大小 / 章数 / 字数、前 12 章列表与 warnings → 填书名（默认建议名）、一句话脑洞（可留空）、选线路 → 导入后回书架，卡片带「旧稿导入」标签；工作台左栏显示「来源：TXT 旧稿导入 · N 章」，并说明开书五环节已随旧稿跳过 |
| 手动新增章节 | `POST /api/projects/{id}/chapters` body `{title, point?, hook?}` → 201 `{item, chapters}`：要求「章目录」已确认（否则 409）；标题去 `｜` 与换行后 1–60 字（否则 422），新章号 = 当前最大章号 + 1，卷号沿用最后一章；追加进章节索引（`batch_no: 0`，rolling 为 `source: manual`、legacy 为 `legacy`）；legacy 仍在 `05-plan-chapters.md` 末尾追加「第 N 章 标题｜看点｜钩子」一行（不改章目录状态与版本号），rolling 不改写当前批次产物，下一批自动跳过已占用章号。章节页左栏「章节目录」右侧「＋ 新增章节」弹窗（标题 / 本章看点 / 章末钩子），新增后自动跳到新章的章框架页——导入旧稿后可「导入 → 新增一章 → 一键推进 / 逐环节续写」 |
| 导入 / 已完成态界面 | 导入作品或已确认但没有产物文件的环节（导入跳过的构思 ~ 分卷架构）：工作台与章节页显示「已随旧稿导入跳过」卡片并引导查看定稿 / 进入章节工作区，不再提供「重新生成」；已确认环节的「开始〈环节〉」按钮统一置灰；章节目录卡片在全部定稿时显示「全书 N 章已全部定稿 ✓」并提示可导出全书或新增章节继续写 |

### M8 局部打磨与语音朗读

| 模块 | 说明 |
|---|---|
| 局部讨论 / 改写 / 批量应用（服务） | `app/services/polish.py` + `app/api/polish.py`，前缀 `/api/projects/{id}/polish`。`POST /discuss`（SSE 多轮，body `{target, stage, chapter_no?, selected_text, messages}`）、`POST /rewrite`（SSE，body `{target, stage, chapter_no?, selected_text, instruction, reference?}`，只输出替换片段并清理代码围栏 /「改写后：」前缀）、`POST /apply`（body `{target, stage, chapter_no?, base_rev?, edits?: [{selected_text, revised_text}], selected_text?, revised_text?}`，`edits` 优先并兼容旧单条字段 → `{artifact, applied, replaced: [{start, end, old, new}]}`；空清单 422、>100 条 422、任一条定位 / 校验失败整批不落盘并提示「第 N 条」）。`target=stage` 覆盖开书五环节产物，`target=chapter` 覆盖章节四环节产物。讨论 / 改写只读不落盘；「应用全部」才写盘（版本号只 +1、门控只重跑一次） |
| 选区定位与批量回写 | 先把 Markdown 压成「渲染后文本 + 原文下标映射」（去 `**`、标题、列表、引用、代码围栏标记，链接留文字，表格转空格），把渲染文本里的选区反查回原文区间（精确子串 → 归一后匹配 → 去空白匹配）；边界切在成对标记中间时自动扩到整对标记；定位失败 422 提示重新选择。批量应用时 `locate_selection(raw, selected, start_at)` + `_locate_free` 在已占用区间之外依次定位（同一句话出现多次按顺序各落各位），全部校验通过后按 `start` 倒序替换，只调一次 `save_manual_edit`：版本号 +1、重过门控、`edited: manual`；已确认产物保持已确认，待确认 / 被拦截产物按门控结果转 `awaiting_confirm` / `blocked`；`base_rev` 过期 409「产物已被更新，请刷新后再应用改写」 |
| 路由与用量 | 不新增任务路由（仍 10 条）：讨论复用「审查」`review`，改写复用「定稿」`finalize`；温度 0.7 / 0.8，`max_tokens` 由 `llm.completion_max_tokens` 计算（非思考取模型上限与 8192 的较小值；DeepSeek 思考模式按官方默认 high 64K / max 128K，不超过模型上限）；思考模式按该路由配置生效；每次调用追加 `.mocore/usage.jsonl`（`action: polish_discuss / polish_rewrite`，章节带 `chapter`） |
| 划词工具条 | `components/SelectionToolbar.vue` + `composables/useSelectionPolish.ts`：正文选区 ≥2 字后浮出「已选 N 字 · 💬 讨论 · ✏️ 改写 · ✕」；始终贴着选区浮出：桌面默认在选区上方（顶部放不下翻到下方），手机默认在选区下方（避开系统选区菜单），长选区以视口内最后一个可见行为锚点；按下工具条期间保住选区 |
| 局部打磨面板 | `components/PolishingPanel.vue`：**桌面（≥1024px）停靠正文右侧栏位**（不遮正文，原右栏让位；`.ws-body.has-panel` 208 / 1fr / 388，≤1279 为 196 / 1fr / 360），**手机（<1024px）底部抽屉 90dvh + 遮罩**。三个页签：「💬 讨论」多轮流式问答（可停止、思考字数、「按这条建议改写 →」带入参考与要求）；「✏️ 改写」要求 + 6 个快捷 chips + 流式生成 + 原文 / 改写对照 + 「✓ 采用改写，加入清单」/ 重新生成 / 放弃；「📋 清单」逐条原文 / 改写（长文可展开）+ 撤销，底部「应用全部（N 处）· 第 A 版 → 第 A+1 版」。409 给「刷新正文」（清单保留重试），422 标红「第 N 条」；产物卡头「✎ 局部打磨」按钮切换面板并显示待应用角标；面板打开时可继续划词切段 |
| 修改清单与离开保护 | 清单按产物键隔离保存（工作台按环节 id、章节页按 `章节号:环节`），切环节 / 切章 / 关面板不丢；同一选区再次采用覆盖旧条目；离开页面前 `beforeunload` + 路由守卫确认；应用成功后关闭面板、清空清单并 toast 新版本号；打开面板时章节页自动暂停朗读 |
| 语音朗读 | `components/TtsPlayer.vue` + `src/text.ts`：纯前端调用 `window.speechSynthesis`（Web Speech API），不调用模型、不上传正文；`markdownToPlain()` 去 Markdown 标记，`splitForSpeech()` 按段落 → 句 → 逗号切 ≤110 字朗读块（规避 Chrome 长句截断）；固定底部播放条（当前文本 / 第几块·共几块 / ⏮ ▶⏸ ⏭ ⏹ / 语速 0.8–1.8× / 中文音色下拉 / 关闭）；语速与音色存 `localStorage`，切换环节 / 章节自动停止；不支持的环境显示降级提示。入口：章节工作区产物卡头「🔊 朗读 / 🔇 关闭朗读」（读者可听章框架 / 初稿 / 审查 / 定稿）；打开局部打磨面板时自动 `pause()` |

接口（均在 `/api` 下，交互文档：`http://localhost:8787/api/docs`）：

- 基础：`GET /api/health` · `GET /api/setup/status` · `GET /api/meta`
- 认证：`POST /api/auth/setup` · `POST /api/auth/login` · `POST /api/auth/logout` · `GET /api/auth/me`
- 作品：`GET /api/projects` · `POST /api/projects` · `GET /api/projects/{id}` · `PATCH /api/projects/{id}` · `DELETE /api/projects/{id}?confirm=<书名>`
- 设置：`GET /api/settings/storage` · `PUT /api/settings/storage`
- 模型服务：`GET /api/models/templates` · `GET/POST /api/models/providers` · `PATCH/DELETE /api/models/providers/{id}` · `POST /api/models/providers/{id}/test` · `POST /api/models/providers/{id}/discover` · `GET/PUT /api/models/routes`
- 流水线：`GET /api/projects/{id}/pipeline` · `GET/PUT /api/projects/{id}/stages/{stage}` · `POST /api/projects/{id}/stages/{stage}/generate`（SSE 流式；`plan_chapters` 滚动模式的 `action` 支持 `next` / `next_batch` / `revise`）· `POST /api/projects/{id}/stages/{stage}/confirm`（`stage` 支持 `idea`、`concept`、`character_seed`、`plan_volumes`、`plan_chapters`）
- 滚动分章：`GET /api/projects/{id}/chapter-plans`（`{mode, batch_size, batches, active, next_range, planned_total}`）· `GET /api/projects/{id}/chapter-plans/{batch_no}`（单批存档正文预览）
- 章节：`GET /api/projects/{id}/chapters`（章目录 + 每章四环节状态 / 是否定稿）· `POST /api/projects/{id}/chapters`（手动新增一章：`{title, point?, hook?}`，201）· `GET /api/projects/{id}/chapters/{no}`（单章详情 + 邻章）· `GET/PUT /api/projects/{id}/chapters/{no}/stages/{stage}` · `POST /api/projects/{id}/chapters/{no}/stages/{stage}/generate`（SSE 流式）· `POST /api/projects/{id}/chapters/{no}/stages/{stage}/confirm`（`stage` 支持 `chapter_frame`、`draft`、`review`、`finalize`）
- 四本账（记忆库）：`GET /api/projects/{id}/ledger`（四类计数与待确认总数）· `GET /api/projects/{id}/ledger/{kind}`（`kind` 支持 `characters`、`facts`、`foreshadows`、`summaries`；`?confirm=&q=&chapter=` 过滤，返回条目与计数）· `POST /api/projects/{id}/ledger/{kind}`（手动新增）· `PATCH/DELETE /api/projects/{id}/ledger/{kind}/{item_id}` · `POST /api/projects/{id}/ledger/{kind}/{item_id}/confirm` · `POST /api/projects/{id}/ledger/{kind}/{item_id}/reject` · `GET /api/projects/{id}/chapters/{no}/ledger`（本章条目与计数）· `POST /api/projects/{id}/chapters/{no}/ledger/extract`（从本章定稿归纳账本）
- 导出：`GET /api/projects/{id}/export/txt`（全书 TXT 下载）· `GET /api/projects/{id}/export/chapters/{no}?format=txt|md`（单章 TXT / Markdown 下载）
- 规则包：`GET /api/rules`（列出 36 份与是否已自定义）· `GET /api/rules/{name}` · `PUT /api/rules/{name}`（保存自定义覆盖）· `DELETE /api/rules/{name}`（恢复内置）
- 快照：`GET /api/projects/{id}/snapshots` · `POST /api/projects/{id}/snapshots` · `POST /api/projects/{id}/snapshots/{snap_id}/restore` · `DELETE /api/projects/{id}/snapshots/{snap_id}`
- 一键推进：`GET /api/projects/{id}/auto/next`（下一步与是否已全部定稿）· `POST /api/projects/{id}/auto/advance`（SSE 流式；`{auto_confirm?: false, max_chapters?: 1}`）
- 旧稿导入：`POST /api/projects/import-txt/preview`（预览切章结果）· `POST /api/projects/import-txt`（导入为新作品）
- 局部打磨：`POST /api/projects/{id}/polish/discuss`（SSE 讨论：`{target, stage, chapter_no?, selected_text, messages}`）· `POST /api/projects/{id}/polish/rewrite`（SSE 局部改写：`{target, stage, chapter_no?, selected_text, instruction, reference?}`）· `POST /api/projects/{id}/polish/apply`（批量应用：`{target, stage, chapter_no?, base_rev?, edits: [{selected_text, revised_text}]}`，兼容旧单条 `selected_text` + `revised_text`；返回 `{artifact, applied, replaced: [...]}`）

### M11 多端打包（Windows 桌面端 / 飞牛 fnOS 应用）

| 模块 | 说明 |
|---|---|
| 桌面模式后端 | `MOCORE_DESKTOP=1`：默认只绑定 `127.0.0.1`；自动建 `local` 本机管理员并免登录（Cookie 登录流程保留给 NAS/Docker）；数据目录默认 `%APPDATA%\MoCore`，书稿默认 `文档\MoCore\novels`；`/api/setup/status` 与 `/api/health` 返回 `desktop` |
| Windows 桌面端 | Tauri 2 壳（`desktop/`）：随机空闲端口拉起 PyInstaller onedir sidecar（`mocore-server`，内含后端 + 前端 dist + 内置规则）→ 轮询 `/api/health` → 从内嵌启动页跳到本机服务（`?desktop=1`，禁用 Service Worker）；单实例、外链走系统浏览器、启动失败错误页、退出/崩壳自动结束 sidecar；NSIS 安装包（currentUser，中文安装界面） |
| sidecar 冻结 | `backend/mocore_server.py` 冻结入口（日志写 `<数据目录>/logs/server.log`、stdin 管道父进程监听）；`mocore-server.spec` + `scripts/build_sidecar.py`（Linux 验证 85.7MB，排除 IPython/pandas 等误收大包） |
| 飞牛 fnOS 应用 | `fnos/mocore/` 标准 fnpack 项目：manifest（`service_port=${wizard_port}`、`checkport=true`、`os_min_version=1.2.1200`）、向导（端口 8787 可改 / 卸载保留或删除数据）、桌面入口 `mocore.Application`、`docker-project` 单容器 compose（`${TRIM_UID}:${TRIM_GID}` 非 root、`${TRIM_PKGVAR}/data:/data`、`TZ=${TRIM_SYS_TIMEZONE}`）、9 个生命周期脚本（status 幂等 `compose up -d` 让端口变更生效；安装回调建数据目录；卸载仅清空内容） |
| 构建与发布 | `scripts/build_fnos.sh`（fnpack 1.3.4，签名 / `--nosign` 调试包）；GitHub Actions `build-desktop-windows.yml`、`build-fnos.yml`（Windows 安装包、ghcr 镜像、fpk artifact / Release）；构建与真机验收清单见 `docs/08-多端打包指南-Windows与飞牛.md` |

## 快速开始（Docker / NAS）

```bash
cp .env.example .env          # NAS 用户把 MOCORE_HOST_DATA 改成自己的目录
docker compose up -d --build
curl http://localhost:8787/api/health
# {"status":"ok","name":"mocore","version":"0.1.0","books_dir_writable":true}
```

- 浏览器打开 `http://<NAS地址>:8787`，首次进入引导页创建管理员并确认书稿目录；之后同一局域网/反代下的任何设备打开都是同一份书稿
- 书稿目录：容器内 `/data/novels`（默认），初始化时或在书架右上角「存储」里可改
- 模型 Key 主密钥：默认自动生成在 `/data/settings/.master_key`（与 `/data` 同卷备份即可）；也可用环境变量 `MOCORE_MASTER_KEY` 传入 base64 编码的 32 字节密钥。主密钥丢失后已保存的 Key 需重新填写
- 国内构建慢时，在 `docker-compose.yml` 的 `build.args` 里打开 `NPM_REGISTRY` / `PIP_INDEX_URL` 镜像源
- **飞牛 NAS（fnOS）用户**：按 [docs/05-飞牛NAS部署指南.md](docs/05-飞牛NAS部署指南.md) 操作（不想碰 SSH 就用文中的「界面部署」路线，粘贴 [docs/fnos-compose.yml](docs/fnos-compose.yml)）
- **Windows 桌面端 / 飞牛应用包（fpk）**：见 [docs/08-多端打包指南-Windows与飞牛.md](docs/08-多端打包指南-Windows与飞牛.md)（Tauri 2 + PyInstaller sidecar 的 NSIS 安装包；fnpack 1.3.4 的 `.fpk`；含 CI 与真机验收清单）

## 本地开发

```bash
# 后端（终端 1）
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
MOCORE_DATA_DIR=./data uvicorn app.main:app --port 8787 --reload

# 前端（终端 2，热更新，/api 代理到 8787）
cd frontend
npm install
npm run dev          # http://localhost:5173
```

- 不跑前端 dev server 时：`cd frontend && npm run build`，后端会自动托管 `frontend/dist`
- 后端测试：`cd backend && pytest -q`

## 仓库结构

```text
.
├── README.md
├── Dockerfile              # 多阶段：node 构建前端 → python 运行
├── docker-compose.yml
├── .env.example
├── backend/                # FastAPI 后端（Python 3.12）
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py         # 入口：/api 路由、静态托管、SPA 回退
│   │   ├── core/           # config.py（数据目录/书稿目录）、security.py（哈希/会话）、crypto.py（Key 加解密）
│   │   ├── db.py / deps.py # SQLite（users、sessions）与鉴权依赖
│   │   ├── api/            # auth / projects / settings / models / pipeline / chapters / ledger / export / rules / snapshots / auto / importer / polish / meta
│   │   ├── rules/builtin/  # 内置规则包：idea_* / concept_* / character_seed_* / plan_volumes_* / plan_chapters_* / chapter_frame_* / draft_* / review_* / finalize_common / summary_common / g07_judge_common / style_card（36 份）
│   │   └── services/       # bootstrap / projects / storage / model_store / llm / rules / pipeline / chapters / ledger / export / snapshots / auto / importer / polish
│   └── tests/              # test_m0.py（骨架）、test_m1.py（模型 + 构思/深化）、test_m2.py（五环节 + G02 + 锚点）、test_m3.py（章节四环节 + G03–G06/G09/G11 + G08 熔断）、test_m4.py（四本账归纳 / 确认驳回 / 取代 / 上下文注入）、test_m5.py（G07 结构废片 / G10 人名一致 / TXT·MD 导出）、test_m6.py（规则包覆盖 / 快照备份 / PWA 资源）、test_m7.py（一键推进 / 新增章节 / TXT 导入）、test_m8.py（局部打磨：选区定位容错 / 讨论 / 改写 / 应用回写 / 修改清单批量与原子性）
├── frontend/               # Vue 3 + TS + Vite + Pinia + PWA
│   ├── public/             # PWA：manifest.webmanifest / sw.js / icons（墨印 192 · 512 · maskable · apple-touch）
│   └── src/
│       ├── api.ts / router.ts / meta.ts / ledger.ts / download.ts / text.ts（Markdown 转纯文本 + 朗读切块）/ stores/auth.ts
│       ├── views/          # SetupView / LoginView / ShelfView / WorkspaceView / ChapterView / LedgerView / ModelsView / RulesView / SnapshotsView
│       └── components/     # NewProjectModal / ImportTxtModal / StorageModal / ProviderModal / AutoAdvanceModal / SelectionToolbar / PolishingPanel / TtsPlayer / MdView
├── desktop/                # Windows 桌面端：Tauri 2 壳（src-tauri/）+ 图标 + 启动页资源；sidecar 由 scripts/build_sidecar.py 产出并放到 src-tauri/binaries/
├── fnos/mocore/            # 飞牛 fnOS 应用（fnpack 项目：manifest / wizard / config / cmd / app/docker/docker-compose.yaml）
├── scripts/                # build_sidecar.py（PyInstaller 冻结 + 拷贝）、build_fnos.sh（fnpack 打包）
├── mocore-server.spec      # PyInstaller onedir 规格（后端 + frontend/dist + 内置规则）
└── docs/                   # 产品需求 / 技术方案 / UI 规范 / 高保真原型 / 多端打包指南
```

M0–M10 已交付，**v1.0 完整闭环 + 局部打磨（修改清单）/ 语音朗读 + 滚动分章 + 正文直接改**：开书五环节 + 章节四环节 + 四本账 + G01–G11 门控 + 全书 / 单章导出 + 规则包可编辑 + 快照备份 + PWA + 一键推进 + TXT 旧稿导入与续写 + 手动新增章节 + 划词讨论 / 局部改写 / 修改清单批量应用 + 章节朗读 + 分章规划（每批 30 章滚动）；后端 33 个测试通过（`pytest`），前端 `vue-tsc` + `vite build` 通过。下一步 v1.1：暗色、用量统计、路由回退、Git 快照。

## 路线图

| 阶段 | 目标 | 内容 | 预估 |
|---|---|---|---|
| M0 骨架 ✅ | 能跑起来 | 仓库、Docker 镜像、健康检查、登录、书架、新建作品、数据目录 | 1 周 |
| M1 模型与构思 ✅ | 能配模型、能出构思和深化稿 | 模型服务管理、Key 加密、连通性测试/模型发现、任务路由、模型网关（OpenAI 兼容 / Anthropic / Ollama 流式）、构思 → 深化两环节（SSE、确认/修改意见重做、G01 门控、文风锚定卡锁定）、工作台与模型设置页 | 已完成 |
| M2 开书五环节 ✅ | 从一句话脑洞到章目录 | 人物种子、分卷架构、章目录、G02 门控、四类锚点全部锁定、手动编辑产物、工作台通用化 | 已完成 |
| M3 章节四环节 ✅ | 走通一章从框架到定稿 | 章框架、初稿、审查、定稿、章节工作区、章节索引与目录、G03–G06 / G08 / G09 / G11、13 份章节规则包 | 已完成 |
| M4 四本账（记忆库） ✅ | 定稿回写、确认后注入后续章节 | 人物 / 事实 / 伏笔 / 摘要四个 JSONL 账本、定稿后归纳（`summary` 任务 + `summary_common.md`）、待确认 / 确认 / 驳回 / 手动新增 / 编辑 / 删除、同名取代、上下文注入块与 `meta.ledger`、记忆库页 `/projects/:id/ledger`、章节右栏与工作台右栏接入 | 已完成 |
| M5 门控收尾与导出 ✅ | MVP（v0.1）收尾 | G07 结构废片（程序规则 + 轻量模型判定 + G08 熔断）、G10 人名一致软提示（多软提示共存）、全书 TXT / 单章 TXT·Markdown 导出与 `exports/` 副本、工作台与章节页导出入口、36 份规则包 | 已完成 |
| M6 规则包 / 快照 / PWA ✅ | v1.0（一） | 规则包自定义覆盖（`/settings/rules`，36 份逐份可改、恢复内置）、作品快照 zip（创建 / 列表 / 恢复 / 删除，保留 30 份，`/projects/:id/snapshots`）、PWA（manifest / 图标 / Service Worker / 离线降级） | 已完成 |
| M7 一键推进 / TXT 导入 ✅ | v1.0（二） | 一键推进（SSE，单步 / 自动确认连续推进到指定章数，门控拦截 / 熔断 / 出错自动暂停）、TXT 旧稿导入（自动切章作为新书续写）、手动新增章节、导入 / 已完成态界面 | 已完成 |
| M8 局部打磨 / 朗读 ✅ | 长文精修 | 选中正文任意一段：局部讨论（SSE 多轮）→ 局部改写（流式 + 原文对照）→ 进修改清单 → 「应用全部」一次写盘（rev 只 +1、门控只重跑一次；任一条失败整批不落盘）；桌面停靠面板 / 手机底部抽屉；章节工作区浏览器内置 TTS 朗读（语速 / 音色 / 分块进度） | 已完成 |
| M9 滚动分章 ✅ | 对齐糖糖写作的逐批分章 | 章目录改为「分章规划」每批 30 章：批次清单与存档、G02 批次门控（连续覆盖 / 三段齐全 / 合法钩子）、确认入库、待确认不阻塞已有章节、批次历史只读预览与「排下一批」、章节页批次分隔与批末引导、一键推进批末接续、卷级期待清单移到分卷架构、legacy 全书目录与 TXT 导入兼容 | 已完成 |
| M10 正文直接改 ✅ | 局部小改不再依赖 AI | 段落原位直改（同字体同宽度、Enter 拆段 / 段首 Backspace 合并）、选区工具条「✎ 直接改」、编辑全文兜底、失焦自动保存 + 6 秒撤销、已确认产物可改且保持 confirmed、门控仅提示、移动端 visualViewport 软键盘避让、AI 修改清单互斥、409/网络错误保留草稿 | 已完成 |
| v1.1 | 打磨 | 暗色、用量统计、路由回退、Git 快照 | +2 周 |
| v2.0 | 进阶 | 多用户 / 权限、多库、关系图谱、向量检索、拆书对标 | 后续 |

## 许可

仓库已附带 **AGPL-3.0** 许可文本（见 [LICENSE](LICENSE)）；项目当前为私有仓库、**暂未开源**，待有稳定版本后再评估是否公开。
