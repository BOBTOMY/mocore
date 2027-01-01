# MoCore fnOS 应用包（.fpk）

`fnos/mocore/` 是标准 fnpack 项目（Docker 模板），把墨核 MoCore 的单容器镜像包装成飞牛应用中心可安装的 `.fpk`。

完整说明见 `../docs/08-多端打包指南-Windows与飞牛.md`。

快速构建（在仓库根目录）：

```bash
FNPACK_NOSIGN=1 bash scripts/build_fnos.sh   # 未签名调试包 → dist/mocore_1.0.0_x86.fpk
bash scripts/build_fnos.sh                   # 使用 fnpack 已导入的开发者证书签名
```

要点：

- 镜像：`ghcr.io/bobtomy/mocore:1.0.0`（由 `.github/workflows/build-fnos.yml` 构建推送；或本地 `docker save` / `docker load` 导入同名镜像）
- 端口：向导 `wizard_port`（默认 8787，可在应用设置里改），manifest `service_port=${wizard_port}`（需 fnOS ≥ 1.2.1200）
- 数据：`${TRIM_PKGVAR}/data:/data`（书稿 `/data/novels`、配置 `/data/settings`）
- 卸载：向导选择保留（默认）或删除应用数据
- 生命周期：`cmd/main` 在 status 时执行幂等 `docker compose -p "$TRIM_APPNAME" up -d`；`cmd/install_callback` 以包用户创建数据目录；`cmd/config_callback` 不执行 docker
