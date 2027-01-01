# MoCore Desktop（Windows）

墨核 MoCore 的 Windows 桌面壳（Tauri 2）。启动时拉起 PyInstaller 打包的本地后端 `mocore-server`（见仓库根目录 `mocore-server.spec`），再打开内置 WebView2 加载本机服务。

完整说明（构建、数据目录、签名、验收清单）见 `../docs/08-多端打包指南-Windows与飞牛.md`。

快速构建（在仓库根目录，Windows PowerShell）：

```powershell
python scripts\build_sidecar.py --skip-frontend   # 需先用 npm 构建 frontend/dist
cd desktop
npm install
npx tauri build
# 产物：src-tauri\target\release\bundle\nsis\MoCore_1.0.0_x64-setup.exe
```

目录说明：

- `src-tauri/src/main.rs`：选随机端口、启动/探活/回收 sidecar、启动页跳转、外链拦截、单实例
- `src-tauri/tauri.conf.json`：NSIS 安装包配置、资源（`binaries/mocore-server/`）与图标
- `src-tauri/binaries/mocore-server/`：sidecar 拷贝目录（构建产物，不入库）
- `../frontend/public/desktop-loading.html`：内嵌启动 / 失败提示页
