# 墨核 MoCore · 多端打包指南（Windows 桌面端 + 飞牛 fnOS 应用）

> 适用对象：要把墨核 MoCore 从「Docker 部署」扩展成 **Windows 桌面安装包** 和 **飞牛应用中心 .fpk 安装包** 的开发者 / 发布者。
> 目标：一套仓库同时产出三种形态 —— Docker（已有）、Windows 桌面端（Tauri 2 + PyInstaller sidecar）、飞牛 fnOS 应用（fnpack + Docker 项目）。

| 形态 | 产物 | 构建方式 | 分发 |
|---|---|---|---|
| Docker / NAS | `mocore:1.0.0` 镜像 | 现有 `Dockerfile` / `docker-compose.yml` | 已有 |
| **Windows 桌面端** | `MoCore_1.0.0_x64-setup.exe`（NSIS，单文件安装包） | GitHub Actions `Build Windows Desktop`（或 Windows 本机） | GitHub Release |
| **飞牛 fnOS 应用** | `mocore_1.0.0_x86.fpk` + 镜像 `ghcr.io/bobtomy/mocore:1.0.0` | GitHub Actions `Build fnOS App` 或 `scripts/build_fnos.sh` | 飞牛应用中心手动安装 / 上架 |

---

## 一、Windows 桌面端

### 1.1 架构：Tauri 2 壳 + PyInstaller sidecar

```text
MoCore.exe（Tauri 2 / Rust / WebView2）
  └─ 启动时：选 127.0.0.1 随机空闲端口
       → 拉起 resources/binaries/mocore-server/mocore-server.exe
         （PyInstaller onedir；内含 FastAPI 后端 + frontend/dist + 36 份内置规则）
       → 轮询 /api/health 就绪
       → 窗口从内嵌启动页 navigate 到 http://127.0.0.1:<port>/?desktop=1
  └─ 退出时：先关闭 stdin 管道让 sidecar 自行优雅退出（最多等 3 秒再强杀）；壳崩溃时同样靠管道 EOF 兜底，不残留进程
```

- **桌面模式**（`MOCORE_DESKTOP=1`）：只绑定 `127.0.0.1`；免登录（本机 `local` 管理员自动建好，Cookie 登录流程保留给 NAS / Docker）；前端不注册 Service Worker（避免旧缓存盖住升级后的新前端）；书架右上角隐藏「退出」。
- **数据目录**：`%APPDATA%\MoCore`
  - `settings/`：`mocore.db`、`providers.yaml`、`routes.yaml`、`app.yaml`、`.master_key`（模型 Key 加密主密钥）
  - `logs/`：`server.log`（后端日志，>2MB 自动转 `server.log.1`）、`launcher.log`（壳的启动/探活日志）
  - `rules/`：用户自定义规则包覆盖
- **书稿目录**：默认 `文档\MoCore\novels`（自动识别「文档」被 OneDrive 重定向后的真实路径）；可在书架右上角「存储」里改，写入 `app.yaml`。
- **单实例**：再次双击会把已开的窗口提到前台。
- **外链**：正文 / Markdown 里的 http(s) 链接一律交给系统浏览器打开（`on_navigation` + `on_new_window` 拦截），不在应用内开新窗。
- **启动失败兜底**：启动页会切成「启动失败」文案，并给出 `server.log` 路径；不会白屏。

### 1.2 相关文件

| 路径 | 作用 |
|---|---|
| `backend/mocore_server.py` | 冻结入口：读环境变量、日志重定向到 `<数据目录>/logs/server.log`、uvicorn 启动、stdin 父进程监听 |
| `backend/app/core/config.py` | 桌面模式开关 `MOCORE_DESKTOP`、桌面默认数据/书稿目录、`MOCORE_VERSION` |
| `backend/app/deps.py` / `db.py` / `api/auth.py` | 桌面免登录（`ensure_desktop_user`）；`/api/setup/status` 返回 `desktop: true`；桌面 logout 空操作 |
| `mocore-server.spec` | PyInstaller onedir 规格（含 `frontend_dist`、`app/rules/builtin` 数据；排除 IPython/pandas 等误收大包） |
| `scripts/build_sidecar.py` | 一键：校验/构建前端 → PyInstaller → 拷贝到 `desktop/src-tauri/binaries/mocore-server/` |
| `frontend/public/desktop-loading.html` | Tauri 内嵌启动页 / 错误页 |
| `desktop/` | Tauri 2 项目（`src-tauri/src/main.rs` 壳逻辑、`tauri.conf.json`、`icons/`、`capabilities/`） |
| `.github/workflows/build-desktop-windows.yml` | Windows CI：PyInstaller sidecar → `tauri build` → 上传 / 发 Release |

### 1.3 本地构建（Windows 10/11 x64）

前置：Node 22、Python 3.12（64 位）、Rust stable（MSVC 工具链）、Visual Studio Build Tools（「使用 C++ 的桌面开发」）、WebView2 Runtime（Win11 自带）。NSIS 由 Tauri CLI 首次构建时自动下载。

```powershell
git clone https://github.com/BOBTOMY/mocore.git
cd mocore

# 1) Python 依赖
py -3.12 -m venv .venv-desktop
.\.venv-desktop\Scripts\Activate.ps1
python -m pip install pyinstaller
python -m pip install .\backend

# 2) 前端
cd frontend
npm ci
npm run build
cd ..

# 3) 打 sidecar（PyInstaller onedir，约 85–100MB）
python scripts\build_sidecar.py --skip-frontend

# 4) 打安装包（Tauri + NSIS）
cd desktop
npm install
npx tauri build
```

产物：

```text
desktop\src-tauri\target\release\bundle\nsis\MoCore_1.0.0_x64-setup.exe
```

> `desktop\src-tauri\binaries\mocore-server\` 与 `desktop\src-tauri\target\` 都是构建产物，不入库（见 `.gitignore`）。

### 1.4 CI 构建（推荐）

- 触发：推送 `v*` 标签，或 Actions 页面手动 `workflow_dispatch`。
- 流程：`setup-node 22` + `setup-python 3.12` + Rust cache → 前端构建 → `scripts/build_sidecar.py --skip-frontend` → `npx tauri build` → 上传 `MoCore-Windows-Installer` artifact；打标签时自动挂到 GitHub Release。
- 首次 CI 会下载 Rust crates / crates.io 依赖与 NSIS，约 10–15 分钟；之后走缓存。

### 1.5 安装、数据与卸载

- 安装模式为 `currentUser`：默认装到用户目录，不需要管理员权限；开始菜单 / 桌面快捷方式启动 `MoCore`。
- 卸载只移除应用本体（NSIS）；**不会删除** `%APPDATA%\MoCore` 与 `文档\MoCore\novels`。要彻底清空请手动删除这两个目录。
- 升级安装包直接覆盖安装即可，数据与配置保留。

### 1.6 代码签名（发布前建议做）

当前 CI 产出的是**未签名安装包**，Windows SmartScreen 会提示「已保护你的电脑 / 未知发布者」。正式分发前：

1. 准备代码签名证书（EV / OV 均可），在构建机导入证书；
2. 在 `desktop/src-tauri/tauri.conf.json` 的 `bundle.windows` 增加：
   ```json
   "certificateThumbprint": "<证书指纹>",
   "digestAlgorithm": "sha256",
   "timestampUrl": "http://timestamp.digicert.com"
   ```
3. 重新执行 `npx tauri build`；Tauri 会调用 `signtool` 给 `MoCore.exe` 与 NSIS 安装包签名。
   - CI 中可把证书通过 GitHub Secrets 注入到 Windows runner 的证书存储后再构建（不要提交证书文件到仓库）。
   - 也可以先用 `signtool sign /fd sha256 /tr http://timestamp.digicert.com /td sha256 /f cert.pfx /p <密码> MoCore_1.0.0_x64-setup.exe` 后置签名（注意：这样只签安装包，内部 `MoCore.exe` 仍是未签名）。

### 1.7 本机已验证 / 仍需 Windows 真机确认

已验证（Linux 环境）：

- 后端测试全部通过（含新增 `test_m11_desktop.py`：桌面默认目录、免登录、建作品落盘）；
- 前端 `vue-tsc --noEmit` + `vite build` 通过，`desktop-loading.html` 进入 dist；
- PyInstaller onedir 在 Linux 冻结成功（85.7MB），冻结后的 `mocore-server` 以 `MOCORE_DESKTOP=1` 跑通：`/api/health`、`/api/setup/status`（`desktop: true`）、免 Cookie 的 `/api/auth/me` 与 `/api/projects`、新建作品、内置规则 `/api/rules`、静态首页与启动页、`logs/server.log`、关闭 stdin 0.3 秒内优雅退出。
- 桌面壳源码 `cargo check --target x86_64-pc-windows-gnu` 通过（Rust stable 1.101，Tauri 2 / 插件依赖全量解析）；`desktop/src-tauri/Cargo.lock` 已生成并入库，保证 CI 依赖版本可复现。

仍需在 Windows 真机 / CI 确认：

- `scripts/build_sidecar.py` 在 Windows 的 PyInstaller 产物与 NSIS 构建；
- 安装后 WebView2 加载 `http://127.0.0.1:<随机端口>/?desktop=1`、启动页跳转、外链打开浏览器、下载导出文件、卸载残留。

---

## 二、飞牛 fnOS 应用（.fpk）

### 2.1 包结构

`fnos/mocore/` 是标准 fnpack 项目（`fnpack create --template docker` 的同构目录）：

```text
fnos/mocore/
├── manifest                    # appname=mocore / version=1.0.0 / platform=x86 / os_min_version=1.2.1200
│                               # service_port=${wizard_port}（1.2.1200+ 支持向导变量）/ checkport=true
├── ICON.PNG / ICON_256.PNG     # 64 / 256 图标
├── app/
│   ├── ui/config               # 桌面入口：mocore.Application，协议 http，端口 ${wizard_port}，打开 /
│   ├── ui/images/icon_{64,256}.png
│   └── docker/docker-compose.yaml   # 单容器 mocore，镜像 ghcr.io/bobtomy/mocore:1.0.0
├── config/
│   ├── privilege               # run-as: package，用户名/组 docker-mocore
│   └── resource                # docker-project: projects[{name: mocore, path: docker}]
├── wizard/
│   ├── install                 # 提示 + wizard_port（默认 8787，范围校验）
│   ├── config                  # 修改端口（保存后按新端口重建容器）
│   └── uninstall               # wizard_data_action: keep（默认）/ delete
└── cmd/                        # 9 个生命周期脚本（全部已 chmod +x）
    ├── main                    # status 时 docker compose -p "$TRIM_APPNAME" up -d（幂等；应用新端口），
    │                           # 再按容器 running 数返回 0 / 3
    ├── install_callback        # 以包用户创建 ${TRIM_PKGVAR}/data，保证挂载源属主与容器 user 一致
    ├── config_callback         # 不执行 docker（包用户不在 docker 组），直接 exit 0，变更由 main 生效
    ├── uninstall_callback      # delete 时清空 TRIM_PKGVAR/TRIM_PKGHOME 内容；保留时不动
    └── *_init / upgrade_callback
```

### 2.2 运行形态与数据位置

- 容器：`mocore`，镜像 `ghcr.io/bobtomy/mocore:1.0.0`，`user: ${TRIM_UID}:${TRIM_GID}`（非 root），端口映射 `${wizard_port}:8787`。
- 数据卷：`${TRIM_PKGVAR}/data` → 容器 `/data`（fnOS 应用数据目录，不在 FPK 安装目录内）。
  - 书稿：`/data/novels`（即 `<应用数据目录>/data/novels`）
  - 配置：`/data/settings/`（SQLite、providers.yaml、routes.yaml、主密钥）
  - 规则覆盖：`/data/rules/`、快照 / 导出：每部作品目录内
- 环境变量：`TZ=${TRIM_SYS_TIMEZONE}`；`MOCORE_DEVICE_ID=${TRIM_SYS_MACHINE_ID}`（预留给后续会员授权设备码）；`MOCORE_DATA_DIR=/data`；`MOCORE_PORT=8787`。
- 首次访问：浏览器打开 `http://<NAS IP>:<wizard_port>`（默认 8787），在引导页创建管理员、确认书稿目录，然后到「模型服务」填 Key。
- 卸载：默认**保留**应用数据（重装可继续用）；选「删除所有数据」才会清空 `TRIM_PKGVAR/TRIM_PKGHOME` 内容。
- 升降级：应用版本号与镜像 tag 同步升级（见第 3 节）；升级不需要重装数据卷，书稿保留。

### 2.3 构建

依赖 [fnpack 1.3.4](https://developer.fnnas.com/docs/cli/fnpack/)：

```bash
# 安装 fnpack（Linux x86_64）
curl -fsSL -o fnpack https://static2.fnnas.com/fnpack/fnpack-1.3.4-linux-amd64
chmod +x fnpack && sudo mv fnpack /usr/local/bin/fnpack

# 未签名调试包（仅本机调试，不能分发）
FNPACK_NOSIGN=1 bash scripts/build_fnos.sh
# 产物：dist/mocore_1.0.0_x86.fpk

# 已用 fnpack cert import 导入开发者证书后，直接签名构建
bash scripts/build_fnos.sh
# 或显式指定证书：
FNPACK_KEY=developer.key FNPACK_CERT=developer.crt bash scripts/build_fnos.sh
```

`scripts/build_fnos.sh` 会从 `fnos/mocore/manifest` 读版本号，检查 compose 镜像 tag 是否一致，把 `mocore.fpk` 重命名为 `dist/mocore_<version>_x86.fpk`。

### 2.4 镜像与 CI

fpk 里的 compose 写死镜像 `ghcr.io/bobtomy/mocore:1.0.0`，因此安装前必须保证 NAS 能拉到它：

- **GitHub Actions 自动推镜像**：`.github/workflows/build-fnos.yml` 在 `v*` 标签或手动触发时：
  1. `docker build` 现有 `Dockerfile` 并推到 `ghcr.io/bobtomy/mocore:1.0.0`（同时推 `:latest`）；
  2. 下载 fnpack、构建 fpk（配置了 `FNPACK_CERT_B64` / `FNPACK_KEY_B64` 两个 Secret 则签名，否则 `--nosign`）；
  3. 上传 `MoCore-fnOS-fpk` artifact，打标签时挂到 Release。
- **GHCR 可见性**：首次推送后，到 GitHub 仓库 → Packages → `mocore` → Package settings 把可见性改成 **Public**（或给 fnOS 的 Docker 配登录凭据）；否则 NAS 匿名拉取会失败。
- **不想用 GHCR / 离线导入镜像**（与 `docs/05-飞牛NAS部署指南.md` 路线 A 一致）：
  ```bash
  # 有构建机的电脑上
  docker build -t ghcr.io/bobtomy/mocore:1.0.0 .
  docker save ghcr.io/bobtomy/mocore:1.0.0 | gzip > mocore-1.0.0.tar.gz
  # 传到 NAS 后
  docker load -i mocore-1.0.0.tar.gz
  ```
  只要本机已有同名同 tag 镜像，`docker compose up -d` 不会再去远程拉取，fpk 照常安装。
- **签名**：fnOS 上架 / 对外分发需要飞牛开发者证书签名（`fnpack cert import` 或 `--key/--cert`）；`--nosign` 包只适合装在自己 NAS 上调试。

### 2.5 安装

- 飞牛 Web 界面 → **应用中心 → 手动安装** → 选择 `dist/mocore_1.0.0_x86.fpk`；安装向导里确认端口（默认 8787）。
- 安装完成后桌面出现「墨核 MoCore」入口，点击用浏览器打开 `http://<NAS IP>:<wizard_port>/`。
- 应用设置 → 修改访问端口：保存后平台会调用 `cmd/main status`，其内部 `docker compose up -d` 检测到 `wizard_port` 变化会自动重建容器。
- 应用数据路径可在 fnOS 的 Docker / 应用数据目录中查看；重装默认保留。

### 2.6 本机已验证 / 仍需飞牛真机确认

已验证（Linux 环境）：

- 用官方 `fnpack 1.3.4 build --nosign` 成功生成 `mocore_1.0.0_x86.fpk`（120KB）；
- 解包核对：`manifest`（含 checksum）、`cmd/*`（9 个脚本、可执行位保留）、`config/{privilege,resource}`、`wizard/{install,config,uninstall}`、`app.tgz`（`docker/docker-compose.yaml`、`ui/config`、`ui/images/icon_{64,256}.png`）齐全；
- 所有 wizard / config JSON 通过解析、compose YAML 通过解析、所有 cmd 脚本通过 `bash -n`。

仍需飞牛真机确认（Docker 容器运行与 fnOS 平台联动无法在本机模拟）：

1. 从应用中心安装：向导端口校验、入口出现并可打开；
2. 容器以 `${TRIM_UID}:${TRIM_GID}` 正常启动、`/api/health` 健康、书稿写到 `${TRIM_PKGVAR}/data/novels`；
3. 修改端口 → 保存后容器重建为新端口；
4. NAS 重启后应用自动启动；升级新版本 fpk 数据保留；卸载「保留」与「删除」两种分支；
5. 未初始化管理员时首访进入 `/setup`，初始化后登录、配模型、建作品、写一章。

---

## 三、版本号更新清单

发布新版本时，以下位置需要同步改（当前统一为 `1.0.0`）：

| 位置 | 字段 |
|---|---|
| `backend/app/core/config.py` | `APP_VERSION` 兜底值（运行时 Tauri 会传 `MOCORE_VERSION`） |
| `backend/pyproject.toml` | `version` |
| `frontend/package.json` | `version` |
| `frontend/package-lock.json` | 顶层 `version` 与 `packages[""].version` |
| `desktop/src-tauri/tauri.conf.json` | `version`（决定安装包版本 / 文件名） |
| `desktop/src-tauri/Cargo.toml` | `version`（`Cargo.lock` 中本包版本随 `cargo check/build` 自动更新） |
| `fnos/mocore/manifest` | `version`、`changelog` |
| `fnos/mocore/app/docker/docker-compose.yaml` | `image: ghcr.io/bobtomy/mocore:<version>` |

然后提交并打标签：`git tag v1.0.1 && git push origin v1.0.1`，两个 Actions 会分别产出 Windows 安装包与 fnOS fpk / 镜像。

## 四、边界与后续

- 本次只做**打包与桌面适配**，不包含：会员 / 授权校验（`MOCORE_DEVICE_ID` 已预埋）、自动更新（Tauri updater）、Windows 代码签名证书、macOS / Linux 桌面端、fnOS 上架签名证书。
- 桌面端目前是「壳 + 本地单机后端」形态：模型 Key 与书稿都在本机，与 NAS 数据**不互相同步**（多端共享仍走 Docker / fnOS 部署）。
