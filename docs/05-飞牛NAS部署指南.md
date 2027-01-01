# 墨核 MoCore · 飞牛 NAS（fnOS）部署指南

> 适用对象：在飞牛 fnOS 上实测 / 使用墨核 MoCore v1.0 的人。
> 目标：在飞牛 NAS 上跑起「一个容器 + 一个数据卷」，让书稿落在自己的存储空间里，电脑、手机、平板用浏览器访问同一份书稿。
> 配套文件：界面粘贴版 Compose 片段见同目录 [`fnos-compose.yml`](fnos-compose.yml)（与本文第 2.3 节内容一致）。
> 已做成飞牛应用包（.fpk）版本：打包、构建与安装见 [`08-多端打包指南-Windows与飞牛.md`](08-多端打包指南-Windows与飞牛.md)。

---

## 0. 先选路线

| 路线 | 适合谁 | 需要什么 | 预计耗时 |
|---|---|---|---|
| **A. 界面部署**（推荐首次试跑） | 不想碰命令行，只在飞牛 Web 界面点 | 一台装了 Docker 的电脑用来构建镜像并导出 `.tar.gz`，再导入飞牛 | 10 分钟 |
| **B. SSH 源码构建**（推荐边改边测） | 有仓库权限、要跟着代码更新重建 | 飞牛开启 SSH + git（或把源码目录传上去） | 5–10 分钟 |

只想最快跑通验证功能 → 走 **A**；后续要升级版本、改代码 → 走 **B** 更省事。

> 为什么界面版不能直接粘贴仓库里的 `docker-compose.yml`？
> 仓库根目录的 `docker-compose.yml` 用的是 `build: .`（现场构建镜像），需要整个源码目录（`Dockerfile`、`backend/`、`frontend/`）作为构建上下文。而飞牛的「Compose → 新增项目」只会创建一个 `docker-compose.yml` 文件，目录里没有源码，直接粘贴会构建失败。所以界面版用「镜像已导入 + 只写 `image:`」的片段（第 2.3 节）。

---

## 1. 准备

### 1.1 主机与系统
- 飞牛 fnOS 已装好，存储空间已创建；飞牛内置的 **Docker** 应用运行正常（桌面打开「Docker」能看到容器 / Compose / 镜像页面）。
- 架构：**x86_64**（本文验证过的架构）。ARM 版飞牛未实测，理论上可构建但会慢很多。
- 内存：除系统与 Docker 外，建议留 ≥ 2 GB 空闲（应用本体很轻，模型走远程 API 或局域网 Ollama，不在 NAS 上跑大模型）。

### 1.2 准备两个目录（飞牛 文件管理里建好）

| 用途 | 示例路径 | 说明 |
|---|---|---|
| 部署目录（放 compose 文件） | `/vol1/1000/docker/mocore` | 仅存放 Compose 配置文件 |
| 书稿数据目录（挂载到容器 `/data`） | `/vol1/1000/novels/mocore` | **所有书稿、配置、快照、API Key 都在这里**，是整个应用唯一要备份的目录 |

> 路径里的 `vol1` 是你的存储空间编号，`1000` 是用户目录，不同机器可能不同。**不要手敲中文或凭记忆写路径**：
> 飞牛「文件管理」→ 找到文件夹 → **右键 → 详细信息 → 复制原始路径**，粘贴到下面的配置里最稳妥。

### 1.3 端口与网络
- 默认对外端口 **8787**（`http://<NAS-IP>:8787`）。先在飞牛同局域网电脑浏览器试 `http://<NAS-IP>:8787/api/health`，确认 8787 没被其他容器占用。
- **仅局域网访问**：不要把 8787 端口在路由器上做公网映射；外网访问走反向代理 + HTTPS（见第 7 节）。
- 首次构建 / 拉基础镜像需要 NAS 能访问外网（Docker Hub、npm、PyPI）；纯内网环境可参考第 6 节 FAQ 里的镜像源 / 离线导入。

### 1.4 准备好模型 API Key
- 云端：DeepSeek 等 OpenAI 兼容接口的 API Key（应用里已预置 DeepSeek 供应商模板，只需填 Key）。
- 本地：如果 NAS 或局域网某台机器已有 Ollama，记下地址（如 `http://<NAS-IP>:11434/v1`）。

---

## 2. 路线 A：飞牛 Docker 界面部署

### 2.1 在一台电脑上构建并导出镜像

在没有源码的电脑上：先从 GitHub 克隆（仓库目前是私有的，需要你的 GitHub 账号 + 具有 `repo` 权限的 Personal Access Token，或已配置 SSH Key）：

```bash
git clone https://github.com/BOBTOMY/mocore.git
cd mocore

# 构建镜像：必须指定 linux/amd64（飞牛 NAS 是 x86_64；Apple Silicon 的 M1–M4 Mac 默认会构建成 arm64，NAS 上跑不了）
docker buildx build --platform linux/amd64 -t mocore:latest --load .

# 国内网络如需镜像源：
# docker buildx build --platform linux/amd64 -t mocore:latest --load \
#   --build-arg NPM_REGISTRY=https://registry.npmmirror.com \
#   --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple .

# 导出前先确认架构是 linux/amd64（不是就重新构建）
docker image inspect mocore:latest --format '{{.Os}}/{{.Architecture}}'

# 导出为 .tar（走飞牛界面导入用这个，约 500–700 MB）
docker save -o mocore-latest.tar mocore:latest

# 或者导出为 gzip 压缩包（体积小，适合传输；但飞牛「从 NAS 文件添加」不认 .tar.gz，需先解压或走 SSH docker load）
docker save mocore:latest | gzip > mocore-latest.tar.gz
```

> - **Mac（M 系列芯片）必看**：不指定 `--platform linux/amd64` 时 `docker build` 产物是 `linux/arm64`，导入飞牛后启动会报 `exec format error`（或容器立即退出、日志报 `exec user process caused: exec format error`）。
> - 没有 `docker buildx` 的旧版 Docker Desktop 先升级，或改用 `docker build --platform linux/amd64 -t mocore:latest .`；在 Docker Desktop → Settings → General 里勾选 **Use Rosetta for x86/amd64 emulation on Apple Silicon**（或 BuildKit 默认 QEMU 模拟）能让交叉构建更顺。
> - 交叉构建会自动用 QEMU 模拟 amd64 环境，耗时比本机构建长一些（约 5–15 分钟）；不想折腾交叉构建就直接走**路线 B**（在飞牛 NAS 本机 SSH 构建，x86 原生，不需要 `--platform`）。

> 如果你已经有构建好的镜像包（同事 / 自己之前导出的 `mocore-latest.tar.gz`），跳过这一步直接看 2.2。

### 2.2 把镜像导入飞牛

**方式一（界面）**：把导出好的镜像文件通过飞牛「文件管理」上传到 NAS 的任意目录（如 `/vol1/1000/docker/`），然后：

1. 打开飞牛桌面 **Docker** → 左侧 **本地镜像**；
2. 点 **添加镜像 → 从 NAS 文件添加**（不同版本按钮叫「导入镜像」）；
3. 在 NAS 目录里选中 **`mocore-latest.tar`** → 确认，等待导入完成，镜像列表出现 **`mocore:latest`**。

> ⚠️ **飞牛界面只认 `.tar` 文件，选不了 `.tar.gz`**。如果手上只有 `mocore-latest.tar.gz`，两种办法二选一：
> - 先在电脑上解压成 `.tar` 再上传：macOS / Linux 执行 `gunzip -k mocore-latest.tar.gz`（得到 `mocore-latest.tar`）；Windows 用 7-Zip 右键「解压到当前文件夹」**一次**（只解压一层，得到 `.tar` 即可，不要再解第二层）；也可以在飞牛「文件管理」里右键该文件解压一次。
> - 或者直接走下面的「方式二（SSH）」，`docker load` 原生支持 `.tar.gz`，不用解压。
>
> 另外「从 NAS 文件添加」浏览的是 **NAS 上的文件**，不是自己电脑的磁盘：请先把镜像文件通过「文件管理」上传到 NAS 再选。

**方式二（SSH，`.tar` / `.tar.gz` 都直接支持）**：

```bash
sudo docker load -i /vol1/1000/docker/mocore-latest.tar.gz   # 是 .tar 就换成对应文件名
sudo docker images | grep mocore     # 应看到 mocore  latest  ...
```

### 2.3 在飞牛界面新建 Compose 项目

1. 打开 **Docker → Compose → 新增项目**（有的版本按钮叫「新建项目」）。
2. **项目名称**：`mocore`
3. **路径**：选第 1.2 节建好的部署目录 `/vol1/1000/docker/mocore`
4. 选择 **创建 docker-compose.yml**，把下面整段粘贴进代码框（**只需改 volume 冒号前那一段**，换成你自己的书稿数据目录原始路径）：

```yaml
services:
  mocore:
    image: mocore:latest
    container_name: mocore
    restart: unless-stopped
    ports:
      - "8787:8787"                 # 左侧 8787 被占用时可改成 18787，访问时用新端口；右侧 8787 不要动
    volumes:
      - /vol1/1000/novels/mocore:/data   # ← 改成你自己的书稿数据目录原始路径
    environment:
      - TZ=Asia/Shanghai
      - MOCORE_DATA_DIR=/data
      - MOCORE_PORT=8787
    healthcheck:
      test: ["CMD", "python", "-c", "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8787/api/health', timeout=3).status == 200 else 1)"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 10s
```

5. 勾选 **创建项目后立即启动** → 点 **创建**。
6. 在 Compose 列表里点开 `mocore` 项目，看到容器状态变为 **运行中**（绿色），日志最后出现 `Uvicorn running on http://0.0.0.0:8787`。

> 正常启动后，Compose 列表里状态会随着健康检查变绿；「启动中」耗时约 10–20 秒属正常（`start_period` 给了 10 秒）。
> 如果提示拉取镜像失败 / `no such image`：说明第 2.2 步的镜像还没导入成功或名字不是 `mocore:latest`，回到 2.2 再导入一次，然后点项目「启动」。

---

## 3. 路线 B：SSH 源码构建部署

适合要升级版本、改配置、二次开发的场景。飞牛 Docker 界面的 Compose 列表里同样能看到这个项目。

### 3.1 开启 SSH 并登录

1. 飞牛 Web：**系统设置 → SSH** → 打开 **SSH 功能**，并打开 **管理员权限**（允许管理员登录）。
2. 在电脑终端登录（用户名 / 密码 = 你的飞牛管理员账号）：

```bash
ssh 你的飞牛用户名@<NAS-IP>
# 首次会提示 yes 确认；输密码时屏幕不回显属正常
sudo -i        # 切到 root 方便执行 docker 命令（密码同管理员密码）
```

### 3.2 拉源码到部署目录

```bash
mkdir -p /vol1/1000/docker
cd /vol1/1000/docker
git clone https://github.com/BOBTOMY/mocore.git mocore
cd mocore
```

> 仓库目前是私有的。clone 时按 Git 提示输入 GitHub 用户名 + **Personal Access Token**（密码栏填 token，不是账号密码）；
> 或先在你电脑上 clone 好，再把整个 `mocore` 文件夹（不含 `node_modules`）通过飞牛「文件管理」上传到 `/vol1/1000/docker/mocore`。

### 3.3 改 `.env`

```bash
cp .env.example .env
```

用 `nano .env` 或 `vi .env` 改两行（其余默认即可）：

```dotenv
MOCORE_HOST_DATA=/vol1/1000/novels/mocore   # 改成你自己的书稿数据目录原始路径
MOCORE_PORT=8787                             # 宿主机端口被占用时可改，如 18787
TZ=Asia/Shanghai
```

> ⚠️ 默认值 `./data` 会落在源码目录里（`/vol1/1000/docker/mocore/data`），也能用；但推荐单独指到数据目录，以后更新代码不会碰到数据。

**国内网络如果构建慢 / 拉包超时**：编辑 `docker-compose.yml`，把 `build:` 下面的 `args:` 两行注释打开：

```yaml
    build:
      context: .
      args:
        NPM_REGISTRY: https://registry.npmmirror.com
        PIP_INDEX_URL: https://pypi.tuna.tsinghua.edu.cn/simple
```

### 3.4 启动并确认

```bash
cd /vol1/1000/docker/mocore
sudo docker compose up -d --build        # 首次构建约 3–8 分钟（看 NAS CPU 与网络）
sudo docker compose ps                   # 状态应为 Up (healthy) 或 Up (health: starting)
sudo docker compose logs -f --tail=100   # 看到 Uvicorn running on http://0.0.0.0:8787 即可 Ctrl+C 退出
curl http://127.0.0.1:8787/api/health    # 应返回 JSON，status ok
```

（若 `docker compose` 提示未知命令，试 `sudo docker-compose ...`，或改走路线 A。）

### 3.5 升级 / 回滚

```bash
cd /vol1/1000/docker/mocore
git pull
sudo docker compose up -d --build
```

数据都在宿主机数据目录里，升级不会动书稿。回滚：`git checkout <旧提交号>` 后再 `sudo docker compose up -d --build`。

---

## 4. 首次打开与配置（浏览器）

1. 浏览器打开 `http://<NAS-IP>:8787`（首次会自动跳 `/setup`）。
2. **初始化管理员**：填管理员用户名 + 密码（下方「书稿目录」保持默认 `/data/novels` 即可，对应宿主机 `<书稿数据目录>/novels`）→ 进入书架。
3. **确认存储**：书架顶栏右侧点「存储：…」按钮，能看到当前书稿目录与是否可写；如需改，请填以 `/data` 开头的容器内路径（否则重建容器会丢）。
4. **配置模型**：顶栏「模型服务」→ 点预置的 **DeepSeek** → 填 API Key → 点「测试连接」通过 → 保存。
   预置的是 DeepSeek 官方当前两款模型：`deepseek-flash`（V4.1 Flash，快、省）与 `deepseek-v4-pro`（V4 Pro，强），Base URL 为 `https://api.deepseek.com`（无需 `/v1`）。两款都支持思考 / 非思考模式：路由表「思考」列可选 默认（思考·高）/ 非思考 / 思考·高 / 思考·最高（对应官方 `thinking.type` 与 `reasoning_effort: high|max`）。默认路由：规划类任务用 Pro + 思考·高，成文/整理类用 Flash + 非思考。想换模型（任何 OpenAI 兼容接口 / Anthropic / Ollama）就新增一个供应商再改路由。
   - 局域网 Ollama：Base URL 填 `http://<NAS-IP>:11434/v1`（注意容器是 bridge 网络，**不要填 `127.0.0.1`**）。
   - 若用仓库 `docker-compose.yml` 里被打包好的 Ollama（可选）：`sudo docker compose --profile local-llm up -d`，然后 Base URL 填 `http://ollama:11434/v1`。
5. （可选）如果你挂了反向代理，记得在 `.env` / compose 环境里把 `MOCORE_PUBLIC_URL=https://你的域名` 配上。

---

## 5. 5 分钟冒烟验收（测试用）

照着打勾即可，这 8 项覆盖了「部署成功 = 数据服务真的在 NAS 上跑通」：

| # | 操作 | 期望结果 |
|---|---|---|
| 1 | 浏览器打开 `http://<NAS-IP>:8787/api/health` | 返回 JSON：`status` 为 `ok`、`books_dir_writable` 为 `true` |
| 2 | 电脑浏览器走完「初始化管理员 → 书架」 | 进入书架，顶栏能看到「规则包 / 模型服务 / 存储：… / 导入 TXT / ＋ 新建作品」 |
| 3 | 新建一个作品（选线路：爽感 / 质感 / 情感）→ 工作台点「⚡ 一键推进」 | 弹窗里各步骤依次自动完成，第 1 章自动定稿；工作台进度更新 |
| 4 | 工作台点「导出全书 TXT」（或章节页「导出本章 TXT」） | 下载到 `.txt`，内容含第 1 章正文 |
| 5 | 工作台点「快照」进入快照备份页 →「创建快照」 | 列表出现一条快照；SSH 可见 `<书稿数据目录>/novels/<作品ID>/snapshots/xxx.zip` |
| 6 | 书架「导入 TXT」选一个旧稿 → 预览 → 导入 → 章节页「新增章节」 | 旧稿章节按「第 N 章」切分成功；新增章节出现在列表 |
| 7 | **多端**：手机连同一 Wi-Fi，浏览器打开 `http://<NAS-IP>:8787`，登录同一管理员 | 书架、作品、章节与电脑端完全一致；手机浏览器菜单「添加到主屏幕」生成图标。注：真正的离线缓存（Service Worker）需要 HTTPS，纯 `http` 局域网地址只能当快捷方式用 |
| 8 | **持久化**：飞牛 Docker 里重启 `mocore` 容器（或重启 NAS）后再打开 | 登录态/重新登录后，作品、定稿章节、快照、模型 Key 全都还在 |

**落盘核对（SSH，可选）**：

```bash
ls -la /vol1/1000/novels/mocore/                 # 数据根：novels/ 与 settings/
ls -la /vol1/1000/novels/mocore/settings/        # mocore.db、providers.yaml、routes.yaml、app.yaml、.master_key(0600)
ls -la /vol1/1000/novels/mocore/novels/          # 每部作品一个目录
ls -la /vol1/1000/novels/mocore/novels/<作品ID>/ # project.yaml、stages/、chapters/、anchors/、ledger/、snapshots/
```

> 也可以直接在飞牛「文件管理」里打开书稿数据目录看这些文件，书稿是纯 Markdown / YAML / JSON，可直接用文本编辑器打开。

---

## 6. 常见问题（FAQ）

| 现象 | 原因 / 处理 |
|---|---|
| 页面打不开，`/api/health` 也连不上 | ① `sudo docker ps` 看容器是否 Up；② 确认访问的是 NAS 的局域网 IP 不是 `localhost`；③ 端口是不是被别的服务占用了（换 `"18787:8787"` 后访问 18787）；④ 检查飞牛防火墙是否放行 8787/TCP（仅局域网） |
| 容器起不来 / 日志报 `exec format error`、`exec user process caused: exec format error` | 镜像架构不对：多半是在 M 系列 Mac 上默认构建出了 `linux/arm64` 镜像，x86 飞牛跑不了。在电脑上执行 `docker image inspect mocore:latest --format '{{.Os}}/{{.Architecture}}'` 确认是 `linux/amd64`；不是就 `docker buildx build --platform linux/amd64 -t mocore:latest --load .` 重新构建并重新导出导入（或在 NAS 上走路线 B 源码构建，x86 原生） |
| 容器起不来，日志报 `ModuleNotFoundError: No module named 'httpx'` | 这是修复前的旧镜像 / 旧代码。走路线 B 请 `git pull` 后重建；走路线 A 请重新构建导出镜像 |
| 页面时间差 8 小时（显示 UTC） | 旧镜像没装 tzdata。拉最新代码重建（现版本 Dockerfile 已内置 `TZ=Asia/Shanghai` + tzdata），并确认 compose 里有 `TZ=Asia/Shanghai` |
| 「本地镜像 → 添加镜像」里选不到 `.tar.gz` 文件 | 飞牛界面只认 `.tar`：用 `gunzip -k xxx.tar.gz`（电脑/SSH）或 7-Zip / 飞牛文件管理解压一次得到 `.tar` 再导入；或直接用 SSH `sudo docker load -i xxx.tar.gz`（原生支持 gzip，无需解压） |
| 界面 Compose 启动时报拉取失败 / `no such image` / `pull access denied` | 本地还没有 `mocore:latest` 镜像，先按 2.2 导入；确认导入后的镜像名就是 `mocore:latest`（`docker images` 查） |
| 构建时 npm / pip 超时 | 路线 B 打开 `docker-compose.yml` 的 `build.args` 镜像源；路线 A 在电脑上构建时加 `--build-arg`（见 2.1） |
| 拉 `node:22-alpine` / `python:3.12-slim` 基础镜像失败 | 在飞牛 Docker 设置里配镜像加速，或在能联网的电脑上构建并 `docker save` 成 tar 导入（路线 A） |
| 容器里写进去的文件在飞牛「文件管理」里属主是 root | 容器内以 root 运行属正常现象，不影响读写；不要手改 `.mocore/` 目录（运行态状态），改书稿本身用文本编辑器注意 YAML 缩进 |
| 手机上「添加到主屏幕」后没有离线能力 | 正常：Service Worker 只在 HTTPS 或 localhost 下生效。走第 7 节反代加 HTTPS 后自动可用 |
| 同时开多个浏览器标签页改同一章会不会冲突 | 单用户 v1.0 按「最后一次保存生效」处理，建议同一时间只在一个标签页编辑 |
| 忘记管理员密码 / 丢 API Key 解密失败 | 主密钥在 `<数据目录>/settings/.master_key`（0600）。**备份数据目录时务必带上它**；一旦丢失，需要在「模型服务」里重新填一遍所有 API Key（书稿不丢） |
| 磁盘上 `/data/settings` 里有什么 | `mocore.db`（用户/会话）、`providers.yaml`（加密后的 Key）、`routes.yaml`、`app.yaml`（含书稿目录）；全部属于数据目录，备份整目录即可 |

---

## 7. 可选：外网访问（HTTPS / 组网）

### 7.0 先说明：为什么 FNID / FN Connect 打不开 8787

飞牛的 **FN Connect（FNID）** 只中转 fnOS 的 Web 桌面（5666 / 5667）和应用中心里带桌面图标的官方应用，**不是通用的端口转发**，到不了自己用 Docker 跑的自定义端口（8787）。所以「FNID 域名只能登录 NAS、连不上 8787」是正常现象，不是 MoCore 的问题。

外网要用 MoCore，按下面任选一条（推荐顺序）：

| 方案 | 适合谁 | 优点 | 代价 |
|---|---|---|---|
| **A. 异地组网 VPN**（Tailscale / ZeroTier / EasyTier） | 几乎没有公网条件、想最快用上 | 不用买域名、不暴露公网端口、手机电脑装个客户端就用 | 需要每台设备装客户端并登录同一账号；组网 IP 访问是 `http://`，PWA 离线壳仍不可用（功能不受影响） |
| **B. 反代 + HTTPS**（Lucky / Nginx Proxy Manager + 域名 + DDNS） | 有公网 IPv4 或 IPv6、想长期稳定用 | 浏览器直接开域名，手机可装 PWA 离线壳，体验最好 | 要域名、DDNS、证书、端口放行，配置步骤最多 |
| **C. 无公网穿透**（Cloudflare Tunnel / Lucky STUN 穿透 / frp + 公网 VPS） | 没有公网 IP 但想要 B 的体验 | 不用公网端口 | 多一个依赖，速度看中转线路 |

#### 方案 A：异地组网（最省事）

1. 飞牛应用中心搜 **Tailscale** 安装（或 Docker 部署），按引导登录你的 Tailscale 账号（或填 auth key）。
2. 手机 / 电脑装 Tailscale 客户端，登录同一个账号。
3. 在飞牛 Tailscale 管理页看它的 `100.x.x.x` 地址，手机/电脑浏览器打开 `http://100.x.x.x:8787` 即可。
4. 可选：Tailscale 后台打开 **MagicDNS / HTTPS** 后能用 `https://<机器名>.<tailnet>.ts.net` 访问，PWA 离线壳也能启用（配好 HTTPS 后记得给容器加 `MOCORE_PUBLIC_URL`）。

ZeroTier / EasyTier 思路一样：NAS 与手机电脑加入同一个虚拟局域网，用虚拟 IP + 8787 端口访问。

#### 方案 B：反代 + HTTPS（长期方案）

**原则：只反代，不直接暴露 8787。** 飞牛社区常用做法是 Lucky / Nginx Proxy Manager，或飞牛「系统设置 → 安全性 → 证书」上传证书后在任何反代工具里用。

反代目标填 `http://127.0.0.1:8787`（反代与容器在同一台 NAS 上时），并把下面几项配好，否则会出「生成到一半卡住 / 超时 / 导入失败」：

| 配置项 | 值 | 原因 |
|---|---|---|
| 响应缓冲 `proxy_buffering` | `off` | 生成与「一键推进」走 SSE 流式，不关缓冲会攒到结束才吐（后端已发 `X-Accel-Buffering: no`，但部分代理仍会缓冲） |
| 读超时 `proxy_read_timeout` | ≥ `600s` | 一章正文可能生成几分钟 |
| 请求体上限 `client_max_body_size` | `50m` | TXT 旧稿导入 / 快照上传 |
| 透传头 | `Host`、`X-Forwarded-Proto`、`X-Forwarded-For` | 让应用正确识别外部地址 |
| WebSocket 升级头 | 按反代工具默认开启即可 | 未来兼容用，当前不影响 |

配好后在 compose 环境变量里加 `MOCORE_PUBLIC_URL=https://你的域名` 并重建容器。

**Lucky / Nginx Proxy Manager 的要点**：反代指向 `http://127.0.0.1:8787`（如果 Lucky/NPM 本身是 Docker 桥接网络，`127.0.0.1` 是容器自己，改用 NAS 局域网 IP 或 `http://172.17.0.1:8787`）；在反代工具里打开 WebSocket 支持；飞牛防火墙只放行反代工具监听的端口；DDNS 可用飞牛自带的 DDNS 设置或 DDNS-GO，证书用 Lucky / NPM 自带 ACME 自动续签（把证书同步到飞牛：系统设置 → 安全性 → 证书，飞牛桌面 HTTPS 也能复用）。

#### 方案 C：没有公网 IP 时的穿透

- **Cloudflare Tunnel**：Docker 跑 `cloudflared`，在 Cloudflare Zero Trust 建 Tunnel 指向 `http://<NAS局域网IP>:8787` 并绑定域名，自带 HTTPS，不用开任何入站端口；国内访问 Cloudflare 边缘速度一般，但日常写作够用。
- **Lucky 的 STUN 穿透**：Lucky 自带内网穿透功能，可在无公网 IPv4 时配合 STUN 打洞使用（取决于运营商 NAT 类型）。
- **frp**：一台有公网 IP 的 VPS 做 frps，NAS 上 frpc 把 8787 转出去，再在 VPS 或 Lucky 上加 HTTPS——最可控但要一台 VPS。

> 飞牛社区还有把 Docker 应用「伪装成应用中心应用」走 FN Connect 中转的非官方做法（改应用注册信息），版本升级易失效且非官方支持，不建议生产使用。

---

## 8. 卸载与迁移

- **停用**：飞牛 Docker → Compose → `mocore` 项目点「停止」/「删除项目」（或 SSH `sudo docker compose down`）。容器删了数据目录仍在，下次重新创建项目指向同一数据目录即恢复。
- **迁移到新 NAS / 新机器**：停容器 → 把整个书稿数据目录（含 `settings/.master_key`）拷到新机器 → 在新机器按本文重新部署，volume 指向新路径。
- **备份**：定期备份整个书稿数据目录即可（含书稿 + 账号 + 加密 Key + 快照）。`settings/.master_key` 属于敏感文件，不要传到公开网盘。

---

## 附录 A：飞牛界面路径速查

| 要做的事 | 在飞牛里的位置 |
|---|---|
| 管理容器 / 镜像 / Compose | 桌面 **Docker**（应用中心可确认已安装） |
| 新建 Compose 项目 | Docker → **Compose** → 新增项目 |
| 导入本地镜像 | Docker → **本地镜像** → 导入 |
| 看容器日志 | Docker → 容器 → `mocore` → 日志 |
| 拿文件夹「原始路径」 | 文件管理 → 右键文件夹 → 详细信息 → **复制原始路径** |
| 开启 SSH | 系统设置 → **SSH** → 打开「SSH 功能」与「管理员权限」 |
| 上传 / 下载证书 | 系统设置 → 安全性 → 证书 |
| 查看书稿文件 | 文件管理 → 打开书稿数据目录（`vol1/1000/novels/mocore`） |

## 附录 B：环境变量速查

| 变量 | 默认 | 说明 |
|---|---|---|
| `MOCORE_HOST_DATA` | `./data` | 仅 Compose 用：宿主机上的数据目录（挂到容器 `/data`） |
| `MOCORE_PORT` | `8787` | 仅 Compose 用：宿主机对外端口（容器内固定 8787） |
| `TZ` | `Asia/Shanghai` | 时区 |
| `MOCORE_DATA_DIR` | `/data` | 容器内数据根目录（设置、书稿默认在其下 `novels/`） |
| `MOCORE_BOOKS_DIR` | `/data/novels` | 容器内书稿目录，可在初始化页 / 书架「存储」里改，改完写入 `settings/app.yaml` |
| `MOCORE_MASTER_KEY` | 自动生成于 `settings/.master_key` | base64 32 字节主密钥；不设则首次保存 API Key 时自动生成 |
| `MOCORE_PUBLIC_URL` | 空 | 走反向代理时填外部地址（如 `https://write.example.com`） |
