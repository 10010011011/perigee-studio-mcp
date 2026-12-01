# Phone-friendly Hugging Face Space Dockerfile (upload only this + space/README.md)
# Replace OWNER/PERIGEE_SERVER_REPO below with your public GitHub server repo!
FROM python:3.11-slim-bookworm

ARG SERVER_REPO=10010011011/perigee-studio-mcp
ARG SERVER_BRANCH=main
ARG BLENDER_VER=4.5.14
ARG BLENDER_MAJOR=4.5
ARG VRM_ADDON_VER=4.10.5
ARG NODE_VER=22.14.0
ARG GLTF_TRANSFORM_VER=4.5.1

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PORT=7860 \
    HOME=/home/user \
    STUDIO_HOME=/home/user \
    WORKSPACE_DIR=/home/user/workspace \
    BLENDER_BIN=/opt/blender/blender \
    BLENDER_USER_EXTENSIONS=/opt/blender-extensions \
    PATH="/opt/blender:/opt/node/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends \
    git ripgrep ffmpeg curl ca-certificates xz-utils \
    libxi6 libxxf86vm1 libxfixes3 libxrender1 libgl1 libegl1 \
    libxkbcommon0 libsm6 libice6 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL "https://nodejs.org/dist/v${NODE_VER}/node-v${NODE_VER}-linux-x64.tar.xz" -o /tmp/node.tar.xz \
    && mkdir -p /opt/node && tar -xJf /tmp/node.tar.xz -C /opt/node --strip-components=1 && rm /tmp/node.tar.xz \
    && npm install -g "@gltf-transform/cli@${GLTF_TRANSFORM_VER}" && npm cache clean --force

RUN curl -fsSL "https://download.blender.org/release/Blender${BLENDER_MAJOR}/blender-${BLENDER_VER}-linux-x64.tar.xz" -o /tmp/blender.tar.xz \
    && mkdir -p /opt/blender && tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1 && rm /tmp/blender.tar.xz \
    && /opt/blender/${BLENDER_MAJOR}/python/bin/python3.11 -m pip install --no-cache-dir Pillow==10.4.0

RUN (curl -fsSL "https://github.com/saturday06/VRM-Addon-for-Blender/archive/refs/tags/${VRM_ADDON_VER}.tar.gz" -o /tmp/vrm.tar.gz \
    && mkdir -p /tmp/vrm_src && tar -xzf /tmp/vrm.tar.gz -C /tmp/vrm_src --strip-components=1 \
    && cp -r /tmp/vrm_src/src/io_scene_vrm "/opt/blender/${BLENDER_MAJOR}/scripts/addons_core/io_scene_vrm" \
    && rm -rf /tmp/vrm.tar.gz /tmp/vrm_src) || echo "WARN: VRM add-on install skipped"

RUN useradd -m -u 1000 user && mkdir -p /app /home/user/workspace && chown -R user:user /app /home/user

# Cache-bust step so Space rebuild always pulls the newest commit from GitHub
ADD "https://api.github.com/repos/${SERVER_REPO}/git/refs/heads/${SERVER_BRANCH}" /tmp/git_ref.json
RUN git clone --depth=1 -b "${SERVER_BRANCH}" "https://github.com/${SERVER_REPO}.git" /app \
    && pip install --no-cache-dir -r /app/requirements.txt \
    && chown -R user:user /app /home/user

WORKDIR /app
USER user
EXPOSE 7860
CMD ["python", "-m", "server.app"]
