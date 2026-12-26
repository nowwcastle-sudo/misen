"""Declarative poster typesetting for delivery masters (2:3 covers).

Pillow is imported lazily inside rendering helpers so stdlib-only callers can import this module,
inspect presets, and resolve font paths without pixel libraries installed.
"""
from __future__ import annotations

import json
import os
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

FONT_FILE_PREFERENCE = (
    "NotoSansCJKkr-Bold.otf", "NotoSansCJK-Bold.ttc", "NotoSansKR-Bold.ttf", "NotoSansKR-Bold.otf",
    "NotoSansKR-VF.ttf", "NotoSansKR[wght].ttf", "malgunbd.ttf", "malgun.ttf", "NanumGothicBold.ttf",
    "NanumGothic.ttf", "AppleSDGothicNeo.ttc", "NotoSansCJK-Regular.ttc", "NotoSansKR-Regular.ttf",
)

FONT_ROLE_PREFERENCES: dict[str, tuple[str, ...]] = {
    "title_bold": FONT_FILE_PREFERENCE,
    "title_playful": (
        "Jua-Regular.ttf", "BMJUA_ttf.ttf", "GamjaFlower-Regular.ttf",
        "NanumSquareRoundEB.ttf", "NanumSquareRoundB.ttf", *FONT_FILE_PREFERENCE,
    ),
    "title_round": (
        "NanumSquareRoundEB.ttf", "NanumSquareRoundB.ttf", "Pretendard-Bold.otf",
        "Pretendard-SemiBold.otf", *FONT_FILE_PREFERENCE,
    ),
    "title_heavy": (
        "BlackHanSans-Regular.ttf", "BMDOHYEON_ttf.ttf", "NotoSansCJKkr-Black.otf",
        "NotoSansKR-Black.ttf", *FONT_FILE_PREFERENCE,
    ),
    "body": (
        "NotoSansCJKkr-Regular.otf", "NotoSansCJK-Regular.ttc", "NotoSansKR-Regular.ttf",
        "Pretendard-Regular.otf", "malgun.ttf", "NanumGothic.ttf", *FONT_FILE_PREFERENCE,
    ),
}

PRESETS: dict[str, dict] = {
    "default_cream": {
        "gradient_rgb": [10, 11, 34],
        "gradient_alpha": 225,
        "gradient_start_ratio": 0.5,
        "fill": "#fff4d8",
        "stroke_fill": "#231830",
        "stroke_divisor": 600,
        "stroke_min": 2,
        "anchor_y_ratio": 0.86,
        "font_role": "title_bold",
        "font_scale": 0.08,
        "max_width_ratio": 0.60,
        "fit_width_ratio": 0.58,
        "badge_bg": "#231830",
        "badge_fg": "#fff4d8",
        "badge_border": "#fff4d8",
        "badge_y_ratio": 0.74,
        "badge_font_scale": 0.032,
    },
    "playful_pop": {
        "gradient_rgb": [38, 16, 62],
        "gradient_alpha": 200,
        "gradient_start_ratio": 0.5,
        "fill": "#ffeb66",
        "stroke_fill": "#2a0f45",
        "stroke_divisor": 360,
        "stroke_min": 3,
        "anchor_y_ratio": 0.85,
        "font_role": "title_playful",
        "font_scale": 0.088,
        "max_width_ratio": 0.68,
        "fit_width_ratio": 0.65,
        "badge_bg": "#ff4f8b",
        "badge_fg": "#ffffff",
        "badge_border": "#ffeb66",
        "badge_y_ratio": 0.73,
        "badge_font_scale": 0.034,
    },
    "cool_editorial": {
        "gradient_rgb": [12, 20, 32],
        "gradient_alpha": 215,
        "gradient_start_ratio": 0.5,
        "fill": "#f0f4f8",
        "stroke_fill": "#0c1420",
        "stroke_divisor": 650,
        "stroke_min": 2,
        "anchor_y_ratio": 0.87,
        "font_role": "title_round",
        "font_scale": 0.075,
        "max_width_ratio": 0.62,
        "fit_width_ratio": 0.59,
        "badge_bg": "#1c3148",
        "badge_fg": "#cfe2f3",
        "badge_border": "#7ea3c4",
        "badge_y_ratio": 0.75,
        "badge_font_scale": 0.03,
    },
    "noir_gold": {
        "gradient_rgb": [8, 7, 10],
        "gradient_alpha": 235,
        "gradient_start_ratio": 0.5,
        "fill": "#e6c373",
        "stroke_fill": "#0c0a0d",
        "stroke_divisor": 500,
        "stroke_min": 2,
        "anchor_y_ratio": 0.86,
        "font_role": "title_heavy",
        "font_scale": 0.082,
        "max_width_ratio": 0.62,
        "fit_width_ratio": 0.59,
        "badge_bg": "#141118",
        "badge_fg": "#e6c373",
        "badge_border": "#b59145",
        "badge_y_ratio": 0.74,
        "badge_font_scale": 0.031,
    },
}

GLYPH_FALLBACKS: tuple[tuple[str, str], ...] = (("\u00b7", "|"),)


def _load_rig():
    from misen.rig import load_rig

    return load_rig()


def _write_atomic(path: Path, data: bytes) -> None:
    temp = path.with_name(f".{path.name}-{uuid4().hex}.tmp")
    try:
        temp.write_bytes(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def font_search_dirs() -> list[Path]:
    """Platform font folders, found from the environment rather than fixed drive paths."""
    dirs: list[Path] = []
    if os.environ.get("WINDIR"):
        dirs.append(Path(os.environ["WINDIR"]) / "Fonts")
    if os.environ.get("LOCALAPPDATA"):
        dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts")
    home = Path.home()
    dirs += [home / ".fonts", home / ".local" / "share" / "fonts", home / "Library" / "Fonts"]
    for value in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":"):
        if value:
            dirs.append(Path(value) / "fonts")
    dirs += [Path("/Library/Fonts"), Path("/System/Library/Fonts")]
    return dirs


def discover_font(names=FONT_FILE_PREFERENCE, dirs: list[Path] | None = None) -> Path | None:
    """First preferred font file in the platform font folders: direct children first, then subfolders."""
    folders = [d for d in (dirs if dirs is not None else font_search_dirs()) if d.is_dir()]
    for name in names:
        for folder in folders:
            if (folder / name).is_file():
                return folder / name
    for name in names:
        for folder in folders:
            hit = next(iter(sorted(folder.rglob(name))), None)
            if hit is not None and hit.is_file():
                return hit
    return None


def resolve_font(role: str = "title_bold", rig=None) -> Path | None:
    """Font for a typesetting role: ``typeset.font_paths`` in the rig first, then platform discovery."""
    rig = rig or _load_rig()
    configured = rig.get("typeset.font_paths") or {}
    ordered = [configured.get(role)] + [v for k, v in configured.items() if k != role]
    for value in ordered:
        if value and Path(value).is_file():
            return Path(value)
    return discover_font(FONT_ROLE_PREFERENCES.get(role, FONT_FILE_PREFERENCE))


def load_preset(preset: str | Path | dict | None) -> tuple[str, dict]:
    """Resolve a built-in preset name, JSON file path, or dict merged over ``default_cream``."""
    base = dict(PRESETS["default_cream"])
    if preset is None:
        return "default_cream", base
    if isinstance(preset, dict):
        return str(preset.get("name", "custom")), {**base, **preset}
    key = str(preset)
    if key in PRESETS:
        return key, dict(PRESETS[key])
    path = Path(preset)
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(loaded, dict):
            raise ValueError(f"프리셋 파일은 JSON 객체여야 합니다: {path}")
        return path.stem, {**base, **loaded}
    raise ValueError(f"알 수 없는 프리셋입니다: {key!r} (사용 가능: {', '.join(sorted(PRESETS))})")


def _font_renders_glyph(font, char: str) -> bool:
    """Best-effort check that a Pillow font renders ``char`` as a real glyph rather than empty or .notdef."""
    if not hasattr(font, "getmask"):
        return True
    mask = font.getmask(char)
    size = getattr(mask, "size", (0, 0))
    if size[0] <= 0 or size[1] <= 0:
        return False
    raw = bytes(mask)
    if not any(raw):
        return False
    for sentinel in ("\uffff", "\u0378"):
        try:
            ref = font.getmask(sentinel)
        except Exception:
            continue
        if getattr(ref, "size", None) == size and bytes(ref) == raw:
            return False
    return True


def sanitize_glyphs(text: str, font, *, replacements: tuple[tuple[str, str], ...] = GLYPH_FALLBACKS,
                    glyph_check=None) -> tuple[str, list[dict]]:
    """Replace characters the font cannot render cleanly (e.g. ``U+00B7`` -> ``|``)."""
    check = glyph_check or _font_renders_glyph
    applied: list[dict] = []
    out = text
    for src, dst in replacements:
        if src in out and not check(font, src):
            out = out.replace(src, dst)
            applied.append({"from": src, "to": dst})
    return out, applied


def _fit_font(draw, text: str, load_fn, start_points: int, max_width: float, fit_width: float):
    points = max(12, int(start_points))
    font = load_fn(points)
    width = draw.textlength(text, font=font)
    if width >= max_width and width > 0:
        points = max(12, int(points * fit_width / width))
        font = load_fn(points)
        while points > 12 and draw.textlength(text, font=font) >= max_width:
            points -= max(1, points // 20)
            font = load_fn(points)
    return font, points


def compose_poster_cover(image_path, title: str, output, *, size=None, font_path=None,
                         preset: str | Path | dict = "default_cream", badge: str | None = None,
                         font_role: str | None = None, require_lossless: bool = True) -> dict:
    """Typeset the cover title (and optional badge pill) over a delivery master inside the 2:3 safe zone."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    if not title or not title.strip():
        raise ValueError("포스터에는 제목이 필요합니다.")
    source_path = Path(image_path)
    out_path = Path(output)
    if out_path.resolve() == source_path.resolve():
        raise ValueError("마스터 원본을 덮어쓸 수 없습니다: 다른 출력 경로(--out)를 지정하세요.")
    preset_name, style = load_preset(preset)
    effective_role = font_role or style.get("font_role", "title_bold")
    with Image.open(source_path) as source:
        rgb = source.convert("RGB")
    if size is None:
        size = (rgb.width, round(rgb.width * 3 / 2))
    size = (int(size[0]), int(size[1]))
    if size[0] * 3 != size[1] * 2:
        raise ValueError("포스터 크기는 2:3이어야 합니다.")
    background = ImageOps.fit(rgb, size, Image.Resampling.LANCZOS)
    gradient = Image.new("RGBA", size)
    gdraw = ImageDraw.Draw(gradient)
    start_y = max(0, min(size[1] - 1, round(size[1] * float(style.get("gradient_start_ratio", 0.5)))))
    span = max(1, size[1] - start_y)
    gr, gg, gb = (int(c) for c in style.get("gradient_rgb", [10, 11, 34]))
    galpha = int(style.get("gradient_alpha", 225))
    for y in range(start_y, size[1]):
        ratio = (y - start_y) / span
        gdraw.line((0, y, size[0], y), fill=(gr, gg, gb, round(galpha * ratio)))
    background = Image.alpha_composite(background.convert("RGBA"), gradient).convert("RGB")
    draw = ImageDraw.Draw(background)
    chosen_font = Path(font_path) if font_path else resolve_font(effective_role)
    needs_cjk = any(ord(ch) > 127 for ch in title) or (badge and any(ord(ch) > 127 for ch in badge))
    if chosen_font is None and needs_cjk:
        raise ValueError(f"한글 제목용 글꼴이 없습니다: rig.json typeset.font_paths.{effective_role}를 지정하세요.")

    def load(points: int):
        return ImageFont.truetype(str(chosen_font), points) if chosen_font else ImageFont.load_default(size=points)

    title_font, points = _fit_font(
        draw, title, load, round(size[0] * float(style.get("font_scale", 0.08))),
        size[0] * float(style.get("max_width_ratio", 0.60)),
        size[0] * float(style.get("fit_width_ratio", 0.58)),
    )
    rendered_title, glyph_replacements = sanitize_glyphs(title, title_font)
    stroke_width = max(int(style.get("stroke_min", 2)), round(size[0] / float(style.get("stroke_divisor", 600))))
    draw.text(
        (size[0] // 2, round(size[1] * float(style.get("anchor_y_ratio", 0.86)))),
        rendered_title, fill=style.get("fill", "#fff4d8"), font=title_font, anchor="ms",
        stroke_width=stroke_width, stroke_fill=style.get("stroke_fill", "#231830"),
    )

    rendered_badge = None
    if badge and badge.strip():
        badge_font, _ = _fit_font(
            draw, badge.strip(), load, round(size[0] * float(style.get("badge_font_scale", 0.032))),
            size[0] * 0.72, size[0] * 0.68,
        )
        rendered_badge, badge_replacements = sanitize_glyphs(badge.strip(), badge_font)
        glyph_replacements.extend(badge_replacements)
        bbox = draw.textbbox((0, 0), rendered_badge, font=badge_font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        pad_x = max(10, round(size[0] * 0.024))
        pad_y = max(5, round(size[0] * 0.01))
        cx = size[0] // 2
        cy = round(size[1] * float(style.get("badge_y_ratio", 0.74)))
        rect = [cx - tw // 2 - pad_x, cy - th // 2 - pad_y, cx + tw // 2 + pad_x, cy + th // 2 + pad_y]
        radius = max(4, (rect[3] - rect[1]) // 2)
        draw.rounded_rectangle(
            rect, radius=radius,
            fill=style.get("badge_bg", "#231830"),
            outline=style.get("badge_border", "#fff4d8"),
            width=max(1, round(size[0] / 400)),
        )
        draw.text((cx, cy), rendered_badge, fill=style.get("badge_fg", "#fff4d8"), font=badge_font, anchor="mm")

    receipt: dict = {
        "ok": True,
        "title": rendered_title,
        "size": list(size),
        "font": chosen_font.name if chosen_font else None,
        "font_role": effective_role,
        "font_points": points,
        "preset": preset_name,
        "out_path": str(out_path),
    }
    if rendered_badge is not None:
        receipt["badge"] = rendered_badge
    if glyph_replacements:
        receipt["glyph_replacements"] = glyph_replacements

    if out_path.suffix.lower() == ".webp":
        from misen.studio_graph import encode_webp

        data, webp = encode_webp(background)
        if require_lossless and webp.get("webp_codec") != "VP8L":
            raise ValueError(
                "무손실 VP8L WebP 인코딩이 용량 한도를 초과했습니다. "
                "--allow-lossy 없이 손실 WebP로 저장할 수 없습니다."
            )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(out_path, data)
        receipt["webp"] = webp
    else:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        background.save(out_path, format="PNG")
    receipt["out_sha256"] = sha256(out_path.read_bytes()).hexdigest()
    return receipt
