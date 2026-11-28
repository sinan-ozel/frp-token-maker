# Reference

## Token options

Used by both `POST /tokens` and the `make_tokens` tool.

| Field | Default | Meaning |
|---|---|---|
| `image` | none | `upload_id` of the photo, or `sample`. (`upload_id` / `image_base64` in the MCP tool.) |
| `frame` | `classic-fantasy` | A stock frame id, or the `upload_id` of an uploaded frame. |
| `fit` | `face_to_frame` | `face_to_frame`: the token has the frame's size and the face is scaled into it. `frame_to_face`: the frame is scaled to the face crop, so the face keeps its original resolution. |
| `size` | `0` | Longer side of each token in pixels. `0` keeps the natural size. |
| `margin` | `0.35` | Room around the face, as a fraction of the face size. |
| `score_threshold` | `0.7` | Minimum detector confidence. Lower it for paintings or small faces. |
| `nms_threshold` | `0.3` | Overlap at which duplicate detections are merged. |
| `max_faces` | `10` | At most this many tokens, most confident first. |
| `no_face` | `skip` | When no face is found: `skip` returns no tokens, `whole_image` makes one token from the centre of the photo. |

## Frames

Stock frames: `classic-fantasy`, `steampunk`, `arcanapunk`, `sylvan`,
`infernal`. All are CC0. `GET /frames` (or the `list_frames` tool) lists them
with their license.

A **custom frame** is any RGBA PNG with a transparent opening in the middle:

- The opening is the transparent region (alpha below 128) connected to the
  centre of the image.
- The face is scaled to cover the opening, cut to its shape, and the frame is
  drawn on top. Anything outside the frame stays transparent, so frames don't
  have to be round.
- A frame whose centre is opaque, or whose opening reaches the image edge, is
  rejected with a `422`.

## Configuration

Set these as environment variables, for example with `docker run -e`.

| Variable | Default | Meaning |
|---|---|---|
| `PORT` / `HOST` | `8000` / `0.0.0.0` | Where to listen. |
| `UPLOAD_TTL_SECONDS` | `3600` | How long uploads are kept. |
| `MAX_UPLOADS` | `200` | The oldest uploads are dropped beyond this. |
| `MAX_UPLOAD_BYTES` | `26214400` | Largest accepted upload (25 MB). |
| `MAX_IMAGE_PIXELS` | `50000000` | Largest accepted picture, in pixels. |
| `DETECT_MAX_SIDE` | `1920` | Photos are shrunk to this for detection. Crops still come from the original. |

## Limits to know about

- Uploads live in the server's memory. **Run a single replica.**
- Face detection ([YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet))
  is trained on photos. Painted or drawn characters may be missed: lower
  `score_threshold`, or use `no_face: whole_image`.
