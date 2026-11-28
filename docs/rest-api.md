# REST API

Base path: `/api/v1`. The server's own interactive reference is at `/docs`
and the schema at `/openapi.json`.

| Method | Path | What it does |
|---|---|---|
| `POST` | `/uploads` | Upload a photo **or** a custom frame (multipart field `file`: PNG, JPEG or WebP). Returns an `upload_id`. |
| `POST` | `/tokens` | Make tokens from an uploaded photo. |
| `GET` | `/frames` | List the stock frames. |
| `GET` | `/frames/{id}/image` | A stock frame as a PNG. |

## Make tokens from your own photo

```bash
PHOTO=$(curl -s -F file=@party.jpg localhost:8000/api/v1/uploads | jq -r .upload_id)

curl -s localhost:8000/api/v1/tokens -H 'content-type: application/json' \
  -d "{\"image\": \"$PHOTO\", \"frame\": \"steampunk\"}" \
  | jq -r '.tokens[0].image_base64' | base64 -d > token-0.png
```

The response lists one entry per face, most confident first:

```json
{
  "image_width": 768,
  "image_height": 768,
  "faces_detected": 1,
  "tokens": [
    {
      "index": 0,
      "score": 0.89,
      "face": {"x": 210, "y": 150, "width": 340, "height": 400},
      "width": 1024,
      "height": 1024,
      "image_base64": "iVBORw0KGgo..."
    }
  ]
}
```

`image_base64` is an RGBA PNG, transparent outside the frame. Decode it to
get the file.

## Use your own frame

Upload the frame the same way and pass its id as `frame`:

```bash
FRAME=$(curl -s -F file=@my-frame.png localhost:8000/api/v1/uploads | jq -r .upload_id)
curl -s localhost:8000/api/v1/tokens -H 'content-type: application/json' \
  -d "{\"image\": \"$PHOTO\", \"frame\": \"$FRAME\"}"
```

See [Frames](reference.md#frames) for what a frame has to look like.

## Errors

| Status | Meaning |
|---|---|
| `404` | Unknown or expired upload, or unknown stock frame. |
| `413` | File or picture too large. |
| `422` | Not a readable image, bad option, or a frame with no enclosed transparent opening. |

Uploads are kept in memory and expire after an hour (`expires_in` in the
upload response). Upload again if you get a `404`.
