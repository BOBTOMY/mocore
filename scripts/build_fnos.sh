#!/usr/bin/env bash
# 构建飞牛 fnOS 应用包（.fpk）。
#
# 用法（仓库根目录）：
#   bash scripts/build_fnos.sh                      # 使用已导入的开发者证书签名
#   FNPACK_NOSIGN=1 bash scripts/build_fnos.sh      # 生成未签名调试包（仅本机调试，不能分发）
#   FNPACK_KEY=developer.key FNPACK_CERT=developer.crt bash scripts/build_fnos.sh
#
# 依赖：fnpack（建议 1.3.4）：
#   curl -fsSL -o fnpack https://static2.fnnas.com/fnpack/fnpack-1.3.4-linux-amd64 && chmod +x fnpack && sudo mv fnpack /usr/local/bin/
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

FNPACK="${FNPACK_BIN:-fnpack}"
if ! command -v "$FNPACK" >/dev/null 2>&1 && [ ! -x "$FNPACK" ]; then
  echo "未找到 fnpack。请先下载并放到 PATH：https://developer.fnnas.com/docs/cli/fnpack/" >&2
  echo "  curl -fsSL -o fnpack https://static2.fnnas.com/fnpack/fnpack-1.3.4-linux-amd64 && chmod +x fnpack" >&2
  exit 1
fi

VERSION="$(grep -E '^version' fnos/mocore/manifest | head -1 | cut -d= -f2 | tr -d '[:space:]')"
COMPOSE="fnos/mocore/app/docker/docker-compose.yaml"
if ! grep -q "image: ghcr.io/bobtomy/mocore:${VERSION}" "$COMPOSE"; then
  echo "警告：$COMPOSE 中的镜像 tag 与 manifest version=${VERSION} 不一致，安装后可能拉不到对应版本镜像。" >&2
fi

mkdir -p dist
rm -f "dist/mocore_${VERSION}_x86.fpk"

if [ -n "${FNPACK_KEY:-}" ] && [ -n "${FNPACK_CERT:-}" ]; then
  "$FNPACK" build --directory fnos/mocore --key "$FNPACK_KEY" --cert "$FNPACK_CERT"
elif [ "${FNPACK_NOSIGN:-0}" = "1" ] || [ "${FNPACK_NOSIGN:-0}" = "true" ]; then
  "$FNPACK" build --nosign --directory fnos/mocore
else
  if ! "$FNPACK" build --directory fnos/mocore; then
    echo "签名构建失败：请先用 fnpack cert import 导入飞牛开发者证书，或设置 FNPACK_NOSIGN=1 生成未签名调试包。" >&2
    exit 1
  fi
fi

mv mocore.fpk "dist/mocore_${VERSION}_x86.fpk"
echo "完成：dist/mocore_${VERSION}_x86.fpk"
