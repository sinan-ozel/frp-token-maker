# MCP server

The MCP endpoint is `http://<host>:8000/mcp`, using the Streamable HTTP
transport.

## Connect a client

=== "Claude Code"

    ```bash
    claude mcp add --transport http frp-token-maker http://localhost:8000/mcp
    ```

=== "Other clients"

    Add a Streamable HTTP server with the URL `http://localhost:8000/mcp`.
    No authentication is needed. Put the server behind your own proxy if it
    is reachable by others.

To explore the tools by hand, run the MCP Inspector from the repository:
`docker compose -f inspector/docker-compose.yaml up --build`, then open
<http://localhost:6274>.

## Tools

| Tool | What it does |
|---|---|
| `make_tokens` | Makes one token per face. Returns a JSON summary and one PNG image per token. |
| `list_frames` | Lists the stock frames. |
| `preview_frame` | Details and a small image of one stock frame. |

`make_tokens` takes one `input` object. The photo is either:

- `image_base64`: the picture itself, base64 encoded, or
- `upload_id`: an id from the REST API's `POST /uploads`, or `sample` for the
  built-in test portrait.

Optionally pass your own frame as `frame_base64`, or a stock frame id as
`frame`. The other options (`fit`, `size`, `margin`, `score_threshold`,
`max_faces`, `no_face`) are the same as the REST API's; see the
[reference](reference.md#token-options). Here `size` defaults to 512 so the
images stay small enough for a chat.

Invalid input comes back as a tool error with a message the assistant can read
and correct.

## Try it

Ask your assistant: *"Make a steampunk token from the sample photo."*
