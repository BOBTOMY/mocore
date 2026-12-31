# 墨核 MoCore

> 私有化部署的长篇网文写作智能体 —— 把「八环节流水线 + 四本账 + 门控」装进你自己的 NAS。

墨核 MoCore 是一套可以跑在 **NAS（飞牛 fnOS / 群晖 / Unraid 等）/ Docker / 本地** 的小说写作软件：
书稿以纯文本（Markdown + YAML + JSONL）存在你自己的目录里，手机、平板、电脑浏览器打开的都是同一份；
模型 API 完全自选（OpenAI 兼容 / Anthropic / Ollama 本地），不绑定任何云服务。

> 当前状态：**M0 骨架 + M1 模型与流水线底座 + M2 开书五环节已完成**——模型服务（服务商增删改查、Key 加密、连通性测试与模型发现、任务路由）、模型网关（OpenAI 兼容 / Anthropic / Ollama 流式）、流水线五个开书环节（构思 → 深化构思 → 人物种子 → 分卷架构 → 章目录：SSE 流式生成、待确认 / 确认 / 提修改意见重做、手动编辑产物、G01 / G02 门控、四类锚点锁定）与工作台、模型设置页。章框架、初稿、审查、定稿与四本账按路线图推进。

## 能做什么

- **三条长篇线路**：爽感线 / 质感线 / 情感女频线，各自独立的规则包与字数、节奏参数
- **八环节流水线**：构思 → 深化 → 人物种子 → 分卷 → 章目录 → 章框架 → 初稿 → 审查 → 定稿，每步停在「待确认」
- **四类锚点**：文风锚定卡 / 人物基准 / 主线方向 / 伏笔边界
- **四本账**：人物 · 事实 · 伏笔 · 摘要，定稿回写、待确认才注入
- **程序门控**：G01–G11（初稿前置硬门、错章、空壳框架、薄章、熔断、钩子重复……）
- **模型路由**：首次启动预置 DeepSeek（Key 自填）为默认路由，可按任务换成任意模型或本地 Ollama
- **NAS 优先**：单容器 + 单数据卷 `/data`，`docker compose up -d` 一条命令；书稿目录默认 `/data/novels`

## 文档

| 文档 | 内容 |
|---|---|
| [docs/01-调研分析与产品需求文档.md](docs/01-调研分析与产品需求文档.md) | 糖糖写作拆解、8 个开源对标、PRD（FR 清单、线路参数、门控阈值、验收标准、排期） |
| [docs/02-技术方案设计.md](docs/02-技术方案设计.md) | 架构、技术选型、部署（含飞牛 fnOS）、数据目录、流水线引擎、模型网关、REST/SSE API |
| [docs/03-UI设计规范.md](docs/03-UI设计规范.md) | 设计 Tokens、七个页面线框、组件规范、响应式与文案 |
| [docs/04-UI高保真原型.html](docs/04-UI高保真原型.html) | 单文件可交互原型（浏览器直接打开） |

## 已实现

### M0 工程骨架

| 模块 | 说明 |
|---|---|
| 首次初始化 | 访问首页进入 `/setup`：创建管理员（用户名 ≥ 2 位，密码 ≥ 8 位）、确认书稿目录；同时写入 `providers.yaml`（预置 `pv_deepseek`，Key 待填）与 `routes.yaml`（10 条默认任务路由） |
| 登录态 | Cookie `mc_session`（HttpOnly、SameSite=lax、30 天），密码 PBKDF2-SHA256 24 万次迭代存储 |
| 书架 | 作品卡片（按线路配色封面、线路/状态标签、章数·字数、当前阶段与进度条）、“一句话开新书”入口、空态、骨架屏 |
| 新建作品 | 书名可留空（未填则为「未命名作品」）、一句话脑洞、三线路选择（爽感 / 质感 / 情感女频） |
| 存储设置 | 查看数据目录 / 书稿目录 / 磁盘占用，修改书稿目录（持久化到 `<data>/app.yaml`，校验可写；已建作品不自动搬迁） |
| 数据落地 | 每部作品一个目录 `<books_dir>/prj_xxxxxx/`：`project.yaml` + `anchors/ stages/ chapters/ ledger/ snapshots/ exports/ .mocore/locks/`；SQLite（WAL）只存用户与会话 |
| 前端 | Vue 3 + TypeScript + Vite + Pinia + vue-router；构建产物由后端同源托管（SPA 回退），手机/平板/桌面自适应 |
| 容器 | 多阶段 Dockerfile：Node 22 构建前端 → Python 3.12 运行；单卷 `/data`，端口 8787，带健康检查 |

### M1 模型服务与「构思 → 深化」流水线

| 模块 | 说明 |
|---|---|
| 模型服务管理 | `/settings/models`：服务商卡片（协议、Base URL、Key 掩码、模型 chips）、新增 / 编辑 / 删除（被路由引用时拒绝并提示）；内置 DeepSeek / Kimi / 通义千问 / 豆包 / 智谱 / MiniMax / OpenAI / Anthropic / Ollama 模板，模型可手填或自动发现 |
| API Key 加密 | AES-256-GCM，密文 `enc:v1:` + 随机 nonce，AAD 绑定 `provider:{id}`；主密钥取 `MOCORE_MASTER_KEY`（base64 32 字节），未设置则自动生成 `<data>/settings/.master_key`（0600）；界面与日志只出现掩码 `sk-****abcd` |
| 连通性测试 / 模型发现 | 测试连接返回可用状态与耗时；OpenAI 兼容走 `/models`（不支持时退化为 1-token 对话探测），Ollama 走 `/api/tags`，Anthropic 走 1-token 探测 |
| 任务路由 | `[统一模型]` / `[按任务精细分配]` 一键切换；10 个任务（构思、深化、人物种子、分卷架构、章目录、章框架、初稿、审查、定稿、摘要）各自可选服务商 + 模型，推理型模型可设思考强度（低 / 中 / 高）；改完即保存，校验服务商/模型存在 |
| 模型网关 | 统一异步流式接口：OpenAI 兼容（`/chat/completions`，解析 `delta.content` 与 `reasoning_content` 思考流）、Anthropic（`/v1/messages`）、Ollama（`/api/chat` NDJSON）；首 token 前对 429 / 5xx / 网络错误自动重试 2 次 |
| 规则包 | `backend/app/rules/builtin/`：构思、深化各含 1 份通用 + 3 条线路（爽感 / 质感 / 情感）规则文件，深化另带文风锚定卡规范；生成时按「通用 → 线路 → 文风卡规范」拼成系统提示词 |
| 工作台 | `/projects/:id/workspace`：九环节步进器 + 三栏（作品信息与四锚点 / 产出流 / 记忆库占位）；流式输出实时渲染 Markdown，思考过程只显示字数不入稿；生成中可随时停止；产物卡分「未开始 / 生成中 / 待确认 / 被拦截 / 已确认」五态；底部输入框写修改意见即带上一版产物重做；已确认产物折叠展示可展开全文 |
| G01 深化缺项门控 | 深化产物必须具备故事核四问、红海检测、书名与简介、前三章方向、文风锚定卡五个小节且正文 ≥ 200 字，缺项则停在「被拦截」，不能确认，只能重新生成或提修改意见补齐 |
| 文风锚定卡 | 深化构思确认时自动把「文风锚定卡」小节内容写入 `anchors/style.md`（带 locked_at / rev 头信息），左侧锚点区显示「已锁定」 |
| 书稿落地 | `<书稿目录>/prj_xxxxxx/stages/01-idea.md`、`02-concept.md`（YAML frontmatter：stage / title / status / rev / model / updated_at / word_count）；状态在 `.mocore/pipeline.json`（与产物文件自动对账）；每次生成追加 `.mocore/usage.jsonl`（token、耗时、字数） |

### M2 开书五环节：人物种子 → 分卷架构 → 章目录

| 模块 | 说明 |
|---|---|
| 人物种子（`03-seeds.md`） | 主角卡（不变特征 / 可变表现）、核心配角（1–3 位）、对手与压力、人物关系张力；确认后把「主角卡 + 核心配角」锁定为人物基准 `anchors/characters.md` |
| 分卷架构（`04-plan-volumes.md`） | 分卷总览（表格：卷号 / 卷名 / 章节范围 / 预估字数 / 定位）、每卷目标、卷末高潮、主线方向（一句话主线 + 阶段目标）、伏笔边界（可埋伏笔 + 禁止提前泄露）；确认后锁定 `anchors/mainline.md` 与 `anchors/foreshadow.md` |
| 章目录（`05-plan-chapters.md`） | 第一卷逐章列出、后续各卷关键节点章（章号 / 标题 / 一句话看点 / 章末钩子类型）、看点分布、卷级期待清单（≤ 5 行）；确认时另写出 `stages/06-plan-expectations.md` |
| G02 规划缺项门控 | 分卷架构缺任一小节或正文不足 300 字、章目录缺任一小节或正文不足 400 字或卷级期待清单超过 5 行 → 停在「被拦截」，不能确认 |
| 环节前置与两步确认 | 每个环节需先确认最近一个前序环节才能开始（分卷架构确认后才排章目录）；已确认环节只读，待确认 / 被拦截环节可继续修改 |
| 手动编辑产物 | 待确认或被拦截时点「✎ 手动编辑」直接改 Markdown 正文，保存走 `rev` 乐观锁（冲突提示刷新），保存后自动重跑门控，版本号 +1 |
| 规则包 | 新增 `character_seed_*`、`plan_volumes_*`、`plan_chapters_*` 各 1 份通用 + 3 条线路规则（共 12 份，累计 21 份）；生成时自动附上已确认的前置产物（深化 / 人物种子 / 分卷） |
| 四类锚点全部落地 | 文风锚定卡（深化确认）、人物基准（人物种子确认）、主线方向与伏笔边界（分卷架构确认），工作台左栏实时显示「已锁定」状态；`GET /pipeline` 返回 `anchors` |
| 工作台通用化 | 九环节步进器前五步全部可点；产物卡按「未开始 / 生成中 / 待确认 / 被拦截 / 已确认」五态渲染；Markdown 渲染补齐表格与逐行换行（分卷表格、逐章目录不再挤成一段） |

接口（均在 `/api` 下，交互文档：`http://localhost:8787/api/docs`）：

- 基础：`GET /api/health` · `GET /api/setup/status` · `GET /api/meta`
- 认证：`POST /api/auth/setup` · `POST /api/auth/login` · `POST /api/auth/logout` · `GET /api/auth/me`
- 作品：`GET /api/projects` · `POST /api/projects` · `GET /api/projects/{id}` · `PATCH /api/projects/{id}` · `DELETE /api/projects/{id}?confirm=<书名>`
- 设置：`GET /api/settings/storage` · `PUT /api/settings/storage`
- 模型服务：`GET /api/models/templates` · `GET/POST /api/models/providers` · `PATCH/DELETE /api/models/providers/{id}` · `POST /api/models/providers/{id}/test` · `POST /api/models/providers/{id}/discover` · `GET/PUT /api/models/routes`
- 流水线：`GET /api/projects/{id}/pipeline` · `GET/PUT /api/projects/{id}/stages/{stage}` · `POST /api/projects/{id}/stages/{stage}/generate`（SSE 流式）· `POST /api/projects/{id}/stages/{stage}/confirm`（`stage` 目前支持 `idea`、`concept`、`character_seed`、`plan_volumes`、`plan_chapters`）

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
│   │   ├── api/            # auth / projects / settings / models / pipeline / meta
│   │   ├── rules/builtin/  # 内置规则包：idea_* / concept_* / character_seed_* / plan_volumes_* / plan_chapters_* / style_card
│   │   └── services/       # bootstrap / projects / storage / model_store / llm / rules / pipeline
│   └── tests/              # test_m0.py（骨架）、test_m1.py（模型 + 构思/深化）、test_m2.py（五环节 + G02 + 锚点）
├── frontend/               # Vue 3 + TS + Vite + Pinia
│   └── src/
│       ├── api.ts / router.ts / meta.ts / stores/auth.ts
│       ├── views/          # SetupView / LoginView / ShelfView / WorkspaceView / ModelsView
│       └── components/     # NewProjectModal / StorageModal / ProviderModal / MdView
└── docs/                   # 产品需求 / 技术方案 / UI 规范 / 高保真原型
```

后续按技术方案增加章框架、初稿、审查、定稿各环节（`app/services/pipeline.py` 已有环节注册与门控骨架）、账本回写与上下文装配器。

## 路线图

| 阶段 | 目标 | 内容 | 预估 |
|---|---|---|---|
| M0 骨架 ✅ | 能跑起来 | 仓库、Docker 镜像、健康检查、登录、书架、新建作品、数据目录 | 1 周 |
| M1 模型与构思 ✅ | 能配模型、能出构思和深化稿 | 模型服务管理、Key 加密、连通性测试/模型发现、任务路由、模型网关（OpenAI 兼容 / Anthropic / Ollama 流式）、构思 → 深化两环节（SSE、确认/修改意见重做、G01 门控、文风锚定卡锁定）、工作台与模型设置页 | 已完成 |
| M2 开书五环节 ✅ | 从一句话脑洞到章目录 | 人物种子、分卷架构、章目录、G02 门控、四类锚点全部锁定、手动编辑产物、工作台通用化 | 已完成 |
| MVP（v0.1） | 走通一书第一章 | 章框架、初稿、四本账、门控 G03–G06、TXT 导出 | 4 周 |
| v1.0 | 完整闭环 | 审查 / 定稿、全套门控、一键推进、快照备份、移动端、规则包可编辑、TXT 导入 | +3 周 |
| v1.1 | 打磨 | PWA、暗色、用量统计、路由回退、Git 快照 | +2 周 |
| v2.0 | 进阶 | 多用户 / 权限、多库、关系图谱、向量检索、拆书对标 | 后续 |

## 许可

仓库已附带 **AGPL-3.0** 许可文本（见 [LICENSE](LICENSE)）；项目当前为私有仓库、**暂未开源**，待有稳定版本后再评估是否公开。
