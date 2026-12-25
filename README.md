![CI/CD](https://github.com/sinan-ozel/frp-token-maker/actions/workflows/ci.yaml/badge.svg?branch=main)
![License](https://img.shields.io/github/license/sinan-ozel/frp-token-maker.svg)
[![Docker Pulls frp-token-maker](https://img.shields.io/docker/pulls/sinanozel/frp-token-maker?label=docker%20pulls%20frp-token-maker)](https://hub.docker.com/r/sinanozel/frp-token-maker)

# frp-token-maker

Turns photos into round RPG tokens. Upload a picture: every face in it is
found, cropped and put in a token frame, one transparent PNG per face.

One process serves both a **REST API** (OpenAPI at `/docs`) and an **MCP
server** (`/mcp`, Streamable HTTP), so the same token maker is available to
scripts, web apps and AI assistants.

- Face detection: [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)
  (MIT, CPU-only, milliseconds per photo), downloaded into the image at build
  time.
- Five stock frames (all CC0), or **any frame you upload**: a PNG with a
  transparent opening in the middle.
- Synchronous: one request in, tokens out.

| classic-fantasy | steampunk | arcanapunk | sylvan | infernal |
|---|---|---|---|---|
| ![](frames/classic-fantasy.png) | ![](frames/steampunk.png) | ![](frames/arcanapunk.png) | ![](frames/sylvan.png) | ![](frames/infernal.png) |

---

## Run it

```bash
docker build -t frp-token-maker .
docker run --rm -p 8000:8000 frp-token-maker
```

- REST docs: http://localhost:8000/docs
- MCP endpoint: http://localhost:8000/mcp
- Health: http://localhost:8000/healthz

---

## REST API (`/api/v1`)

| Method | Path | What it does |
|---|---|---|
| `POST` | `/uploads` | Multipart `file` (PNG/JPEG/WebP): a photo **or** a frame. Returns `{upload_id, width, height, has_transparency, expires_in}`. |
| `POST` | `/tokens` | JSON options (below) → `{image_width, image_height, frame, fit, faces_detected, tokens: [...]}`; each token has `face`, `crop`, `score`, `width`, `height` and `image_base64` (RGBA PNG). |
| `GET` | `/frames` | The stock frames, with license and attribution. |
| `GET` | `/frames/{id}/image` | A stock frame as PNG (`?size=` to resize). |

Try it without uploading anything: the built-in upload `sample` is a test
portrait.

```bash
curl -s localhost:8000/api/v1/tokens -H 'content-type: application/json' \
  -d '{"image": "sample", "frame": "steampunk", "size": 512, "score_threshold": 0.5}'
```

With your own photo and frame:

```bash
PHOTO=$(curl -s -F file=@party.jpg localhost:8000/api/v1/uploads | jq -r .upload_id)
FRAME=$(curl -s -F file=@my-frame.png localhost:8000/api/v1/uploads | jq -r .upload_id)
curl -s localhost:8000/api/v1/tokens -H 'content-type: application/json' \
  -d "{\"image\": \"$PHOTO\", \"frame\": \"$FRAME\"}" \
  | jq -r '.tokens[0].image_base64' | base64 -d > token-0.png
```

### Token options

| Field | Default | Meaning |
|---|---|---|
| `image` | — | `upload_id` of the photo, or `sample`. |
| `frame` | `classic-fantasy` | A stock frame id, or the `upload_id` of an uploaded frame. |
| `fit` | `face_to_frame` | `face_to_frame`: the token has the frame's size and the face is scaled into it. `frame_to_face`: the frame is scaled so its opening matches the face crop, keeping the face at its original resolution. |
| `size` | `0` | Resize each token so its longer side is this many pixels; `0` keeps the natural size. |
| `margin` | `0.35` | Room around the face, as a fraction of the face size on each side. The crop is squared up and kept inside the photo. |
| `score_threshold` | `0.7` | Minimum detector confidence. Lower it for paintings or small faces. |
| `nms_threshold` | `0.3` | Overlap threshold for merging duplicate detections. |
| `max_faces` | `10` | At most this many tokens, most confident faces first. |
| `no_face` | `skip` | No face found: `skip` returns no tokens; `whole_image` makes one token from the centred square of the photo. |

Errors: unknown or expired upload / frame → `404`; an unreadable image, or a
frame without an enclosed transparent opening → `422` (FastAPI's validation
error shape); too many pixels → `413`.

---

## MCP tools

| Tool | What it does |
|---|---|
| `make_tokens` | `input`: the photo as `image_base64` **or** `upload_id` (from the REST API, or `sample`), an optional custom frame as `frame_base64`, plus the options above (`size` defaults to 512 here). Returns a JSON summary and one PNG `ImageContent` per token. |
| `list_frames` | The stock frames. |
| `preview_frame` | One stock frame's details and a small image of it. |

Connect any MCP client that supports Streamable HTTP to
`http://<host>:8000/mcp`.

---

## Frames

A frame is any RGBA PNG. Its **opening** is the transparent (alpha < 128)
region connected to the centre; the face crop is scaled to cover it, masked
to it, and the frame is drawn on top. The opening is grown by about 1% so
the photo slides under the ring's inner edge. Anything outside the frame
stays transparent, so non-round frames work too. Frames with an opaque
centre, or whose transparent centre reaches the image edge, are rejected.

The stock frames are rendered procedurally by
[`frames/generate/src/generate.py`](frames/generate/src/generate.py) and
dedicated to the public domain
([CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)).
[`frames/manifest.json`](frames/manifest.json) records each frame's
license, author and source. To add CC-licensed art, drop the PNG into
`frames/` and add a manifest entry with its attribution. The generator keeps
entries it did not create.

---

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` / `HOST` | `8000` / `0.0.0.0` | Where to listen. |
| `SERVER_NAME` | `frp-token-maker` | MCP server and OpenAPI title. |
| `UPLOAD_TTL_SECONDS` | `3600` | How long uploads are kept (in memory). |
| `MAX_UPLOADS` | `200` | Oldest uploads are evicted beyond this. |
| `MAX_UPLOAD_BYTES` | `26214400` | Largest accepted upload (25 MB). |
| `MAX_IMAGE_PIXELS` | `50000000` | Largest accepted image, in pixels. |
| `DETECT_MAX_SIDE` | `1920` | Photos are downscaled to this for detection (crops use the original). |
| `FRAMES_DIR` | `/app/frames` | Stock frames and `manifest.json`. |
| `MODEL_PATH` | `/app/models/face_detection_yunet_2023mar.onnx` | YuNet model. |

Uploads live in the server's memory, so run one replica (or pin clients to
one).

---

## Limitations

- YuNet is trained on photos. Painted or drawn characters may not be
  detected; lower `score_threshold` or use `no_face: whole_image`.
- `frame_to_face` scales the frame up for faces that are large in the photo,
  which can soften the frame's detail. Use `face_to_frame` or `size` if that
  matters.

---

## Development

Docker is the only requirement.

| Task | Command |
|---|---|
| Test | `docker compose -f tests/docker-compose.yaml up --build --abort-on-container-exit --exit-code-from test` |
| Lint | `docker compose -f lint/docker-compose.yaml up --build --abort-on-container-exit` |
| Reformat | `docker compose -f reformat/docker-compose.yaml up --build --abort-on-container-exit` |
| Re-render frames | `docker compose -f frames/generate/docker-compose.yaml up --build --abort-on-container-exit` |
| MCP Inspector | `docker compose -f inspector/docker-compose.yaml up --build`, then open http://localhost:6274 |

All of these are also VS Code tasks (`.vscode/tasks.json`).

Tests run against a live server with
[pytest-mcp-tools](https://github.com/sinan-ozel/pytest-mcp-tools) (MCP
contract) and [pytest-openapi](https://github.com/sinan-ozel/pytest-openapi)
(REST contract), plus `tests/test_api.py` and `tests/test_mcp.py` for the
token images themselves.

CI (`.github/workflows/ci.yaml`): reformat → lint + test → on `main`, publish
the image to Docker Hub (needs the `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`
secrets). Bump `__version__` in `frp_token_maker/__init__.py` to cut a stable
release; other code changes publish a dev image.

## License

Code: MIT. Stock frames: CC0 1.0. YuNet model: MIT (OpenCV Zoo).
