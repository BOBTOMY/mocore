# 墨核 MoCore

> 私有化部署的长篇网文写作智能体 —— 把「八环节流水线 + 四本账 + 门控」装进你自己的 NAS。

墨核 MoCore 是一套可以跑在 **NAS（飞牛 fnOS / 群晖 / Unraid 等）/ Docker / 本地** 的小说写作软件：
书稿以纯文本（Markdown + YAML + JSONL）存在你自己的目录里，手机、平板、电脑浏览器打开的都是同一份；
模型 API 完全自选（OpenAI 兼容 / Anthropic / Ollama 本地），不绑定任何云服务。

> 当前状态：**设计定稿（v0.3）· 工程 M0 骨架**。仓库为私有、暂未开源。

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

## 快速开始（开发）

```bash
cp .env.example .env          # NAS 用户把 MOCORE_HOST_DATA 改成自己的目录
docker compose up -d --build
curl http://localhost:8787/api/health
# {"status":"ok","name":"mocore","version":"0.1.0","books_dir_writable":true}
```

- 接口文档：`http://localhost:8787/docs`
- 书稿目录：容器内 `/data/novels`（默认），首次初始化时可改
- 目前是 M0 骨架，仅健康检查接口；认证、书架、流水线按 `docs/02` 的里程碑推进

### 不用 Docker 本地跑

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
MOCORE_DATA_DIR=./data uvicorn app.main:app --port 8787 --reload
```

## 仓库结构

```text
.
├── README.md
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── .gitignore
├── backend/                # FastAPI 后端（Python 3.12）
│   ├── pyproject.toml
│   └── app/
│       ├── main.py         # 入口（当前：/api/health）
│       └── core/config.py  # 环境变量与默认路径
└── docs/                   # 产品需求 / 技术方案 / UI 规范 / 高保真原型
```

按技术方案，后续会在此基础上增加 `app/api/`、`app/domain/`（流水线 / 账本 / 上下文装配 / 模型网关）、`app/workers/`、`app/rules/builtin/` 与 `frontend/`（Vue 3 + TS）。

## 路线图

| 阶段 | 目标 | 内容 | 预估 |
|---|---|---|---|
| M0 骨架 | 能跑起来 | 仓库、Docker 镜像、健康检查、登录、书架、新建作品、数据目录 | 1 周 |
| MVP（v0.1） | 走通一书第一章 | 八环节前 6 步、四锚点、四本账、模型管理、章框架、初稿、门控 G03–G06、TXT 导出 | 4 周 |
| v1.0 | 完整闭环 | 审查 / 定稿、全套门控、一键推进、快照备份、移动端、规则包可编辑、TXT 导入 | +3 周 |
| v1.1 | 打磨 | PWA、暗色、用量统计、路由回退、Git 快照 | +2 周 |
| v2.0 | 进阶 | 多用户 / 权限、多库、关系图谱、向量检索、拆书对标 | 后续 |

## 许可

仓库已附带 **AGPL-3.0** 许可文本（见 [LICENSE](LICENSE)）；项目当前为私有仓库、**暂未开源**，待有稳定版本后再评估是否公开。
