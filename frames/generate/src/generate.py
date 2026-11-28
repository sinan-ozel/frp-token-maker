"""Procedurally renders the stock token frames into ``frames/`` and updates
``frames/manifest.json``.

Every frame is a square RGBA PNG: an ornate ring, transparent outside and
fully transparent in the round opening where the face goes. The art is
built from a height field (bands, beads, rivets, gear teeth, spikes...) that
is lit like embossed metal, plus emissive layers for glows. Rendering is
deterministic (fixed seeds), so re-running reproduces the committed PNGs.

The generated frames are dedicated to the public domain (CC0 1.0).
Manifest entries for frames that are not generated here (e.g. CC-BY art
dropped in by hand) are kept as they are.
"""

import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SIZE = 1024
SUPERSAMPLE = 2
S = SIZE * SUPERSAMPLE

LICENSE = "CC0-1.0"
AUTHOR = "frp-token-maker contributors (procedurally generated)"
SOURCE_URL = "https://github.com/sinan-ozel/frp-token-maker/tree/main/frames/generate"

# ── geometry helpers (coordinates normalised: frame radius = 1) ─────────────

_ys, _xs = np.mgrid[0:S, 0:S].astype(np.float32)
X = (_xs - (S - 1) / 2) / (S / 2)
Y = (_ys - (S - 1) / 2) / (S / 2)
R = np.hypot(X, Y)
TH = np.arctan2(Y, X)  # 0 = right, pi/2 = down


def rgb(*c: int) -> np.ndarray:
    return np.array(c, dtype=np.float32) / 255.0


def band(r0: float, r1: float, profile: str = "round", r=None) -> np.ndarray:
    """Height (0..1) of a ring between radii r0 and r1."""
    r = R if r is None else r
    c, hw = (r0 + r1) / 2, (r1 - r0) / 2
    t = np.abs(r - c) / hw
    if profile == "round":
        h = np.sqrt(np.clip(1 - t**2, 0, 1))
    elif profile == "flat":  # flat top, bevelled edges
        h = np.clip((1 - t) / 0.18, 0, 1)
        h = np.sin(h * math.pi / 2)
    elif profile == "groove":  # concave channel
        h = np.where(t < 1, 0.35 + 0.65 * t**2, 0)
    else:
        raise ValueError(profile)
    return np.where(t < 1, h, 0).astype(np.float32)


def nearest_on_ring(n: int, radius: float, phase: float = 0.0):
    """Distance from each pixel to the nearest of n points evenly spaced on
    a circle, and that point's index."""
    k = np.round((TH - phase) * n / (2 * math.pi))
    ang = phase + k * 2 * math.pi / n
    px, py = radius * np.cos(ang), radius * np.sin(ang)
    return np.hypot(X - px, Y - py), (k % n).astype(int)


def domes(n: int, radius: float, size: float, phase: float = 0.0):
    d, _ = nearest_on_ring(n, radius, phase)
    t = d / size
    return np.where(t < 1, np.sqrt(np.clip(1 - t**2, 0, 1)), 0).astype(
        np.float32
    )


def dome_at(x: float, y: float, size: float) -> np.ndarray:
    t = np.hypot(X - x, Y - y) / size
    return np.where(t < 1, np.sqrt(np.clip(1 - t**2, 0, 1)), 0).astype(
        np.float32
    )


def noise(seed: int, scale: float, shape=(S, S)) -> np.ndarray:
    """Smooth value noise in [0, 1]: random pixels, upsampled and blurred."""
    rng = np.random.default_rng(seed)
    small = max(2, int(shape[0] / scale))
    small_w = max(2, int(shape[1] / scale))
    base = (rng.random((small, small_w)) * 255).astype(np.uint8)
    img = Image.fromarray(base).resize(
        (shape[1], shape[0]), Image.BICUBIC
    )
    img = img.filter(ImageFilter.GaussianBlur(scale / 4))
    a = np.asarray(img, dtype=np.float32) / 255.0
    return (a - a.min()) / max(1e-6, a.max() - a.min())


def polar_noise(seed: int, radial: int, angular: int) -> np.ndarray:
    """Noise sampled in polar coordinates (seamless around the ring)."""
    rng = np.random.default_rng(seed)
    grid = rng.random((radial, angular)).astype(np.float32)
    grid = np.concatenate([grid, grid[:, :1]], axis=1)  # wrap
    ri = np.clip(R, 0, 1) * (radial - 1)
    ai = ((TH + math.pi) / (2 * math.pi)) * angular
    r0, a0 = np.floor(ri).astype(int), np.floor(ai).astype(int)
    r1, a1 = np.minimum(r0 + 1, radial - 1), np.minimum(a0 + 1, angular)
    fr, fa = ri - r0, ai - a0
    fr, fa = fr * fr * (3 - 2 * fr), fa * fa * (3 - 2 * fa)
    a0 = np.clip(a0, 0, angular)
    top = grid[r0, a0] * (1 - fa) + grid[r0, a1] * fa
    bot = grid[r1, a0] * (1 - fa) + grid[r1, a1] * fa
    return top * (1 - fr) + bot * fr


# ── the canvas: painter's algorithm over a height field ─────────────────────


@dataclass
class Material:
    color: np.ndarray
    specular: float = 0.8
    shininess: float = 24.0
    diffuse: float = 0.85


class Canvas:
    def __init__(self) -> None:
        self.height = np.zeros((S, S), np.float32)
        self.color = np.zeros((S, S, 3), np.float32)
        self.spec = np.zeros((S, S), np.float32)
        self.shine = np.ones((S, S), np.float32)
        self.diffuse = np.ones((S, S), np.float32)
        self.alpha = np.zeros((S, S), np.float32)
        self.glow = np.zeros((S, S, 3), np.float32)

    def paint(
        self,
        h: np.ndarray,
        material: Material,
        z: float = 0.0,
        relief: float = 1.0,
        color=None,
        mask=None,
    ) -> None:
        """Lay a part on top: where ``mask`` (default h > 0), the surface
        becomes z + relief * h with this material. ``color`` may be a
        per-pixel (S, S, 3) array overriding the material colour."""
        m = (h > 0) if mask is None else mask
        self.height = np.where(m, z + relief * h, self.height)
        c = material.color if color is None else color
        self.color = np.where(m[..., None], c, self.color)
        self.spec = np.where(m, material.specular, self.spec)
        self.shine = np.where(m, material.shininess, self.shine)
        self.diffuse = np.where(m, material.diffuse, self.diffuse)
        self.alpha = np.where(m, 1.0, self.alpha)

    def emit(self, light: np.ndarray, color: np.ndarray, blur: float = 0):
        """Add emissive light (glow); ``light`` is an (S, S) intensity map."""
        if blur:
            img = Image.fromarray(
                (np.clip(light, 0, 1) * 255).astype(np.uint8)
            ).filter(ImageFilter.GaussianBlur(blur * SUPERSAMPLE))
            light = np.asarray(img, dtype=np.float32) / 255.0
        self.glow += light[..., None] * color

    def render(self, opening: float) -> Image.Image:
        # Height in pixels, so slopes are comparable at any resolution.
        hp = self.height * S * 0.018
        gy, gx = np.gradient(hp)
        n = np.stack([-gx, -gy, np.ones_like(gx)], axis=-1)
        n /= np.linalg.norm(n, axis=-1, keepdims=True)
        light = np.array([-0.55, -0.65, 0.9], np.float32)
        light /= np.linalg.norm(light)
        view = np.array([0, 0, 1], np.float32)
        half = (light + view) / np.linalg.norm(light + view)
        lam = np.clip(n @ light, 0, 1)
        spec = np.clip(n @ half, 0, 1) ** self.shine
        shade = 0.28 + self.diffuse * lam
        out = self.color * shade[..., None] + (self.spec * spec)[..., None]
        out += self.glow
        # Glow also bleeds slightly into the (otherwise transparent) area
        # outside the ring, never into the opening.
        glow_a = np.clip(self.glow.max(axis=-1), 0, 1) * (R >= opening)
        alpha = np.maximum(self.alpha, glow_a)
        # Opening is always fully clear.
        alpha = np.where(R < opening, 0.0, alpha)
        rgba = np.dstack([np.clip(out, 0, 1), alpha])
        img = Image.fromarray((rgba * 255).round().astype(np.uint8), "RGBA")
        return img.resize((SIZE, SIZE), Image.LANCZOS)


# ── frames ──────────────────────────────────────────────────────────────────

GOLD = Material(rgb(214, 170, 62), specular=0.9, shininess=30)
DARK_GOLD = Material(rgb(150, 108, 38), specular=0.6, shininess=20)
STONE = Material(rgb(118, 112, 104), specular=0.08, shininess=6)
BRASS = Material(rgb(176, 136, 66), specular=0.75, shininess=22)
COPPER = Material(rgb(176, 98, 52), specular=0.8, shininess=26)
IRON = Material(rgb(64, 62, 60), specular=0.35, shininess=14)
GUNMETAL = Material(rgb(52, 57, 74), specular=0.7, shininess=40)
BLACK_IRON = Material(rgb(46, 34, 32), specular=0.4, shininess=18)
WOOD = Material(rgb(110, 72, 40), specular=0.12, shininess=8)
LEAF = Material(rgb(70, 128, 52), specular=0.35, shininess=16)
GEM_RED = Material(rgb(170, 18, 36), specular=1.0, shininess=60)
GEM_BLUE = Material(rgb(28, 70, 190), specular=1.0, shininess=60)
GEM_GREEN = Material(rgb(20, 140, 70), specular=1.0, shininess=60)


def classic_fantasy() -> tuple[Image.Image, float]:
    c = Canvas()
    stone_tex = noise(1, 24)
    stone_col = STONE.color * (0.75 + 0.5 * stone_tex)[..., None]
    c.paint(band(0.79, 0.88, "flat"), STONE, z=0.1, relief=0.3,
            color=stone_col)
    c.paint(band(0.86, 0.985), GOLD, z=0.2, relief=1.0)
    c.paint(band(0.735, 0.81), GOLD, z=0.2, relief=0.8)
    # Beading along the stone channel.
    c.paint(domes(48, 0.835, 0.016), GOLD, z=0.35, relief=0.3)
    # Engraved scallops on the outer gold band.
    scallop = 0.5 + 0.5 * np.cos(TH * 48)
    groove = band(0.905, 0.94) * scallop
    c.height -= 0.15 * groove * (band(0.86, 0.985) > 0)
    # Four gems in gold bezels at the cardinal points.
    for i, gem in enumerate([GEM_RED, GEM_BLUE, GEM_RED, GEM_BLUE]):
        ang = -math.pi / 2 + i * math.pi / 2
        x, y = 0.9 * math.cos(ang), 0.9 * math.sin(ang)
        c.paint(dome_at(x, y, 0.085), GOLD, z=0.6, relief=0.5)
        c.paint(dome_at(x, y, 0.06), gem, z=0.9, relief=0.7)
    return c.render(opening=0.745), 0.745


def _gear_profile(n_teeth: int, r_root: float, r_tip: float, phase=0.0):
    """Outer radius of a gear as a function of angle (smoothed teeth)."""
    wave = np.cos((TH - phase) * n_teeth)
    tooth = np.clip((wave + 0.1) / 0.4, 0, 1)
    return r_root + (r_tip - r_root) * tooth


def steampunk() -> tuple[Image.Image, float]:
    c = Canvas()
    # Big gear ring: flat body with teeth.
    outer = _gear_profile(40, 0.9, 0.985)
    body = (R > 0.775) & (R < outer)
    edge = np.minimum(R - 0.775, outer - R)
    gear_h = np.clip(edge / 0.03, 0, 1)
    brushed = 0.85 + 0.15 * polar_noise(3, 8, 720)
    c.paint(np.where(body, 0.4 + 0.6 * gear_h, 0), BRASS, z=0.1,
            color=BRASS.color * brushed[..., None], mask=body)
    # Cut-out windows between spokes for an open-gear look.
    win_d, _ = nearest_on_ring(12, 0.84, math.pi / 12)
    window = (win_d < 0.028)
    c.height = np.where(window, c.height - 0.5, c.height)
    c.color = np.where(window[..., None], rgb(40, 28, 16), c.color)
    # Rivets.
    c.paint(domes(24, 0.875, 0.015), Material(rgb(205, 180, 120), 1.0, 40),
            z=0.6, relief=0.4)
    c.paint(domes(12, 0.84, 0.014), Material(rgb(205, 180, 120), 1.0, 40),
            z=0.6, relief=0.4)
    # Copper inner band, with iron lip.
    c.paint(band(0.715, 0.795), COPPER, z=0.3, relief=0.9)
    c.paint(band(0.70, 0.725), IRON, z=0.2, relief=0.5)
    # Three small gears biting into the ring (bottom-left, bottom-right, top).
    for ang, n in ((math.radians(135), 14), (math.radians(45), 12),
                   (math.radians(-90), 16)):
        gx, gy = 0.86 * math.cos(ang), 0.86 * math.sin(ang)
        rr = np.hypot(X - gx, Y - gy)
        tt = np.arctan2(Y - gy, X - gx)
        wave = np.cos(tt * n)
        tip = 0.095 + 0.022 * np.clip((wave + 0.1) / 0.4, 0, 1)
        g = (rr < tip) & (rr > 0.03)
        hub = np.clip((tip - rr) / 0.02, 0, 1)
        c.paint(np.where(g, 0.5 + 0.5 * hub, 0), COPPER, z=0.9, relief=0.4,
                mask=g)
        c.paint(dome_at(gx, gy, 0.03), Material(rgb(205, 180, 120), 1.0, 40),
                z=1.2, relief=0.4)
    return c.render(opening=0.705), 0.705


def _rune_layer(seed: int, n: int, radius: float, glyph: float,
                width: int, skip=()) -> np.ndarray:
    """Glowing glyphs, each made of random strokes on a 3x3 grid, set
    upright around a circle, leaving out slots within 9 degrees of the
    angles in ``skip``. Returns an (S, S) intensity map."""
    rng = np.random.default_rng(seed)
    layer = Image.new("L", (S, S), 0)
    g = int(glyph * S / 2)
    for i in range(n):
        tile = Image.new("L", (g * 2, g * 2), 0)
        d = ImageDraw.Draw(tile)
        pts = [(g // 2 + (j % 3) * g // 2, g // 2 + (j // 3) * g // 2)
               for j in range(9)]
        for _ in range(rng.integers(3, 6)):
            a, b = rng.choice(9, 2, replace=False)
            d.line([pts[a], pts[b]], fill=255, width=width * SUPERSAMPLE)
        if rng.random() < 0.5:
            cx, cy = pts[rng.integers(0, 9)]
            rr = g // 6
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=255,
                      width=width * SUPERSAMPLE)
        ang = 2 * math.pi * i / n - math.pi / 2
        if any(
            abs(math.remainder(ang - a, 2 * math.pi)) < math.radians(9)
            for a in skip
        ):
            continue
        tile = tile.rotate(-math.degrees(ang) - 90, Image.BICUBIC)
        cx = int((S - 1) / 2 + radius * math.cos(ang) * S / 2)
        cy = int((S - 1) / 2 + radius * math.sin(ang) * S / 2)
        layer.paste(255, (cx - g, cy - g), tile)
    return np.asarray(layer, dtype=np.float32) / 255.0


def _sigil(x: float, y: float, size: float, width: int) -> np.ndarray:
    """A circle-and-triangle sigil, as an intensity map."""
    layer = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(layer)
    cx, cy = (S - 1) / 2 + x * S / 2, (S - 1) / 2 + y * S / 2
    r = size * S / 2
    w = width * SUPERSAMPLE
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=255, width=w)
    tri = [(cx + r * 0.85 * math.cos(a), cy + r * 0.85 * math.sin(a))
           for a in (-math.pi / 2, math.pi / 6, 5 * math.pi / 6)]
    d.polygon(tri, outline=255, width=w)
    d.ellipse([cx - r / 4, cy - r / 4, cx + r / 4, cy + r / 4], fill=255)
    return np.asarray(layer, dtype=np.float32) / 255.0


def arcanapunk() -> tuple[Image.Image, float]:
    c = Canvas()
    plate = 0.8 + 0.2 * polar_noise(5, 6, 96)
    c.paint(band(0.785, 0.985, "flat"), GUNMETAL, z=0.1, relief=0.8,
            color=GUNMETAL.color * plate[..., None])
    # Segment seams across the plate.
    seam = (np.abs(np.sin((TH - math.pi / 16) * 8)) < 0.012) & (R > 0.79) & (
        R < 0.98)
    c.height = np.where(seam, c.height - 0.4, c.height)
    # Rune channel.
    channel = band(0.84, 0.94, "groove")
    c.height = np.where(channel > 0, 0.1 + 0.4 * channel, c.height)
    c.color = np.where((channel > 0)[..., None], rgb(20, 24, 34), c.color)
    sigils = (-math.pi / 2, math.pi / 6, 5 * math.pi / 6)
    runes = _rune_layer(seed=7, n=30, radius=0.89, glyph=0.075, width=3,
                        skip=sigils)
    cyan = rgb(70, 225, 255)
    c.emit(runes, cyan * 1.1)
    c.emit(runes, cyan * 0.9, blur=6)
    # Sigils on the rim, glowing magenta.
    magenta = rgb(255, 70, 220)
    for ang in sigils:
        x, y = 0.89 * math.cos(ang), 0.89 * math.sin(ang)
        c.paint(dome_at(x, y, 0.075), GUNMETAL, z=0.9, relief=0.4)
        sig = _sigil(x, y, 0.055, 3)
        c.emit(sig, magenta)
        c.emit(sig, magenta * 0.8, blur=8)
    # Inner energy band with a thin metal lip.
    c.paint(band(0.745, 0.795), Material(rgb(30, 30, 50), 0.6, 30), z=0.2,
            relief=0.6)
    pulse = 0.55 + 0.45 * np.cos(TH * 9) ** 2
    energy = band(0.755, 0.785) * pulse
    c.emit(energy, rgb(150, 90, 255))
    c.emit(energy, rgb(120, 60, 255) * 0.8, blur=10)
    c.paint(band(0.73, 0.755), Material(rgb(170, 175, 195), 0.9, 50), z=0.3,
            relief=0.5)
    # Outer rim light.
    c.paint(band(0.965, 0.99), Material(rgb(170, 175, 195), 0.9, 50), z=0.3,
            relief=0.5)
    return c.render(opening=0.74), 0.74


def sylvan() -> tuple[Image.Image, float]:
    c = Canvas()
    # Bark ring: grain runs around the ring.
    grain = polar_noise(11, 40, 64)
    rings = 0.5 + 0.5 * np.sin(R * 260 + grain * 9)
    bark = WOOD.color * (0.7 + 0.45 * rings)[..., None]
    c.paint(band(0.79, 0.97), WOOD, z=0.1, relief=0.9, color=bark)
    c.height += 0.08 * rings * (band(0.79, 0.97) > 0)
    c.paint(band(0.745, 0.80), Material(rgb(170, 128, 80), 0.15, 8),
            z=0.15, relief=0.6)
    # Leaves along a vine, two per slot, alternating sides.
    rng = np.random.default_rng(13)
    n = 22
    for i in range(n):
        ang = 2 * math.pi * (i + rng.uniform(-0.15, 0.15)) / n
        rad = 0.88 + (0.055 if i % 2 else -0.06)
        x, y = rad * math.cos(ang), rad * math.sin(ang)
        # Leaf: an ellipse pointing along the ring, tilted outwards/inwards.
        tilt = ang + math.pi / 2 + (0.6 if i % 2 else -0.6)
        u = (X - x) * math.cos(tilt) + (Y - y) * math.sin(tilt)
        v = -(X - x) * math.sin(tilt) + (Y - y) * math.cos(tilt)
        L, W = 0.07, 0.028
        t = (u / L) ** 2 + (v / (W * (1 - 0.5 * np.clip(u / L, -1, 1)))) ** 2
        leaf = np.sqrt(np.clip(1 - t, 0, 1)) * (t < 1)
        vein = np.abs(v) < 0.003
        shade = 0.8 + 0.4 * rng.random()
        col = LEAF.color * shade
        c.paint(leaf.astype(np.float32), LEAF, z=0.7, relief=0.5,
                color=np.where(vein[..., None], col * 1.35, col))
    # Berries.
    c.paint(domes(11, 0.885, 0.018, math.pi / 11),
            Material(rgb(150, 20, 40), 1.0, 50), z=1.0, relief=0.4)
    return c.render(opening=0.755), 0.755


def infernal() -> tuple[Image.Image, float]:
    c = Canvas()
    # Spikes radiating outwards.
    n = 18
    k = np.round(TH * n / (2 * math.pi))
    dth = np.abs(TH - k * 2 * math.pi / n) * R  # arc distance to spike axis
    t = (R - 0.9) / (0.99 - 0.9)
    half_w = 0.05 * (1 - np.clip(t, 0, 1))
    spike = (t > -0.3) & (t < 1) & (dth < half_w)
    ridge = np.clip(1 - dth / np.maximum(half_w, 1e-4), 0, 1)
    c.paint(np.where(spike, 0.3 + 0.7 * ridge, 0), BLACK_IRON, z=0.1,
            relief=0.9, mask=spike)
    # Blackened iron band with hammered texture.
    ham = noise(17, 18)
    c.paint(band(0.785, 0.915), BLACK_IRON, z=0.2, relief=1.0,
            color=BLACK_IRON.color * (0.8 + 0.4 * ham)[..., None])
    c.height += 0.06 * ham * (band(0.785, 0.915) > 0)
    # Skull-like studs: rivets with red glints.
    c.paint(domes(n, 0.85, 0.022, math.pi / n),
            Material(rgb(90, 70, 64), 0.9, 30), z=0.8, relief=0.5)
    # Molten inner ring.
    c.paint(band(0.75, 0.80), Material(rgb(60, 20, 10), 0.2, 10), z=0.1,
            relief=0.3)
    flicker = noise(19, 30)
    lava = band(0.755, 0.795) * (0.55 + 0.45 * flicker)
    c.emit(lava, rgb(255, 120, 30))
    c.emit(lava, rgb(255, 60, 10) * 0.9, blur=8)
    c.paint(band(0.735, 0.76), BLACK_IRON, z=0.3, relief=0.6)
    return c.render(opening=0.745), 0.745


FRAMES = {
    "classic-fantasy": (
        "Classic Fantasy",
        "Gold ring with a stone channel, beading and four gems.",
        classic_fantasy,
    ),
    "steampunk": (
        "Steampunk",
        "Brass gear ring with rivets, a copper band and small gears.",
        steampunk,
    ),
    "arcanapunk": (
        "Arcanapunk",
        "Gunmetal ring with glowing runes, sigils and an energy band.",
        arcanapunk,
    ),
    "sylvan": (
        "Sylvan",
        "Wooden ring wrapped in leaves and berries.",
        sylvan,
    ),
    "infernal": (
        "Infernal",
        "Spiked black iron with a molten inner ring.",
        infernal,
    ),
}


def main(out_dir: Path, only: list[str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.json"
    entries = (
        json.loads(manifest_path.read_text())["frames"]
        if manifest_path.exists()
        else []
    )
    by_id = {e["id"]: e for e in entries}
    for frame_id, (name, description, render) in FRAMES.items():
        if only and frame_id not in only:
            continue
        print(f"Rendering {frame_id}...", flush=True)
        img, _ = render()
        img.save(out_dir / f"{frame_id}.png", optimize=True)
        by_id[frame_id] = {
            "id": frame_id,
            "name": name,
            "description": description,
            "file": f"{frame_id}.png",
            "license": LICENSE,
            "author": AUTHOR,
            "source_url": SOURCE_URL,
        }
    # Generated frames first, in FRAMES order; hand-added ones after.
    ordered = [by_id[k] for k in FRAMES if k in by_id]
    ordered += [e for k, e in by_id.items() if k not in FRAMES]
    manifest_path.write_text(
        json.dumps({"frames": ordered}, indent=2) + "\n"
    )
    print(f"Wrote {manifest_path}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "/frames"), sys.argv[2:])
