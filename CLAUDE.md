# CLAUDE.md — frp-token-maker

REST API + MCP server (one process) that turns photos into round RPG
tokens: every face found in a picture is put in a frame, one RGBA PNG per
face. Every dev operation runs through Docker Compose — Docker is the only
requirement.

## Architecture

```
frp_token_maker/
  main.py        ← FastAPI app: REST router + /healthz, MCP app mounted at "/"
                   (serves /mcp), OpenAPI post-processing
  api.py         ← REST routes (/api/v1) + OpenAPI examples
  mcp_server.py  ← FastMCP tools; same TokenMaker calls as the REST routes
  maker.py       ← TokenMaker: in-memory uploads (TTL), stock frames, pipeline
  tokens.py      ← image decoding, frame-opening detection, crop, compositing
  faces.py       ← YuNet face detection
  models.py      ← Pydantic request/response models shared by REST and MCP
  config.py      ← env-var settings
  assets/sample.png  ← built-in upload `sample` (same as tests/fixtures/faces.png)
  __init__.py    ← __version__ (CI reads it with a regex)
frames/          ← stock frames (RGBA PNGs) + manifest.json, copied into the image
frames/generate/ ← procedural frame renderer (own docker-compose); output is CC0
```

- REST and MCP must stay in step: add an operation to `TokenMaker`, then
  expose it in both `api.py` and `mcp_server.py`.
- The YuNet ONNX model is downloaded at image build time (Dockerfile, pinned
  commit + sha256). Detection runs on a copy downscaled to
  `DETECT_MAX_SIDE`; crops come from the original.
- Compositing works for any frame shape: the opening is the alpha<128 region
  connected to the centre (grown ~1%); the square crop covers its bbox, is
  masked to it, and the frame is composited on top. Opaque centre /
  unenclosed opening → `InvalidFrameError` (REST 422 with FastAPI's
  validation-error shape, `loc: ["body", "frame"]`; MCP tool error).
- Responses avoid `null` (FastAPI drops nulls from OpenAPI examples, which
  breaks pytest-openapi's example comparison); e.g. `score` is `0` for
  `whole_image` tokens.
- Uploads live in memory with a TTL — fine for one replica only.

## Conventions

- Tools take one Pydantic model argument (`input`) with detailed `Field`
  descriptions (`list_frames` takes none). Required inputs carry
  `json_schema_extra={"not": {"type": "null"}}` (`models.NOT_NULL`).
- Invalid tool input is a tool execution error (`isError: true`), per the MCP
  spec (2025-11-25) — FastMCP's default. Never pass
  `--mcp-tools-legacy-invalid-params`.
- Every OpenAPI field needs a description and every response an example
  (pytest-openapi enforces it). `main._openapi` adds descriptions to FastAPI's
  built-in schemas.

## Testing

`tests/docker-compose.yaml`: `mcp-server` → `test`:

```
pytest --mcp-tools=http://mcp-server:8000 --openapi=http://mcp-server:8000 \
       --openapi-ignore='/(image|uploads)$' \
       --openapi-no-strict-example-checking tests/
```

- pytest-openapi only sends JSON, so `POST /uploads` (multipart) and the
  binary `GET /frames/{id}/image` are ignored there and tested in
  `tests/test_api.py`.
- pytest-openapi runs in **lenient** mode: it generates `/tokens` bodies
  from the schema, and their made-up upload ids get the documented 404,
  which strict mode would count as failures. Lenient mode accepts any
  documented status and checks it against its schema. `tests/test_api.py`
  checks the exact behaviour (token counts, sizes, alpha).
- Id fields (`image`, `frame`, `upload_id`) have no `pattern`:
  pytest-openapi 0.3.1 enumerated every match of a pattern, which never
  finishes for a 32-hex-digit id (fixed in 0.3.2). With >= 0.3.2, patterns
  whose first alternative is always valid (`^(sample|[0-9a-f]{32})$`) plus
  `image`/`frame` as the first body fields would allow strict mode again.
- Keep the `/tokens` example at exactly one token (the `sample` photo has
  one face) and build the `/frames` example from the manifest.
- Fixtures: `tests/fixtures/faces.png` (synthetic face, score ~0.89, so tests
  use `score_threshold=0.5`); the two-face picture, custom frames and the
  no-face picture are built in `conftest.py`.

## Frames

`frames/manifest.json` lists `id, name, description, file, license, author,
source_url`. The generator rewrites its own entries and keeps hand-added ones,
so CC/CC-BY frames can be dropped in with attribution. Re-render with the
`generate-frames` VS Code task (deterministic; takes a few minutes).

## Tooling

reformat (black, docformatter, isort), lint (ruff), docs-validate (mkdocs),
inspector (server + MCP Inspector on :6274) — each a docker-compose under its
own folder; VS Code tasks in `.vscode/tasks.json`. Dependency groups in
`pyproject.toml`: base (server), `.[test]`, `.[dev]`, `.[docs]`.

## CI/CD

`.github/workflows/ci.yaml`: reformat (auto-commits on non-main branches) →
lint + test → on `main`, `publish` pushes the image to Docker Hub (secrets
`DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN`). Bumping `__version__` above the last
tag cuts a stable release (`<version>` + `latest`, tag `v<version>`, GitHub
Release, docs via mike); other code changes on `main` push a
`<version>.dev<timestamp>` image. Nothing is released if only docs/CI files
changed since the last tag.

Releases run on every push to `main`, which includes merged pull requests.
