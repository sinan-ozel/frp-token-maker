FROM python:3.12-slim

RUN pip install --no-cache-dir "numpy>=2.0" "pillow>=11.0.0"

WORKDIR /generate
COPY src/ ./src/

# Writes the PNGs and manifest.json into /frames (the repo's frames/,
# volume-mounted by docker-compose.yaml). Extra args: only these frame ids.
ENTRYPOINT ["python", "src/generate.py", "/frames"]
