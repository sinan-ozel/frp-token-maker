FROM python:3.12-slim

# OCI build-time arguments — populated by CI from pyproject.toml and git context.
# Default to empty strings so local builds work without --build-arg.
ARG VERSION
ARG BUILD_DATE
ARG GIT_REVISION
ARG TITLE
ARG DESCRIPTION
ARG AUTHORS
ARG LICENSES
ARG SOURCE_URL
ARG DOCS_URL
ARG IMAGE_URL

# YuNet face detector (MIT, opencv_zoo), pinned to a commit and checksum.
ARG YUNET_URL=https://github.com/opencv/opencv_zoo/raw/f12e12798e8314f7c074a6656816c048dcc95b7a/models/face_detection_yunet/face_detection_yunet_2023mar.onnx
ARG YUNET_SHA256=8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4

WORKDIR /app

RUN mkdir -p /app/models \
    && python -c "import urllib.request, sys; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" \
       "${YUNET_URL}" /app/models/face_detection_yunet_2023mar.onnx \
    && echo "${YUNET_SHA256}  /app/models/face_detection_yunet_2023mar.onnx" | sha256sum -c -

COPY pyproject.toml .
COPY frp_token_maker/ ./frp_token_maker/

RUN pip install --no-cache-dir -e "."

COPY frames/manifest.json frames/*.png ./frames/

EXPOSE 8000

# https://github.com/opencontainers/image-spec/blob/main/annotations.md
LABEL org.opencontainers.image.title="${TITLE}" \
      org.opencontainers.image.description="${DESCRIPTION}" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.authors="${AUTHORS}" \
      org.opencontainers.image.licenses="${LICENSES}" \
      org.opencontainers.image.source="${SOURCE_URL}" \
      org.opencontainers.image.documentation="${DOCS_URL}" \
      org.opencontainers.image.url="${IMAGE_URL}" \
      org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.revision="${GIT_REVISION}"

CMD ["python", "-m", "frp_token_maker"]
