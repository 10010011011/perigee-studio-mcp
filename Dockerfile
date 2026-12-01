FROM python:3.11-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PORT=7860 \
    HOME=/home/user \
    STUDIO_HOME=/home/user \
    WORKSPACE_DIR=/home/user/workspace \
    BLENDER_BIN=/opt/blender/blender \
    BLENDER_USER_EXTENSIONS=/opt/blender-extensions \
    PATH="/opt/blender:/opt/node/bin:${PATH}"

COPY scripts/install_system.sh /tmp/install_system.sh
RUN bash /tmp/install_system.sh && rm -f /tmp/install_system.sh

WORKDIR /app
COPY --chown=user:user requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY --chown=user:user . /app
RUN mkdir -p /home/user/workspace && chown -R user:user /app /home/user

USER user
EXPOSE 7860
CMD ["python", "-m", "server.app"]
