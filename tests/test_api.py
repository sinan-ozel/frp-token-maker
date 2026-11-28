"""REST API behaviour.

pytest-openapi separately contract-tests the JSON endpoints against
/openapi.json; these tests cover uploads (multipart, which pytest-openapi
cannot send), the token images themselves and errors.
"""

import base64

import httpx
import pytest
from PIL import ImageStat

from .conftest import open_png

STOCK_FRAMES = {"classic-fantasy", "steampunk", "arcanapunk"}


def _tokens(api, **body) -> dict:
    body.setdefault("score_threshold", 0.5)
    response = api.post("/tokens", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _token_image(token: dict):
    img = open_png(base64.b64decode(token["image_base64"]))
    assert img.mode == "RGBA"
    assert img.size == (token["width"], token["height"])
    return img


def _assert_framed(img) -> None:
    """Transparent corners (outside the round frame), opaque centre."""
    w, h = img.size
    for corner in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        assert img.getpixel(corner)[3] == 0, corner
    assert img.getpixel((w // 2, h // 2))[3] == 255


def _centre_patch(img, fraction: float = 0.2):
    """The middle ``fraction`` of an image, as RGB."""
    w, h = img.size
    dx, dy = int(w * fraction / 2), int(h * fraction / 2)
    box = (w // 2 - dx, h // 2 - dy, w // 2 + dx, h // 2 + dy)
    return img.convert("RGB").crop(box)


def _mean_and_spread(img) -> tuple[list[float], float]:
    stat = ImageStat.Stat(img)
    return stat.mean, max(stat.stddev)


# ── uploads ───────────────────────────────────────────────────────────────


def test_upload_returns_id_and_size(upload, one_face):
    result = upload(one_face)
    assert len(result["upload_id"]) == 32
    assert (result["width"], result["height"]) == (768, 768)
    assert result["has_transparency"] is False
    assert result["expires_in"] > 0


def test_upload_rejects_non_image(api):
    response = api.post(
        "/uploads", files={"file": ("x.png", b"not an image", "image/png")}
    )
    assert response.status_code == 422
    (error,) = response.json()["detail"]
    assert error["loc"] == ["body", "file"]
    assert "image" in error["msg"]


def test_unknown_upload_is_404(api):
    response = api.post("/tokens", json={"image": "0" * 32})
    assert response.status_code == 404
    assert "0" * 32 in response.json()["detail"]


# ── tokens ────────────────────────────────────────────────────────────────


def test_upload_to_tokens_round_trip(api, upload, one_face):
    image_id = upload(one_face)["upload_id"]
    result = _tokens(api, image=image_id)
    assert (result["image_width"], result["image_height"]) == (768, 768)
    assert result["faces_detected"] == 1
    (token,) = result["tokens"]
    assert token["source"] == "face"
    assert token["score"] > 0.5
    face, crop = token["face"], token["crop"]
    # The square crop contains the face and stays inside the picture.
    assert crop["width"] == crop["height"]
    assert crop["x"] <= face["x"] and crop["y"] <= face["y"]
    assert crop["x"] + crop["width"] <= 768
    assert crop["y"] + crop["height"] <= 768
    img = _token_image(token)
    assert img.size == (1024, 1024)  # face_to_frame: the frame's size
    _assert_framed(img)


def test_token_shows_the_face_not_just_a_filled_opening(api, upload, one_face):
    """The opening holds the picture's pixels: not flat, same as the source."""
    image_id = upload(one_face)["upload_id"]
    (token,) = _tokens(api, image=image_id)["tokens"]
    crop = token["crop"]
    source = open_png(one_face).convert("RGB")
    source_crop = source.crop(
        (
            crop["x"],
            crop["y"],
            crop["x"] + crop["width"],
            crop["y"] + crop["height"],
        )
    )
    token_mean, token_spread = _mean_and_spread(
        _centre_patch(_token_image(token))
    )
    source_mean, _ = _mean_and_spread(_centre_patch(source_crop))
    assert token_spread > 5, "the opening is a flat colour"
    for got, want in zip(token_mean, source_mean):
        assert abs(got - want) < 25, (token_mean, source_mean)


def test_sample_upload_is_built_in(api):
    result = _tokens(api, image="sample", size=128)
    (token,) = result["tokens"]
    assert (token["width"], token["height"]) == (128, 128)


def test_two_faces_give_two_tokens(api, upload, two_faces):
    image_id = upload(two_faces)["upload_id"]
    result = _tokens(api, image=image_id, size=200)
    assert result["faces_detected"] == 2
    tokens = result["tokens"]
    assert [t["index"] for t in tokens] == [0, 1]
    # One face in each half of the picture.
    assert sorted(t["face"]["x"] < 768 for t in tokens) == [False, True]
    for token in tokens:
        _assert_framed(_token_image(token))


def test_max_faces_caps_tokens(api, upload, two_faces):
    image_id = upload(two_faces)["upload_id"]
    result = _tokens(api, image=image_id, size=64, max_faces=1)
    assert result["faces_detected"] == 2
    assert len(result["tokens"]) == 1


@pytest.mark.parametrize("frame_id", sorted(STOCK_FRAMES))
def test_every_stock_frame_makes_tokens(api, frame_id):
    (token,) = _tokens(api, image="sample", frame=frame_id, size=256)["tokens"]
    _assert_framed(_token_image(token))


def test_frame_to_face_scales_frame_to_the_crop(api, upload, two_faces):
    image_id = upload(two_faces)["upload_id"]
    frames = {f["id"]: f for f in api.get("/frames").json()["frames"]}
    opening = frames["classic-fantasy"]["opening"]
    result = _tokens(api, image=image_id, fit="frame_to_face", margin=0.1)
    for token in result["tokens"]:
        side = token["crop"]["width"]
        scale = side / max(opening["width"], opening["height"])
        assert token["width"] == round(1024 * scale)
        assert token["width"] < 1024  # the crop is smaller than the opening
        _assert_framed(_token_image(token))


def test_size_overrides_natural_size(api):
    (token,) = _tokens(api, image="sample", fit="frame_to_face", size=300)[
        "tokens"
    ]
    assert (token["width"], token["height"]) == (300, 300)


def test_custom_frame(api, upload, custom_frame):
    frame = upload(custom_frame, "ring.png")
    assert frame["has_transparency"] is True
    result = _tokens(api, image="sample", frame=frame["upload_id"])
    (token,) = result["tokens"]
    assert result["frame"] == frame["upload_id"]
    img = _token_image(token)
    assert img.size == (300, 300)
    _assert_framed(img)
    # The ring itself is drawn on top of the face.
    r, g, b, a = img.getpixel((150, 25))
    assert (r, g, b, a) == (200, 30, 30, 255)


def test_opaque_frame_is_422(api, upload, one_face):
    frame_id = upload(one_face)["upload_id"]
    response = api.post("/tokens", json={"image": "sample", "frame": frame_id})
    assert response.status_code == 422
    (error,) = response.json()["detail"]
    assert error["loc"] == ["body", "frame"]
    assert "opaque" in error["msg"]


def test_unenclosed_frame_is_422(api, upload, open_frame):
    frame_id = upload(open_frame)["upload_id"]
    response = api.post("/tokens", json={"image": "sample", "frame": frame_id})
    assert response.status_code == 422
    assert "enclosed" in response.json()["detail"][0]["msg"]


def test_no_face_skip(api, upload, no_face):
    image_id = upload(no_face)["upload_id"]
    result = _tokens(api, image=image_id)
    assert result["faces_detected"] == 0
    assert result["tokens"] == []


def test_no_face_whole_image(api, upload, no_face):
    image_id = upload(no_face)["upload_id"]
    result = _tokens(api, image=image_id, no_face="whole_image", size=100)
    (token,) = result["tokens"]
    assert token["source"] == "whole_image"
    assert token["score"] == 0
    # Centred square crop of the 400x300 picture.
    assert token["crop"] == {"x": 50, "y": 0, "width": 300, "height": 300}
    _assert_framed(_token_image(token))


def test_bad_options_are_422(api):
    for body in (
        {"image": "sample", "fit": "stretch"},
        {"image": "sample", "score_threshold": 0},
        {"image": "sample", "size": 5000},
        {"image": "sample", "frame": ""},
        {"image": None},
        {},
    ):
        assert api.post("/tokens", json=body).status_code == 422, body


# ── frames ────────────────────────────────────────────────────────────────


def test_list_frames(api):
    result = api.get("/frames").json()
    ids = {f["id"] for f in result["frames"]}
    assert STOCK_FRAMES <= ids
    assert result["total"] == len(ids)
    for frame in result["frames"]:
        assert frame["license"]
        assert frame["image_url"] == f"/api/v1/frames/{frame['id']}/image"
        opening = frame["opening"]
        assert 0 < opening["width"] < frame["width"]


def test_frame_image(api):
    response = api.get("/frames/steampunk/image")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    img = open_png(response.content)
    assert img.mode == "RGBA" and img.size == (1024, 1024)
    # Transparent in the corners and in the opening.
    assert img.getpixel((0, 0))[3] == 0
    assert img.getpixel((512, 512))[3] == 0
    small = open_png(api.get("/frames/steampunk/image?size=64").content)
    assert small.size == (64, 64)


def test_unknown_frame(api):
    assert api.get("/frames/nope/image").status_code == 404
    response = api.post("/tokens", json={"image": "sample", "frame": "nope"})
    assert response.status_code == 404


def test_healthz(base_url):
    result = httpx.get(f"{base_url}/healthz").json()
    assert result["status"] == "ok"
    assert result["frames"] >= 3
