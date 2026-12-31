# 墨核 MoCore

> 私有化部署的长篇网文写作智能体 —— 把「八环节流水线 + 四本账 + 门控」装进你自己的 NAS。

墨核 MoCore 是一套可以跑在 **NAS（飞牛 fnOS / 群晖 / Unraid 等）/ Docker / 本地** 的小说写作软件：
书稿以纯文本（Markdown + YAML + JSONL）存在你自己的目录里，手机、平板、电脑浏览器打开的都是同一份；
模型 API 完全自选（OpenAI 兼容 / Anthropic / Ollama 本地），不绑定任何云服务。

> 当前状态：**M0 工程骨架已完成**（初始化管理员、登录、书架、新建作品、书稿目录设置、Vue 前端壳）；流水线引擎与模型网关按路线图推进。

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

## 已实现（M0）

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

接口（均在 `/api` 下，文档：`http://localhost:8787/api/docs`）：

- `GET /api/health` · `GET /api/setup/status` · `GET /api/meta`
- `POST /api/auth/setup` · `POST /api/auth/login` · `POST /api/auth/logout` · `GET /api/auth/me`
- `GET /api/projects` · `POST /api/projects` · `GET /api/projects/{id}` · `PATCH /api/projects/{id}` · `DELETE /api/projects/{id}?confirm=<书名>`
- `GET /api/settings/storage` · `PUT /api/settings/storage`
- `GET /api/models/providers` · `GET /api/models/routes`（只读）

## 快速开始（Docker / NAS）

```bash
cp .env.example .env          # NAS 用户把 MOCORE_HOST_DATA 改成自己的目录
docker compose up -d --build
curl http://localhost:8787/api/health
# {"status":"ok","name":"mocore","version":"0.1.0","books_dir_writable":true}
```

- 浏览器打开 `http://<NAS地址>:8787`，首次进入引导页创建管理员并确认书稿目录；之后同一局域网/反代下的任何设备打开都是同一份书稿
- 书稿目录：容器内 `/data/novels`（默认），初始化时或在书架右上角「存储」里可改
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
│   │   ├── core/           # config.py（数据目录/书稿目录）、security.py（哈希/会话）
│   │   ├── db.py / deps.py # SQLite（users、sessions）与鉴权依赖
│   │   ├── api/            # auth / projects / settings / models / meta
│   │   └── services/       # bootstrap / projects / storage
│   └── tests/test_m0.py    # M0 冒烟测试
├── frontend/               # Vue 3 + TS + Vite + Pinia
│   └── src/
│       ├── api.ts / router.ts / stores/auth.ts
│       ├── views/          # SetupView / LoginView / ShelfView
│       └── components/     # NewProjectModal / StorageModal
└── docs/                   # 产品需求 / 技术方案 / UI 规范 / 高保真原型
```

后续按技术方案增加 `app/domain/`（流水线 / 账本 / 上下文装配 / 模型网关）、`app/workers/`、`app/rules/builtin/`。

## 路线图

| 阶段 | 目标 | 内容 | 预估 |
|---|---|---|---|
| M0 骨架 ✅ | 能跑起来 | 仓库、Docker 镜像、健康检查、登录、书架、新建作品、数据目录 | 1 周 |
| MVP（v0.1） | 走通一书第一章 | 八环节前 6 步、四锚点、四本账、模型管理、章框架、初稿、门控 G03–G06、TXT 导出 | 4 周 |
| v1.0 | 完整闭环 | 审查 / 定稿、全套门控、一键推进、快照备份、移动端、规则包可编辑、TXT 导入 | +3 周 |
| v1.1 | 打磨 | PWA、暗色、用量统计、路由回退、Git 快照 | +2 周 |
| v2.0 | 进阶 | 多用户 / 权限、多库、关系图谱、向量检索、拆书对标 | 后续 |

## 许可

仓库已附带 **AGPL-3.0** 许可文本（见 [LICENSE](LICENSE)）；项目当前为私有仓库、**暂未开源**，待有稳定版本后再评估是否公开。
