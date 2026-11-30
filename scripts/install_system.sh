#!/usr/bin/env bash
# Shared system layer for root Dockerfile and space/Dockerfile (single source of truth).
# All versions live-verified: Blender 4.5.14 LTS, Node 22.14.0 LTS, @gltf-transform/cli 4.5.1, VRM 4.10.5.
set -euo pipefail

BLENDER_VER="${BLENDER_VER:-4.5.14}"
BLENDER_MAJOR="${BLENDER_VER%.*}"
NODE_VER="${NODE_VER:-22.14.0}"
GLTF_TRANSFORM_VER="${GLTF_TRANSFORM_VER:-4.5.1}"
VRM_ADDON_VER="${VRM_ADDON_VER:-4.10.5}"

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
  git ripgrep ffmpeg curl ca-certificates xz-utils unzip fonts-dejavu-core \
  libxi6 libxxf86vm1 libxfixes3 libxrender1 libgl1 libegl1 \
  libxkbcommon0 libsm6 libice6 libgomp1 libx11-6 libxext6 libglib2.0-0
rm -rf /var/lib/apt/lists/*

id -u user >/dev/null 2>&1 || useradd -m -u 1000 -s /bin/bash user

# Node LTS + @gltf-transform/cli
mkdir -p /opt/node
curl -fsSL "https://nodejs.org/dist/v${NODE_VER}/node-v${NODE_VER}-linux-x64.tar.xz" -o /tmp/node.tar.xz
tar -xJf /tmp/node.tar.xz -C /opt/node --strip-components=1
rm -f /tmp/node.tar.xz
export PATH="/opt/node/bin:${PATH}"
npm install -g --no-audit --no-fund "@gltf-transform/cli@${GLTF_TRANSFORM_VER}" || echo "WARN: gltf-transform skipped"
npm cache clean --force >/dev/null 2>&1 || true

# Blender LTS + SHA-256 verification + Pillow inside Blender Python
BL_TAR="blender-${BLENDER_VER}-linux-x64.tar.xz"
mkdir -p /opt/blender
curl -fsSL "https://download.blender.org/release/Blender${BLENDER_MAJOR}/${BL_TAR}" -o /tmp/blender.tar.xz
if curl -fsSL "https://download.blender.org/release/Blender${BLENDER_MAJOR}/blender-${BLENDER_VER}.sha256" -o /tmp/blender.sha256; then
  WANT="$(grep "${BL_TAR}" /tmp/blender.sha256 | awk '{print $1}')"
  GOT="$(sha256sum /tmp/blender.tar.xz | awk '{print $1}')"
  if [ -n "${WANT}" ] && [ "${WANT}" != "${GOT}" ]; then
    echo "ERROR: Blender sha256 mismatch" >&2
    exit 1
  fi
fi
tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1
rm -f /tmp/blender.tar.xz /tmp/blender.sha256
"/opt/blender/${BLENDER_MAJOR}/python/bin/python3.11" -m pip install --no-cache-dir Pillow==10.4.0

# VRM Add-on for Blender (fail-soft)
(
  curl -fsSL "https://github.com/saturday06/VRM-Addon-for-Blender/archive/refs/tags/${VRM_ADDON_VER}.tar.gz" -o /tmp/vrm.tar.gz
  mkdir -p /tmp/vrm_src
  tar -xzf /tmp/vrm.tar.gz -C /tmp/vrm_src --strip-components=1
  cp -r /tmp/vrm_src/src/io_scene_vrm "/opt/blender/${BLENDER_MAJOR}/scripts/addons_core/io_scene_vrm"
  rm -rf /tmp/vrm.tar.gz /tmp/vrm_src
) || echo "WARN: VRM add-on install skipped"
