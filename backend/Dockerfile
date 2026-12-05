FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY backend/pyproject.toml ./backend/pyproject.toml
COPY backend/loomform ./backend/loomform
COPY licenses.yaml ./licenses.yaml
RUN pip install "./backend[postgres,s3]" && useradd --system --uid 10001 loomform && mkdir /data && chown loomform /data
ENV LOOMFORM_LICENSES_FILE=/app/licenses.yaml LOOMFORM_DATA_DIR=/data
USER loomform
EXPOSE 8000
CMD ["uvicorn", "loomform.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
