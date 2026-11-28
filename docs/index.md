# frp-token-maker

Turns photos into round RPG tokens. Send a picture: every face in it is found,
cropped and put in a frame, and you get one transparent PNG per face.

One server process offers both:

- a **REST API** at `/api/v1` (interactive docs at `/docs`), and
- an **MCP server** at `/mcp` (Streamable HTTP), for AI assistants.

Both do the same thing, so pick whichever fits.

## Run it

Docker is all you need.

```bash
docker build -t frp-token-maker https://github.com/sinan-ozel/frp-token-maker.git
docker run --rm -p 8000:8000 frp-token-maker
```

| URL | What |
|---|---|
| `http://localhost:8000/docs` | REST API, try it in the browser |
| `http://localhost:8000/mcp` | MCP endpoint |
| `http://localhost:8000/healthz` | Health check |

Check it works, with the built-in sample photo:

```bash
curl -s localhost:8000/api/v1/tokens -H 'content-type: application/json' \
  -d '{"image": "sample", "score_threshold": 0.5}' \
  | jq -r '.tokens[0].image_base64' | base64 -d > token.png
```

## Next

- [Use it as a REST API](rest-api.md)
- [Use it as an MCP server](mcp.md)
- [Options, frames and configuration](reference.md)
