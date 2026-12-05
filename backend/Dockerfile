# The Loomform API and CPU worker. NOT BUILT in the development sandbox (no container runtime there):
# expect to fix small things on the first build.
#
#   docker build -f backend/Dockerfile -t loomform-backend .                      # API and queue only
#   docker build -f backend/Dockerfile --build-arg WITH_TOOLS=1 -t loomform-backend .   # also finishing, props and video
#
# WITH_TOOLS=1 adds FFmpeg (from Debian, a GPL build with x264) and Blender as the `bpy` Python module
# (GPL-3.0, 4.2 LTS, about 300 MB). Both are only started as separate programs by Loomform. If you publish
# or give this image to other people, the GPL terms for those parts apply to the image. See licenses.yaml.
FROM python:3.11-slim
ARG WITH_TOOLS=0
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN if [ "$WITH_TOOLS" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends ffmpeg libxxf86vm1 libxfixes3 libxi6 libxkbcommon0 libgl1 libsm6 libxrender1 libegl1 \
      && rm -rf /var/lib/apt/lists/*; \
    fi
COPY backend/pyproject.toml ./backend/pyproject.toml
COPY backend/loomform ./backend/loomform
COPY licenses.yaml ./licenses.yaml
RUN pip install "./backend[postgres,s3]" \
    && if [ "$WITH_TOOLS" = "1" ]; then pip install "bpy==4.2.23"; fi \
    && useradd --system --uid 10001 --create-home loomform && mkdir /data && chown loomform /data
# With the tools, point Loomform at them. Blender runs as `python script.py` through the bpy module.
ENV LOOMFORM_LICENSES_FILE=/app/licenses.yaml LOOMFORM_DATA_DIR=/data
USER loomform
EXPOSE 8000
CMD ["uvicorn", "loomform.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
