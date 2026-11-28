## What does this PR do?


## Pre-PR checklist

All of these run through Docker Compose — no local Python needed.

### Required

- [ ] **Tests pass** — `docker compose -f tests/docker-compose.yaml up --build --abort-on-container-exit --exit-code-from test`
- [ ] **Lint passes** — `docker compose -f lint/docker-compose.yaml up --build --abort-on-container-exit`
- [ ] **Code is reformatted** — `docker compose -f reformat/docker-compose.yaml up --build --abort-on-container-exit`
      (CI will commit formatting fixes back to your branch, but running it locally avoids an extra CI round trip)
- [ ] **Docs build cleanly** — `docker compose -f docs-validate/docker-compose.yaml up --build --abort-on-container-exit`

### If you added or changed an operation

- [ ] Added to `TokenMaker`, then exposed in both `api.py` and `mcp_server.py`
- [ ] Input model uses Pydantic `Field` with a description (and `NOT_NULL` on required fields); every OpenAPI field described and every response has an example
- [ ] New tests added in `tests/test_*.py` (edge cases, error paths)
- [ ] Documented in `docs/` (REST API, MCP server, reference) and the README
- [ ] Manually exercised via the Inspector (optional) — `docker compose -f inspector/docker-compose.yaml up --build`, then open the URL from the logs

### Release

- [ ] `__version__` in `frp_token_maker/__init__.py` bumped **if** this should cut a stable release on merge
      (unchanged version → dev tag only; bumped version → `x.y.z` + `latest` on Docker Hub)

If any required item is unchecked, explain why:
