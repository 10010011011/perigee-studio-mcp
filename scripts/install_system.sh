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

# VRM Add-on (fail-soft). Blender 4.2+ ships it ONLY on extensions.blender.org; the GitHub tags are notice-only stubs.
export BLENDER_USER_EXTENSIONS="/opt/blender-extensions"
mkdir -p "${BLENDER_USER_EXTENSIONS}"
(
  curl -fsSL "https://extensions.blender.org/api/v1/extensions/?blender_version=${BLENDER_VER}" -o /tmp/ext_index.json
  VRM_URL="$(python3 -c "
import json
d = json.load(open('/tmp/ext_index.json'))
print(next((e['archive_url'] for e in d.get('data', []) if e.get('id') == 'vrm'), ''))
")"
  [ -n "${VRM_URL}" ]
  curl -fsSL "${VRM_URL}" -o /tmp/vrm_ext.zip
  for repo in blender_org user_default; do
    mkdir -p "${BLENDER_USER_EXTENSIONS}/${repo}/vrm"
    unzip -q -o /tmp/vrm_ext.zip -d "${BLENDER_USER_EXTENSIONS}/${repo}/vrm"
  done
  chmod -R a+rwX "${BLENDER_USER_EXTENSIONS}"
  rm -f /tmp/ext_index.json /tmp/vrm_ext.zip
  # build-time check: log which module name actually enables
  "/opt/blender/blender" -b --factory-startup --python-expr "
import addon_utils
for n in ('bl_ext.blender_org.vrm', 'bl_ext.user_default.vrm', 'io_scene_vrm'):
    if addon_utils.enable(n, default_set=False, persistent=False):
        print('VRM_OK', n); break
else:
    print('VRM_NOT_ENABLED')
" 2>&1 | grep -E "VRM_OK|VRM_NOT_ENABLED" || true
) || echo "WARN: VRM add-on install skipped"
