"""Visual QA: geometry, relative Stage-0 Z-scores, flat-region noise, safe zones, anatomy boxes, lightbox.

Gate 1A is the deterministic visual sieve (Plane 1). It never replaces the blind judge: a missing baseline,
missing anatomy boxes or a missing holistic verdict is reported as pending evidence, not as a pass.
Pillow and numpy are imported inside the functions that need them.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import struct
import unicodedata
from pathlib import Path

from misen import core_io, project_state

RATIOS = {"cover": (2 / 3, "2:3 표지"), "card": (3 / 2, "3:2 감정카드"), "banner": (16 / 9, "16:9 배너"),
          "ending": (1005 / 1490, "엔딩카드"), "banner3": (3.0, "3:1 배너"), "square": (1.0, "1:1")}
PLANE1_KINDS = {"cut": "card"}
MAX_WEBP_BYTES = 4_850_000
FIXED_TARGET_DIMS = {"cover": (5888, 8832), "card": (2208, 1472), "cut": (2208, 1472)}
FIXED_LAP_VAR_MIN, FIXED_TENENGRAD_MIN, FIXED_PSNR_RT_MAX = 580.0, 8500.0, 36.5
SHARP_MIN, DARK_MAX, GLARE_MAX = 3.5, 25.0, 18.0
CORNER_EDGE_MAX, RIGHT17_EDGE_MAX = 6.0, 6.0
LAB_DELTA_E_MAX, LAB_COSINE_MIN = 28.0, 0.72
EDGE_RATIO_MIN, EDGE_RATIO_MAX = 0.55, 1.85

Z_SCORE_FLOOR = -2.5
STD_FLOORS = {"tenengrad": (0.05, 1.0), "dark_ratio": (0.0, 2.0), "chroma": (0.05, 1.0), "flat_noise": (0.05, 0.05)}
MOBILE_WIDTH_PX, UI_SAFE_RIGHT_FRACTION = 360, 0.17
MOBILE_SAFE_BOUNDARY_PX = round(MOBILE_WIDTH_PX * (1 - UI_SAFE_RIGHT_FRACTION))
FLAT_PATCH_PX, FLAT_PERCENTILE = 32, 20

HAND_FACE_MIN, HAND_FACE_NEAR_MIN, HAND_FACE_NEAR_MAX = 0.31, 0.80, 1.12
HAND_EDGE_MIN_PX, HAND_FRAME_HEIGHT_MIN = 18, 0.08
SHOULDER_FACE_MIN, FORESHORTEN_DIFF_MAX = 1.15, 0.56
GATE_1A_EXIT_PENDING = 3
HOLISTIC_FIELDS = ("cut_id", "verdict", "summary", "blockers", "minors")

CALIPER_LONG_EDGE_MAX = 1568
CALIPER_TILE_OVERLAP = 0.1
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
SHEET_NAME_RE = re.compile(r"(?:body|detail|hand_detail)_sheet_\d+\.jpg|lightbox_grid\.jpg")
AGENT_ENV_KEYS = ("ANTIGRAVITY_AGENT", "CLAUDECODE", "CODEX_SANDBOX", "CODEX_THREAD_ID", "MISEN_AGENT_SESSION")
SAFE_POSE_ALTERNATIVES: dict[str, str] = {
    "folded_arms": "one hand on hip, other arm lowered",
    "both_hands_prop": "one hand supporting prop from underneath, other hand lowered",
    "sweeping_hair": "hand resting near collarbone, clear of hair strands",
    "pointing_finger": "open palm or relaxed gathered gesture",
    "five_finger_wrap": "support prop from behind or below with fewer exposed knuckle edges",
    "lower_edge_feet": "crop above knee or use 62/38 upper/lower framing",
}
POSE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("folded_arms", re.compile(r"\b(?:folded|crossed)\s+arms\b|팔짱", re.I)),
    ("both_hands_prop", re.compile(r"\bboth\s+hands\b|두\s*손으로|양손으로", re.I)),
    ("sweeping_hair", re.compile(r"\bsweeping\s+hair\b|머리(?:카락|칼)?을?\s*쓸어", re.I)),
    ("pointing_finger", re.compile(r"\bpointing\b|손가락으로\s*가리", re.I)),
    ("five_finger_wrap", re.compile(r"\bwrapping\b.*\bfingers\b|다섯\s*손가락으로\s*감", re.I)),
    ("lower_edge_feet", re.compile(r"\btoes?\b.*\b(?:edge|border)\b|발끝.*하단", re.I)),
)


def normalize_pose_tag(pose: str | None) -> str:
    if not (text := (pose or "").strip()):
        return ""
    for tag, pattern in POSE_PATTERNS:
        if pattern.search(text):
            return tag
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text.lower()).strip("_")[:40]

def pose_failure_warnings(project_dir: Path | str | None, template_id: str | None, pose: str | None) -> list[str]:
    if not (ptag := normalize_pose_tag(pose)) or not (records := project_state.read_telemetry(project_dir)):
        return []
    tpl_norm = re.sub(r"\s+", "_", (template_id or "").strip()).upper()
    trials = rejects = 0
    for rec in records:
        if rec.get("event") != "scene_qa" or rec.get("pose_tag") != ptag:
            continue
        rec_tpl = str(rec.get("template_id") or "").upper()
        if tpl_norm and rec_tpl and rec_tpl != tpl_norm and not tpl_norm.startswith(rec_tpl) and not rec_tpl.startswith(tpl_norm):
            continue
        if (verdict := rec.get("verdict")) in ("PASS", "REJECT"):
            trials += 1
            rejects += verdict == "REJECT"
    rate = (rejects + 1) / (trials + 4)
    if rejects >= 3 and rate > 0.35:
        alt = SAFE_POSE_ALTERNATIVES.get(ptag, "one hand resting out of frame or supporting prop from underneath")
        return [f"pose defect memory: ({template_id or 'any'}, {ptag}) rejected {rejects}/{trials} times "
                f"(Laplace failure rate {rate:.2f} > 0.35). Safer alternative: {alt}."]
    return []

def _owner_hmac_digest(key: bytes, cut_id: str, verdict: str, summary: str, blockers: list, minors: list, submission_sha256: str) -> str:
    payload = {"cut_id": cut_id, "verdict": verdict, "summary": summary, "blockers": blockers, "minors": minors, "submission_sha256": submission_sha256}
    return "hmac-sha256:" + hmac.new(key, core_io.canonical_json(payload).encode("utf-8"), hashlib.sha256).hexdigest()

def _resolve_owner_key(project_dir: Path | str | None, *, create: bool, strict_project: bool) -> bytes | None:
    if (env_secret := os.environ.get("MISEN_OWNER_SECRET", "").strip()) and len(env_secret) >= 16:
        return env_secret.encode("utf-8")
    if (pkey := project_state.owner_verdict_key(project_dir, create=create)) is not None:
        return pkey
    if strict_project:
        return None
    import secrets
    import tempfile
    kfile = Path(tempfile.gettempdir()) / "misen-standalone-owner.key"
    if kfile.is_file() and len(raw := kfile.read_text(encoding="utf-8").strip()) >= 32:
        return raw.encode("ascii", "replace")
    if not create:
        return None
    tok = secrets.token_hex(32)
    core_io.atomic_write_text(kfile, tok + "\n")
    return tok.encode("ascii")

def stamp_owner_verdict(image_path: Path | str, *, verdict: str, summary: str, cut_id: str | None = None,
                        blockers: list | None = None, minors: list | None = None, project_dir: Path | str | None = None) -> dict:
    if any(os.environ.get(k) for k in AGENT_ENV_KEYS):
        raise PermissionError("record-owner-verdict is strictly owner-only and cannot run inside an agent session")
    if not (img := Path(image_path)).is_file():
        raise ValueError(f"이미지 파일 없음: {img}")
    if (decision := verdict.strip().upper()) not in ("PASS", "REJECT"):
        raise ValueError("verdict는 PASS 또는 REJECT여야 합니다.")
    if not str(summary).strip():
        raise ValueError("summary에 판정 사유가 필요합니다.")
    cid, blk, mnr, img_sha = cut_id or img.stem, list(blockers or []), list(minors or []), core_io.sha256_file(img)
    target_dir = project_dir or img.parent
    has_proj = project_state.find_project_root(target_dir) is not None
    key = _resolve_owner_key(target_dir, create=True, strict_project=has_proj)
    if key is None:
        raise ValueError("소유자 서명 키를 생성하거나 읽을 수 없습니다.")
    stamp = _owner_hmac_digest(key, cid, decision, summary, blk, mnr, img_sha)
    return {"cut_id": cid, "verdict": decision, "summary": summary, "blockers": blk, "minors": mnr,
            "author": "owner", "submission_sha256": img_sha, "owner_stamp": stamp}

def build_coordinate_grid_overlay(image_path: Path | str, out_path: Path | str | None = None, *, grid: int = 10, max_long_edge: int = 1200) -> Path:
    from PIL import Image, ImageDraw
    src = Path(image_path)
    target = Path(out_path) if out_path else src.parent / "qa" / "lightbox_grid.jpg"
    with Image.open(src) as im:
        rgb = im.convert("RGB")
        orig_w, orig_h = rgb.size
        scale = min(1.0, max_long_edge / max(orig_w, orig_h))
        gw, gh = max(1, round(orig_w * scale)), max(1, round(orig_h * scale))
        canvas = rgb.resize((gw, gh), Image.Resampling.LANCZOS) if scale < 1.0 else rgb.copy()
    draw, font = ImageDraw.Draw(canvas), _sheet_font(max(12, min(gw, gh) // 45))
    for i in range(grid + 1):
        gx, gy = min(gw - 1, round(i * gw / grid)), min(gh - 1, round(i * gh / grid))
        for coords in ([(gx, 0), (gx, gh - 1)], [(0, gy), (gw - 1, gy)]):
            draw.line(coords, fill="#0b1018", width=3)
            draw.line(coords, fill="#00e5ff", width=1)
        if i < grid:
            lx, ly = min(gw - 52, gx + 3), min(gh - 20, gy + 3)
            draw.rectangle([lx - 1, 2, lx + 50, 18], fill="#0b1018")
            draw.text((lx, 2), f"x={round(i * orig_w / grid)}", fill="#ffd54f", font=font)
            if i > 0:
                draw.rectangle([2, ly - 1, 56, ly + 16], fill="#0b1018")
                draw.text((3, ly), f"y={round(i * orig_h / grid)}", fill="#ffd54f", font=font)
    for r in range(grid):
        for c in range(grid):
            cx, cy = round((c + 0.5) * gw / grid) - 12, round((r + 0.5) * gh / grid) - 7
            draw.text((cx + 1, cy + 1), f"{c},{r}", fill="#000000", font=font)
            draw.text((cx, cy), f"{c},{r}", fill="#ffffff", font=font)
    target.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(target, format="JPEG", quality=90, subsampling=0)
    return target


def have_pixel_libs() -> bool:
    try:
        import numpy  # noqa: F401
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


def image_errors() -> tuple[type[BaseException], ...]:
    """Exceptions that mean an image file is unreadable (the base tuple needs no Pillow)."""
    errors: tuple[type[BaseException], ...] = (OSError, ValueError, struct.error)
    try:
        from PIL import Image
    except ImportError:
        return errors
    return errors + (Image.DecompressionBombError,)


def webp_chunk_type(path: Path) -> str:
    raw = path.read_bytes()
    if path.suffix.lower() == ".webp" and len(raw) >= 16 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return raw[12:16].decode("ascii", errors="replace").strip()
    return path.suffix.lower().lstrip(".")


def read_image_dimensions(path: Path) -> tuple[int, int]:
    """(width, height) of PNG, JPEG or WebP read from the file header with the standard library."""
    data = path.read_bytes()
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = data[12:16]
        if kind == b"VP8X":
            return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
        if kind == b"VP8 ":
            w, h = struct.unpack("<HH", data[26:30])
            return w & 0x3FFF, h & 0x3FFF
        if kind == b"VP8L":
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if data[:2] == b"\xff\xd8":
        i = 2
        while i < len(data) - 9:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker == 0xFF:
                i += 1
                continue
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    raise ValueError(f"Unsupported or corrupt image header: {path.name}")


def _edge(gray) -> float:
    import numpy as np

    return float(np.std(np.diff(gray, axis=1)) * 100.0) if gray.size and gray.shape[1] > 1 else 0.0


def _srgb_to_lab(arr):
    """sRGB 0..1 array to CIELAB (D65) in pure NumPy."""
    import numpy as np

    lin = np.where(arr <= 0.04045, arr / 12.92, ((arr + 0.055) / 1.055) ** 2.4)
    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883
    eps, kappa = 216.0 / 24389.0, 24389.0 / 27.0
    fx, fy, fz = [np.where(t > eps, np.cbrt(t), (kappa * t + 16.0) / 116.0) for t in (x, y, z)]
    return 116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)


def _extract_style_features(path: Path) -> dict:
    """CIELAB palette histogram and Sobel edge density of the image downscaled to a 512px long edge."""
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        rgb = im.convert("RGB")
        rgb.thumbnail((512, 512), Image.Resampling.LANCZOS)
        arr = np.asarray(rgb, dtype=np.float32) / 255.0
    l_star, a_star, b_star = _srgb_to_lab(arr)
    h_l, _ = np.histogram(l_star, bins=16, range=(0.0, 100.0), density=True)
    h_a, _ = np.histogram(a_star, bins=16, range=(-110.0, 110.0), density=True)
    h_b, _ = np.histogram(b_star, bins=16, range=(-110.0, 110.0), density=True)
    hist = np.concatenate([h_l, h_a, h_b]).astype(np.float32)
    norm = float(np.linalg.norm(hist))
    if norm > 0:
        hist = hist / norm
    gray = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    if min(gray.shape) >= 3:
        gx = gray[1:-1, 2:] - gray[1:-1, :-2]
        gy = gray[2:, 1:-1] - gray[:-2, 1:-1]
        edge_density = float(np.mean(np.hypot(gx, gy)) * 100.0)
    else:
        edge_density = 0.0
    return {
        "lab_mean": np.array([float(np.mean(l_star)), float(np.mean(a_star)), float(np.mean(b_star))], dtype=np.float32),
        "lab_hist": hist,
        "edge_density": edge_density,
        "luma_p50": float(np.median(l_star)),
    }


def compare_style_features(target_feat: dict, ref_feat: dict) -> dict:
    import numpy as np

    delta_e = float(np.linalg.norm(target_feat["lab_mean"] - ref_feat["lab_mean"]))
    cosine = float(np.dot(target_feat["lab_hist"], ref_feat["lab_hist"]))
    ref_edge = max(ref_feat["edge_density"], 1e-4)
    return {
        "lab_mean_delta_e": round(delta_e, 2),
        "lab_hist_cosine": round(cosine, 4),
        "edge_density_ratio": round(float(target_feat["edge_density"] / ref_edge), 3),
        "luma_p50_delta": round(float(target_feat["luma_p50"] - ref_feat["luma_p50"]), 2),
    }


def _compute_sharpness_metrics(arr_rgb) -> dict:
    """Laplacian variance, Tenengrad, Sobel P95 and the 0.5x round-trip PSNR on full-range luma."""
    import numpy as np
    from PIL import Image

    y = (0.299 * arr_rgb[..., 0] + 0.587 * arr_rgb[..., 1] + 0.114 * arr_rgb[..., 2]) * 255.0
    h, w = y.shape
    if h < 4 or w < 4:
        return {"lap_var": 0.0, "tenengrad": 0.0, "sobel_p95": 0.0, "psnr_rt_05": 99.0}
    yp = np.pad(y, 1, mode="edge")
    lap = -4.0 * y + yp[:-2, 1:-1] + yp[2:, 1:-1] + yp[1:-1, :-2] + yp[1:-1, 2:]
    gx = ((yp[:-2, 2:] - yp[:-2, :-2]) + 2.0 * (yp[1:-1, 2:] - yp[1:-1, :-2]) + (yp[2:, 2:] - yp[2:, :-2]))
    gy = ((yp[2:, :-2] - yp[:-2, :-2]) + 2.0 * (yp[2:, 1:-1] - yp[:-2, 1:-1]) + (yp[2:, 2:] - yp[:-2, 2:]))
    grad_sq = gx * gx + gy * gy
    y_img = Image.fromarray(np.clip(y, 0, 255).astype(np.uint8))
    small = y_img.resize((max(1, w // 2), max(1, h // 2)), Image.Resampling.BOX)
    back = np.asarray(small.resize((w, h), Image.Resampling.BICUBIC), dtype=np.float32)
    mse = float(np.mean((y - back) ** 2))
    psnr = 99.0 if mse <= 1e-10 else float(10.0 * np.log10((255.0 ** 2) / mse))
    return {
        "lap_var": round(float(np.var(lap)), 2),
        "tenengrad": round(float(np.mean(grad_sq)), 2),
        "sobel_p95": round(float(np.percentile(np.sqrt(grad_sq), 95)), 2),
        "psnr_rt_05": round(psnr, 2),
    }


def webp_delivery_errors(path: Path, kind: str) -> list[str]:
    """Delivery rules of a WebP master: lossless VP8L (covers excepted) and at most MAX_WEBP_BYTES."""
    if path.suffix.lower() != ".webp":
        return []
    errors = []
    chunk = webp_chunk_type(path)
    if kind != "cover" and chunk != "VP8L":
        errors.append(f"2K 본편은 무손실 VP8L WebP가 필요합니다 (현재 {chunk}).")
    if path.stat().st_size > MAX_WEBP_BYTES:
        errors.append(f"WebP 용량 초과 ({path.stat().st_size} > {MAX_WEBP_BYTES} B).")
    return errors


def inspect_image(path: Path, *, kind: str = "cover", require_2k: bool = False, require_8k: bool = False,
                  min_long_edge: int | None = None, geometry_only: bool = False, style_ref: Path | None = None,
                  _ref_features: dict | None = None, fixed_gate: bool = False, webp_delivery: bool = False) -> dict:
    """Geometry, pixel readability and UI safe zones of one image.

    ``fixed_gate`` adds fixed delivery dimensions and absolute sharpness floors for a single calibrated template
    family; every other family is judged relatively with ``inspect_image_relative``.
    """
    path = Path(path)
    if not path.is_file():
        return {"ok": False, "errors": [f"이미지 파일 없음: {path}"], "warnings": [], "metrics": {}}
    w, h = read_image_dimensions(path)
    errors: list[str] = []
    warnings: list[str] = []
    if min(w, h) <= 0:
        raise ValueError("Invalid image dimensions")
    ratio = w / h
    if kind in RATIOS:
        expected, label = RATIOS[kind]
        if abs(ratio - expected) / expected > 0.05:
            errors.append(f"비율 불일치 ({w}x{h} = {ratio:.2f}, 기대 {label}).")
    if require_2k and max(w, h) < (1005 if kind == "ending" else 1400):
        errors.append(f"2K 미만 ({w}x{h}): Master_2K 티어로 다시 뽑으세요.")
    if require_8k:
        min_8k = 5400 if kind in {"cover", "ending"} else 7500
        if max(w, h) < min_8k:
            errors.append(f"8K 미만 ({w}x{h}): 장변 {min_8k}px 이상 8K 업스케일이 필요합니다.")
    if min_long_edge is not None and max(w, h) < min_long_edge:
        errors.append(f"해상도 미달 ({w}x{h}): 장변 {min_long_edge}px 이상 필요.")
    chunk = webp_chunk_type(path)
    if fixed_gate and kind in FIXED_TARGET_DIMS and (w, h) != FIXED_TARGET_DIMS[kind]:
        ew, eh = FIXED_TARGET_DIMS[kind]
        errors.append(f"고정 규격 불일치 ({w}x{h} != {ew}x{eh}).")
    if fixed_gate or webp_delivery:
        errors.extend(webp_delivery_errors(path, kind))
    metrics: dict = {"width": w, "height": h, "aspect_ratio": round(ratio, 3), "chunk": chunk, "pixel_qa": False}

    if geometry_only:
        return {"ok": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}
    if not have_pixel_libs():
        errors.append("Pillow/numpy 없음: 시각 확장 패키지가 있는 python으로 실행하거나 --geometry-only를 쓰세요.")
        return {"ok": False, "errors": errors, "warnings": warnings, "metrics": metrics, "exit": 2}

    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        rgb_im = im.convert("RGB")
        arr = np.asarray(rgb_im, dtype=np.float32) / 255.0
        fixed_cover = fixed_gate and kind == "cover" and (w, h) == FIXED_TARGET_DIMS["cover"]
        metric_arr = (np.asarray(rgb_im.resize((1472, 2208), Image.Resampling.BOX), dtype=np.float32) / 255.0
                      if fixed_cover else arr)
    gray = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    lap = -4.0 * gray[1:-1, 1:-1] + gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:]
    sharp = float(np.std(lap) * 100.0) if lap.size else 0.0
    dark = float(np.mean(gray < 5 / 255) * 100.0)
    glare = float(np.mean(gray > 244 / 255) * 100.0)
    sm = _compute_sharpness_metrics(metric_arr)
    metrics.update({"pixel_qa": True, "sharpness": round(sharp, 2), "dark_clip_pct": round(dark, 2),
                    "glare_pct": round(glare, 2), **sm})
    if fixed_gate:
        if sm["psnr_rt_05"] > FIXED_PSNR_RT_MAX:
            errors.append(f"저해상도 업스케일 의심 (psnr_rt_05={sm['psnr_rt_05']} > {FIXED_PSNR_RT_MAX}).")
        if sm["lap_var"] < FIXED_LAP_VAR_MIN:
            errors.append(f"Laplacian Var 미달 ({sm['lap_var']} < {FIXED_LAP_VAR_MIN}).")
        if sm["tenengrad"] < FIXED_TENENGRAD_MIN:
            errors.append(f"Tenengrad 미달 ({sm['tenengrad']} < {FIXED_TENENGRAD_MIN}).")
    if sharp < SHARP_MIN:
        warnings.append(f"선명도 낮음 ({sharp:.2f} < {SHARP_MIN}).")
    if dark > DARK_MAX:
        warnings.append(f"암부 뭉개짐 ({dark:.1f}% > {DARK_MAX}%).")
    if glare > GLARE_MAX:
        warnings.append(f"흰 영역 과다 ({glare:.1f}% > {GLARE_MAX}%): 흰 공백 배경·하이라이트 뭉개짐 의심.")

    if kind == "cover":
        cw, ch = int(w * 0.18), int(h * 0.12)
        corners = {"좌상": gray[:ch, :cw], "우상": gray[:ch, -cw:], "좌하": gray[-ch:, :cw], "우하": gray[-ch:, -cw:]}
        corner_edge = {k: round(_edge(v), 2) for k, v in corners.items()}
        metrics["corner_edge"] = corner_edge
        busy = [k for k, v in corner_edge.items() if v > CORNER_EDGE_MAX]
        if busy:
            warnings.append(f"표지 모서리 디테일 높음 {busy}: 배지·순위·성인마크와 겹칠 수 있음.")
    if kind == "card":
        right = gray[int(h * 0.10):int(h * 0.90), int(w * (1 - UI_SAFE_RIGHT_FRACTION)):]
        right_edge = _edge(right)
        metrics["right17_edge"] = round(right_edge, 2)
        if right_edge > RIGHT17_EDGE_MAX:
            warnings.append(f"우측 17% 디테일 높음 ({right_edge:.2f}): 이동 버튼과 겹침.")
    ref_feat = _ref_features
    if ref_feat is None and style_ref is not None:
        if not Path(style_ref).is_file():
            errors.append(f"스타일 기준 이미지 없음: {style_ref}")
        else:
            ref_feat = _extract_style_features(Path(style_ref))
    if ref_feat is not None:
        sc = compare_style_features(_extract_style_features(path), ref_feat)
        metrics["style_consistency"] = sc
        if sc["lab_hist_cosine"] < LAB_COSINE_MIN:
            warnings.append(f"화풍·색감 분포 이탈 의심 (lab_hist_cosine={sc['lab_hist_cosine']} < {LAB_COSINE_MIN}).")
        if sc["lab_mean_delta_e"] > LAB_DELTA_E_MAX:
            warnings.append(f"평균 색조·노출 편차 큼 (deltaE={sc['lab_mean_delta_e']} > {LAB_DELTA_E_MAX}).")
        if not (EDGE_RATIO_MIN <= sc["edge_density_ratio"] <= EDGE_RATIO_MAX):
            warnings.append(
                f"윤곽선 밀도 이탈 (edge_ratio={sc['edge_density_ratio']} ∉ [{EDGE_RATIO_MIN}, {EDGE_RATIO_MAX}])."
            )
    return {"ok": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}


def _sheet_font(size: int = 20):
    """Label font: the rig's typesetting font when configured, else the Pillow default."""
    from PIL import ImageFont

    try:
        from misen.typeset import resolve_font

        path = resolve_font("title_bold")
        if path is not None:
            return ImageFont.truetype(str(path), size=size)
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    return ImageFont.load_default(size=size)


def _sheets(entries: list[tuple[dict, Path]], output: Path, prefix: str, columns: int, lines: int,
            cell: tuple[int, int]) -> list[str]:
    from PIL import Image, ImageDraw

    font = _sheet_font(max(16, cell[1] // 48))
    pages = []
    per_page = columns * lines
    for offset in range(0, len(entries), per_page):
        canvas = Image.new("RGB", (columns * cell[0], lines * cell[1]), "#18202b")
        draw = ImageDraw.Draw(canvas)
        for index, (asset, path) in enumerate(entries[offset:offset + per_page]):
            with Image.open(path) as image:
                thumb = image.convert("RGB")
                thumb.thumbnail((cell[0] - 16, cell[1] - 42), Image.Resampling.LANCZOS)
            x, y = index % columns * cell[0], index // columns * cell[1]
            canvas.paste(thumb, (x + (cell[0] - thumb.width) // 2, y + 6))
            try:
                draw.text((x + 8, y + cell[1] - 30), asset["asset_id"], fill="white", font=font)
            except UnicodeEncodeError:
                draw.text((x + 8, y + cell[1] - 30), str(offset + index + 1), fill="white", font=font)
        name = f"{prefix}_{offset // per_page + 1:02}.jpg"
        canvas.save(output / name, quality=92, subsampling=0)
        pages.append(name)
    return pages


def _hand_detail_sheets(entries: list[tuple[dict, Path]], output: Path, cell: tuple[int, int] = (512, 548)) -> list[str]:
    """Enlarged 3x2 hand-crop sheets for assets whose metadata lists ``hand_bboxes``."""
    from PIL import Image, ImageDraw

    crops: list[tuple[str, object]] = []
    for asset, path in entries:
        boxes = asset.get("hand_bboxes") or []
        if not isinstance(boxes, list) or not boxes:
            continue
        with Image.open(path) as image:
            rgb = image.convert("RGB")
            w, h = rgb.size
            for idx, box in enumerate(boxes):
                if not (isinstance(box, (list, tuple)) and len(box) == 4):
                    continue
                x1, y1, x2, y2 = [int(v) for v in box]
                cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
                side = max(128, int(max(x2 - x1, y2 - y1) * 1.4))
                lx1 = max(0, int(cx - side / 2))
                ly1 = max(0, int(cy - side / 2))
                lx2 = min(w, lx1 + side)
                ly2 = min(h, ly1 + side)
                crop = rgb.crop((lx1, ly1, max(lx1 + 1, lx2), max(ly1 + 1, ly2)))
                crops.append((f"{asset['asset_id']}#H{idx + 1}", crop.resize((cell[0] - 12, cell[0] - 12), Image.Resampling.LANCZOS)))
    if not crops:
        return []
    font = _sheet_font(18)
    cols, rows = 3, 2
    per_page = cols * rows
    pages = []
    for offset in range(0, len(crops), per_page):
        canvas = Image.new("RGB", (cols * cell[0], rows * cell[1]), "#141821")
        draw = ImageDraw.Draw(canvas)
        for index, (label, crop) in enumerate(crops[offset:offset + per_page]):
            x, y = index % cols * cell[0], index // cols * cell[1]
            canvas.paste(crop, (x + 6, y + 6))
            try:
                draw.text((x + 8, y + cell[0]), label, fill="#f5c542", font=font)
            except UnicodeEncodeError:
                draw.text((x + 8, y + cell[0]), str(offset + index + 1), fill="#f5c542", font=font)
        name = f"hand_detail_sheet_{offset // per_page + 1:02}.jpg"
        canvas.save(output / name, quality=92, subsampling=0)
        pages.append(name)
    return pages


def inspect_batch(directory: Path, plan: dict, *, geometry_only: bool = False, require_2k: bool = False,
                  require_8k: bool = False, min_long_edge: int | None = None, style_ref: Path | None = None,
                  strict: bool = False, max_mb: float = 5.0, sheet_out: Path | None = None,
                  fixed_gate: bool = False) -> dict:
    """Inspect every asset of a matrix plan, write contact sheets and the ``reroll_queue.json`` receipt."""
    directory = Path(directory)
    if not directory.is_dir() or not math.isfinite(max_mb) or max_mb <= 0:
        raise ValueError("배치 폴더와 양수 max-mb가 필요합니다.")
    if not isinstance(plan, dict) or not isinstance(plan.get("assets"), list):
        raise ValueError("matrix_plan.assets 배열이 필요합니다.")
    if not geometry_only and not have_pixel_libs():
        raise ValueError("픽셀 QA에는 Pillow/numpy가 필요합니다.")
    ref_features = None
    if not geometry_only and style_ref is not None:
        if not Path(style_ref).is_file():
            raise ValueError(f"스타일 기준 이미지 없음: {style_ref}")
        ref_features = _extract_style_features(Path(style_ref))
    output = Path(sheet_out) if sheet_out else directory / "qa"
    records, failed, errors, warnings = {}, [], [], []
    present: dict[str, list[Path]] = {}
    separate_output = output.resolve() != directory.resolve() and output.resolve().is_relative_to(directory.resolve())
    for image in sorted(directory.rglob("*")):
        if (image.is_file() and image.suffix.lower() in IMAGE_SUFFIXES
                and not (separate_output and image.resolve().is_relative_to(output.resolve()))
                and not SHEET_NAME_RE.fullmatch(image.name)):
            present.setdefault(unicodedata.normalize("NFC", image.stem), []).append(image)
    prior_path = output / "reroll_queue.json"
    prior = json.loads(prior_path.read_text(encoding="utf-8")) if prior_path.is_file() else {}
    approvals = {row["asset_id"]: row for row in prior.get("queue", [])
                 if row.get("age_review") == "ok" and prior.get("spec_hash") == plan.get("spec_hash")}
    available, critical = [], []
    for asset in plan["assets"]:
        if not isinstance(asset, dict) or not isinstance(asset.get("asset_id"), str) or not asset["asset_id"]:
            raise ValueError("유효한 asset_id가 필요합니다.")
        aid = asset["asset_id"]
        if aid in records:
            raise ValueError(f"중복 asset_id: {aid}")
        sources = present.get(aid, [])
        kind = asset.get("kind", "card")
        qa_kind = kind
        if kind in {"cut", "banner"}:
            qa_kind = {"2:3": "cover", "3:2": "card", "16:9": "banner", "3:1": "banner3",
                       "1:1": "square"}.get(asset.get("aspect", "16:9" if kind == "banner" else "3:2"), "")
        if qa_kind not in RATIOS:
            raise ValueError(f"{aid}: 지원하지 않는 이미지 규격.")
        age_gate = asset.get("safety") in {"safe_alluring", "adult_private"}
        digest = None
        if len(sources) != 1:
            inspection = {"errors": ["파일 누락" if not sources else "같은 stem의 이미지가 여러 개 있습니다."],
                          "warnings": [], "metrics": {}}
        else:
            path = sources[0]
            over_max = path.stat().st_size > max_mb * 1_000_000
            try:
                inspection = inspect_image(
                    path, kind=qa_kind, require_2k=require_2k, require_8k=require_8k,
                    min_long_edge=min_long_edge, geometry_only=geometry_only, _ref_features=ref_features,
                    fixed_gate=fixed_gate)
                digest = core_io.sha256_file(path)
                if not geometry_only:
                    available.append((asset, path))
                    if kind in {"cover", "ending"} or asset.get("tier") in (3, "tier3") or age_gate:
                        critical.append((asset, path))
            except image_errors():
                inspection = {"errors": ["손상되었거나 지원하지 않는 이미지."], "warnings": [], "metrics": {}}
            if over_max:
                inspection["errors"].append(f"파일이 {max_mb:g} MB를 초과합니다.")
        errors.extend(f"{aid}: {message}" for message in inspection["errors"])
        warnings.extend(f"{aid}: {message}" for message in inspection["warnings"])
        ok = not inspection["errors"] and not (strict and inspection["warnings"])
        record = {"asset_id": aid, "ok": ok, "image_sha256": digest, "errors": inspection["errors"],
                  "warnings": inspection["warnings"], "metrics": inspection["metrics"]}
        if age_gate:
            reviewed = approvals.get(aid, {})
            record["age_review"] = "ok" if digest and digest == reviewed.get("image_sha256") else "pending"
        if not ok or age_gate or inspection["warnings"]:
            failed.append(record)
        records[aid] = record
    output.mkdir(parents=True, exist_ok=True)
    body = _sheets(available, output, "body_sheet", 2, 2, (960, 1024)) if available else []
    detail = _sheets(critical, output, "detail_sheet", 2, 2, (1100, 1536)) if critical else []
    hand_sheets = _hand_detail_sheets(available, output) if available else []
    if not geometry_only and isinstance(prior, dict):
        active = set(body + detail + hand_sheets)
        prior_pages = (prior.get("body_sheets", [])
                       + prior.get("detail_sheets", []) + prior.get("hand_detail_sheets", []))
        for stale in prior_pages:
            if SHEET_NAME_RE.fullmatch(stale) and stale not in active:
                (output / stale).unlink(missing_ok=True)
    report = {"ok": not errors and not (strict and warnings), "spec_hash": plan.get("spec_hash"),
              "pixel_qa": not geometry_only, "errors": errors, "warnings": warnings,
              "body_sheets": body, "detail_sheets": detail, "hand_detail_sheets": hand_sheets,
              "queue": failed, "results": records}
    if not geometry_only and len(available) >= 2:
        import numpy as np

        feats = [_extract_style_features(path) for _, path in available]
        edge_densities = [float(f["edge_density"]) for f in feats]
        edge_min = min(edge_densities)
        edge_max = max(edge_densities)
        edge_spread_ratio = edge_max / max(edge_min, 1e-4)
        centroid = np.mean([f["lab_hist"] for f in feats], axis=0)
        cnorm = float(np.linalg.norm(centroid))
        if cnorm > 0:
            centroid = centroid / cnorm
        min_centroid_cosine = min(float(np.dot(f["lab_hist"], centroid)) for f in feats)
        report["batch_style_drift"] = {
            "checked": len(feats),
            "edge_density_min": round(edge_min, 3),
            "edge_density_max": round(edge_max, 3),
            "edge_spread_ratio": round(edge_spread_ratio, 3),
            "min_centroid_cosine": round(min_centroid_cosine, 4),
        }
        if edge_spread_ratio > 2.40:
            warnings.append(
                f"배치 내 화풍(윤곽선 밀도) 편차 큼 (edge_spread_ratio={edge_spread_ratio:.2f} > 2.40): "
                "동일 화풍 헤더·SnapRef/LoRA 고정 여부를 점검하세요."
            )
            report["ok"] = not errors and not (strict and warnings)
    if ref_features is not None:
        rows = [r["metrics"]["style_consistency"] for r in records.values() if "style_consistency" in r.get("metrics", {})]
        if rows:
            report["style_consistency_summary"] = {
                "ref_image": str(style_ref),
                "checked": len(rows),
                "min_lab_hist_cosine": min(x["lab_hist_cosine"] for x in rows),
                "max_lab_mean_delta_e": max(x["lab_mean_delta_e"] for x in rows),
                "min_edge_ratio": min(x["edge_density_ratio"] for x in rows),
                "max_edge_ratio": max(x["edge_density_ratio"] for x in rows),
            }
    core_io.atomic_write_text(prior_path, json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return report


def box_mean(values, radius: int):
    import numpy as np

    out = np.asarray(values, dtype=np.float64)
    if radius <= 0:
        return out
    size = 2 * radius + 1
    for axis in (0, 1):
        pad = [(radius, radius) if a == axis else (0, 0) for a in (0, 1)]
        c = np.cumsum(np.pad(out, pad, mode="edge"), axis=axis)
        c = np.concatenate([np.zeros_like(np.take(c, [0], axis=axis)), c], axis=axis)
        n = c.shape[axis]
        out = (np.take(c, range(size, n), axis=axis) - np.take(c, range(0, n - size), axis=axis)) / size
    return out


_box_mean = box_mean


def compute_flat_region_noise(gray_arr, patch_size: int = FLAT_PATCH_PX, flat_percentile: float = FLAT_PERCENTILE) -> dict:
    """High-frequency Laplacian std inside the flattest patches (sky, wall, cheek).

    Flatness is judged on a 5x5 box-filtered copy so decoder grain or ringing does not hide its own patches;
    noise is the Laplacian std of the original pixels there. Global Tenengrad rewards that grain, this does not.
    Input is grayscale 0..255 (0..1 floats are rescaled).
    """
    import numpy as np

    g = np.asarray(gray_arr, dtype=np.float64)
    if g.ndim != 2 or min(g.shape) < 8:
        raise ValueError("compute_flat_region_noise needs a 2D gray array of at least 8x8")
    if g.max() <= 1.0 + 1e-9:
        g = g * 255.0
    ps = int(patch_size) if min(g.shape) >= 2 * int(patch_size) else max(8, min(g.shape) // 4)
    low = box_mean(g, 2)
    grad = np.zeros_like(low)
    grad[:, :-1] += np.abs(np.diff(low, axis=1))
    grad[:-1, :] += np.abs(np.diff(low, axis=0))
    p = np.pad(g, 1, mode="edge")
    lap = -4.0 * g + p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]
    rows, cols = g.shape[0] // ps, g.shape[1] // ps
    flat = np.empty(rows * cols)
    noise = np.empty(rows * cols)
    for i in range(rows):
        for j in range(cols):
            sl = (slice(i * ps, (i + 1) * ps), slice(j * ps, (j + 1) * ps))
            flat[i * cols + j] = grad[sl].mean()
            noise[i * cols + j] = lap[sl].std()
    threshold = float(np.percentile(flat, flat_percentile))
    chosen = noise[flat <= threshold]
    return {"flat_noise_laplacian_std": round(float(np.median(chosen)), 4), "patches_used": int(chosen.size),
            "patches_total": int(flat.size), "patch_size": ps, "flatness_threshold": round(threshold, 4)}


def relative_metrics(image_path) -> dict:
    """The four numbers compared against a Stage-0 baseline: Tenengrad, dark ratio, Lab chroma, flat noise."""
    if not have_pixel_libs():
        raise ValueError("relative QA needs Pillow/numpy (run with the visual interpreter)")
    import numpy as np
    from PIL import Image

    with Image.open(image_path) as im:
        arr = np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
    gray = (0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]) * 255.0
    _, a_star, b_star = _srgb_to_lab(arr)
    return {"tenengrad": _compute_sharpness_metrics(arr)["tenengrad"],
            "dark_ratio": round(float(np.mean(gray < 5.0) * 100.0), 4),
            "chroma": round(float(np.mean(np.hypot(a_star, b_star))), 4),
            "flat_noise": compute_flat_region_noise(gray)["flat_noise_laplacian_std"]}


def _floored_std(values, key: str) -> float:
    import numpy as np

    rel, absolute = STD_FLOORS[key]
    arr = np.asarray(values, dtype=np.float64)
    std = float(arr.std(ddof=1)) if arr.size > 1 else 0.0
    return max(std, rel * abs(float(arr.mean())), absolute)


def calibrate_stage0_distribution(image_paths) -> dict:
    """Stage-0 baseline (same template, same resolution) for relative Z-score QA.

    Small Stage-0 sets give tiny spreads, so each std has a floor (STD_FLOORS). The flat-noise ceiling is
    mean + 3 sigma. Store everything except ``samples`` in the profile's ``qa_calibration_baseline``.
    """
    from datetime import datetime, timezone

    import numpy as np

    paths = [Path(p) for p in image_paths]
    if len(paths) < 2:
        raise ValueError("Stage-0 calibration needs at least 2 approved images (6 recommended)")
    samples = [{"image": p.name, **relative_metrics(p)} for p in paths]
    col = {key: [s[key] for s in samples] for key in ("tenengrad", "dark_ratio", "chroma", "flat_noise")}
    mean = {key: float(np.mean(v)) for key, v in col.items()}
    std = {key: _floored_std(v, key) for key, v in col.items()}
    return {"tenengrad_mean": round(mean["tenengrad"], 4), "tenengrad_std": round(std["tenengrad"], 4),
            "dark_ratio_mean": round(mean["dark_ratio"], 4), "dark_ratio_std": round(std["dark_ratio"], 4),
            "chroma_mean": round(mean["chroma"], 4), "chroma_std": round(std["chroma"], 4),
            "flat_noise_mean": round(mean["flat_noise"], 4), "flat_noise_std": round(std["flat_noise"], 4),
            "flat_noise_laplacian_ceiling": round(mean["flat_noise"] + 3.0 * std["flat_noise"], 4),
            "z_score_floor": Z_SCORE_FLOOR, "n_samples": len(samples),
            "calibrated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "samples": samples}


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def inspect_image_relative(image_path, baseline_profile: dict, *, kind: str = "story") -> dict:
    """Judge an image against its own template's Stage-0 distribution instead of one global threshold.

    Fails on blur (Tenengrad z below the floor), unintended black crush (dark-ratio z above the mirrored floor)
    and decoder grain or ringing (flat-patch Laplacian std above the calibrated ceiling). A baseline of deep-shadow
    work already carries its shadows, so intentional chiaroscuro passes while extra crush beyond it still fails.
    """
    baseline = baseline_profile.get("qa_calibration_baseline") or baseline_profile
    policy = baseline_profile.get("dark_clip_policy", baseline.get("dark_clip_policy", "standard_relative_zscore"))
    needed = ("tenengrad_mean", "tenengrad_std", "dark_ratio_mean", "dark_ratio_std", "flat_noise_laplacian_ceiling")
    stds = ("tenengrad_std", "dark_ratio_std")
    if any(not _is_number(baseline.get(k)) for k in needed) or any(baseline[k] <= 0 for k in stds):
        return {"ok": False, "status": "pending_calibration", "kind": kind, "policy": policy,
                "errors": ["baseline pending: run calibrate_stage0_distribution on the approved Stage-0 cuts first"],
                "warnings": [], "metrics": {}, "z_scores": {}}
    floor = float(baseline.get("z_score_floor", Z_SCORE_FLOOR))
    m = relative_metrics(image_path)
    z = {"tenengrad": (m["tenengrad"] - baseline["tenengrad_mean"]) / baseline["tenengrad_std"],
         "dark_ratio": (m["dark_ratio"] - baseline["dark_ratio_mean"]) / baseline["dark_ratio_std"]}
    if _is_number(baseline.get("chroma_mean")) and baseline.get("chroma_std"):
        z["chroma"] = (m["chroma"] - baseline["chroma_mean"]) / baseline["chroma_std"]
    z = {k: round(v, 3) for k, v in z.items()}
    errors, warnings = [], []
    if z["tenengrad"] < floor:
        errors.append(f"blur vs Stage-0: Tenengrad z={z['tenengrad']} < {floor}")
    if z["dark_ratio"] > -floor:
        errors.append(f"black crush vs Stage-0: dark-ratio z={z['dark_ratio']} > {-floor}")
    if m["flat_noise"] > baseline["flat_noise_laplacian_ceiling"]:
        errors.append(f"flat-region grain/ringing: {m['flat_noise']} > ceiling {baseline['flat_noise_laplacian_ceiling']}")
    if abs(z.get("chroma", 0.0)) > 3.0:
        warnings.append(f"Lab chroma z={z['chroma']} drifts from Stage-0")
    if policy == "standard_relative_zscore" and m["dark_ratio"] > DARK_MAX:
        warnings.append(f"absolute dark clip {m['dark_ratio']}% > {DARK_MAX}% (standard family)")
    return {"ok": not errors, "status": "judged", "kind": kind, "policy": policy, "errors": errors,
            "warnings": warnings, "metrics": m, "z_scores": z}


def build_local_360px_lightbox_html(items, out_html_path, *, title: str = "360px Mobile & 2K Loupe QA",
                                    embed: bool = False) -> Path:
    """HTML QA sheet: every image at 360px width, a right-17% (x >= 299px) UI mask toggle, a 1:1 loupe on click
    and QA badges. Defaults to relative file links (pass ``embed=True`` for base64 data URIs)."""
    import base64
    import os
    from html import escape

    out_html_path = Path(out_html_path)
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    cards = []
    for index, item in enumerate(items):
        item = {"path": item} if isinstance(item, (str, Path)) else dict(item)
        path = Path(item["path"])
        if embed:
            src = (f"data:{mime.get(path.suffix.lower(), 'application/octet-stream')};base64,"
                   + base64.b64encode(path.read_bytes()).decode("ascii"))
        else:
            src = Path(os.path.relpath(path.resolve(), out_html_path.parent.resolve())).as_posix()
        try:
            w, h = read_image_dimensions(path)
            size = f"{w}×{h}"
        except image_errors():
            size = "?"
        ok = item.get("ok")
        badges = [f'<span class="badge {"pass" if ok else "fail" if ok is False else "info"}">'
                  f'{"PASS" if ok else "FAIL" if ok is False else "UNJUDGED"}</span>', f'<span class="badge info">{size}</span>']
        for key, value in (item.get("metrics") or {}).items():
            badges.append(f'<span class="badge info">{escape(str(key))}={escape(str(value))}</span>')
        label = escape(str(item.get("label", path.name)))
        cards.append(f'<figure class="card"><div class="frame" data-i="{index}" title="click: 1:1 native loupe">'
                     f'<img src="{escape(src, quote=True)}" alt="{label}" width="{MOBILE_WIDTH_PX}">'
                     f'<div class="ui-mask" aria-hidden="true"></div></div>'
                     f'<figcaption><b>{label}</b> {" ".join(badges)}</figcaption></figure>')
    mask_w = MOBILE_WIDTH_PX - MOBILE_SAFE_BOUNDARY_PX
    html = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><title>{escape(title)}</title>
<style>
body{{margin:0;background:#14171c;color:#e8ebf0;font:14px/1.4 "Noto Sans KR","Malgun Gothic",sans-serif}}
header{{position:sticky;top:0;z-index:2;background:#1d222a;padding:10px 16px;display:flex;gap:12px;align-items:center}}
main{{display:flex;flex-wrap:wrap;gap:18px;padding:16px}}
.card{{margin:0;width:{MOBILE_WIDTH_PX}px}}
.frame{{position:relative;width:{MOBILE_WIDTH_PX}px;cursor:zoom-in}}
.frame img{{display:block;width:{MOBILE_WIDTH_PX}px;height:auto}}
.ui-mask{{display:none;position:absolute;top:0;bottom:0;left:{MOBILE_SAFE_BOUNDARY_PX}px;width:{mask_w}px;
 background:repeating-linear-gradient(45deg,#ff2d6f66 0 6px,#ff2d6f22 6px 12px);border-left:2px dashed #ff2d6f}}
body.mask-on .ui-mask{{display:block}}
.badge{{display:inline-block;margin:2px 2px 0 0;padding:1px 6px;border-radius:9px;font-size:12px;background:#2c3440}}
.badge.pass{{background:#1f7a46}}.badge.fail{{background:#b3261e}}
#loupe{{display:none;position:fixed;inset:0;z-index:5;background:#000e;overflow:auto;cursor:zoom-out}}
#loupe img{{display:block;max-width:none;width:auto;height:auto;margin:0}}
#loupe p{{position:fixed;top:8px;right:16px;margin:0;background:#000a;padding:4px 8px}}
</style>
<body><header><b>{escape(title)}</b><span>360px mobile width · right-17% safe boundary at {MOBILE_SAFE_BOUNDARY_PX}px</span>
<button id="maskToggle" type="button">UI mask (right 17% · {MOBILE_SAFE_BOUNDARY_PX}px) on/off</button></header>
<main>{"".join(cards)}</main>
<div id="loupe" role="dialog" aria-label="1:1 native loupe"><p>1:1 native · Esc / click to close</p><img alt=""></div>
<script>
const loupe=document.getElementById('loupe'),big=loupe.querySelector('img');
document.getElementById('maskToggle').onclick=()=>document.body.classList.toggle('mask-on');
document.querySelectorAll('.frame').forEach(f=>f.onclick=()=>{{big.src=f.querySelector('img').src;loupe.style.display='block';}});
loupe.onclick=()=>{{loupe.style.display='none';}};
document.addEventListener('keydown',e=>{{if(e.key==='Escape')loupe.style.display='none';}});
</script></body></html>
"""
    return core_io.atomic_write_text(out_html_path, html)


def judge_rubric() -> dict:
    """Blocker categories of the visual judge rubric (the Ring 0 rubric is the single owner)."""
    from misen.rig import read_resource_json

    rubric = read_resource_json("profiles", "rubrics", "visual_rubric.json")
    return {"blocker_categories": list(rubric["blocker_categories"]), "required_fields": list(HOLISTIC_FIELDS)}


def _box(value, name: str, width: int, height: int) -> tuple[float, float, float, float]:
    if not (isinstance(value, (list, tuple)) and len(value) == 4 and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in value)):
        raise ValueError(f"{name}: [x1, y1, x2, y2] 픽셀 좌표 4개가 필요합니다.")
    x1, y1, x2, y2 = map(float, value)
    if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
        raise ValueError(f"{name}: 이미지({width}x{height}) 안의 x1<x2, y1<y2 박스가 아닙니다.")
    return x1, y1, x2, y2


def _positive(value, name: str) -> float:
    if not (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0):
        raise ValueError(f"{name}: 양수 픽셀 값이 필요합니다.")
    return float(value)


def check_anatomy_boxes(boxes: dict, width: int, height: int) -> dict:
    """Perspective-aware hand and shoulder ratios from boxes measured at 1:1.

    Blocks only real defects: mini hands (box_max / H_face < 0.31) and hands cut by the frame (edge distance
    < 18 px; check multi-panel cuts per visible slot crop). Near-camera hands 0.80~1.12x H_face, half-profile
    shoulders >= 1.15x face width and left/right foreshortening <= 0.56 are normal perspective. Beyond those
    (possible same-plane giant hand, narrow shoulders, collapsed limb) is a warning for the holistic verdict,
    because 2D boxes cannot tell depth.
    """
    if not isinstance(boxes, dict):
        raise ValueError("anatomy boxes JSON은 객체여야 합니다.")
    hands = boxes.get("hand_bboxes", [])
    if not isinstance(hands, list):
        raise ValueError("hand_bboxes는 배열이어야 합니다(보이는 손이 없으면 []).")
    face = _box(boxes["face_bbox"], "face_bbox", width, height) if boxes.get("face_bbox") is not None else None
    if (hands or boxes.get("shoulder_width_px") is not None) and face is None:
        raise ValueError("손·어깨 비율에는 face_bbox가 필요합니다.")
    errors, warnings, metrics = [], [], {"hands": []}
    for index, raw in enumerate(hands, 1):
        x1, y1, x2, y2 = _box(raw, f"hand_bboxes[{index - 1}]", width, height)
        ratio = max(x2 - x1, y2 - y1) / (face[3] - face[1])
        edge = min(x1, y1, width - x2, height - y2)
        frame_pct = (y2 - y1) / height
        kind = ("mini" if ratio < HAND_FACE_MIN else "normal" if ratio < HAND_FACE_NEAR_MIN
                else "near_camera" if ratio <= HAND_FACE_NEAR_MAX else "oversize")
        metrics["hands"].append({"index": index, "box_max_over_face_h": round(ratio, 3), "edge_dist_px": round(edge, 1),
                                 "frame_height_pct": round(frame_pct * 100, 2), "class": kind})
        if kind == "mini":
            errors.append(f"손{index} 미니 손: box_max/H_face={ratio:.2f} < {HAND_FACE_MIN} (겹쳐 뭉개짐 — 카메라를 당기거나 손을 화면 밖으로).")
        elif kind == "oversize":
            warnings.append(f"손{index} 거대 손 의심: box_max/H_face={ratio:.2f} > {HAND_FACE_NEAR_MAX} — 카메라 쪽 전경 원근이 아니면(얼굴과 같은 Z평면) 반려.")
        if edge < HAND_EDGE_MIN_PX:
            errors.append(f"손{index} 프레임 경계에 잘림: edge_dist={edge:.0f}px < {HAND_EDGE_MIN_PX}px.")
        if frame_pct < HAND_FRAME_HEIGHT_MIN:
            warnings.append(f"손{index} 높이 {frame_pct * 100:.1f}% < 화면 세로 8%: 손가락 뭉개짐 고위험 — 1:1 확인.")
    if boxes.get("shoulder_width_px") is not None:
        ratio = _positive(boxes["shoulder_width_px"], "shoulder_width_px") / (face[2] - face[0])
        metrics["shoulder_over_face_w"] = round(ratio, 3)
        if ratio < SHOULDER_FACE_MIN:
            warnings.append(f"좁은 어깨 의심: sh_w/face_w={ratio:.2f} < {SHOULDER_FACE_MIN} — 과확대 목·좁은 어깨인지 1:1 확인.")
    limbs = boxes.get("limb_lengths_px")
    if limbs is not None:
        if not (isinstance(limbs, list) and len(limbs) == 2):
            raise ValueError("limb_lengths_px: [화면 왼쪽 팔, 화면 오른쪽 팔] 길이 2개가 필요합니다.")
        left, right = (_positive(v, "limb_lengths_px") for v in limbs)
        diff = abs(left - right) / max(left, right)
        metrics["foreshortening_lr_diff"] = round(diff, 3)
        if diff > FORESHORTEN_DIFF_MAX:
            warnings.append(f"좌우 팔 길이 차 {diff:.2f} > {FORESHORTEN_DIFF_MAX}: 원근 단축을 넘는 팔 길이 붕괴 의심.")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}


def check_holistic_verdict(verdict, cut_id: str, rubric: dict | None = None,
                           image_sha256: str | None = None, *, project_dir: Path | str | None = None,
                           require_owner_stamp: bool = False) -> dict:
    """Validate a holistic verdict for one cut and verify cryptographic owner provenance when stamped or in a project."""
    rubric = rubric or judge_rubric()
    if not isinstance(verdict, dict):
        return {"status": "fail", "errors": ["holistic verdict는 JSON 객체여야 합니다."]}
    errors = []
    author = str(verdict.get("author") or "unrecorded")
    provenance = "owner" if author == "owner" else "hand_written"
    missing = [key for key in HOLISTIC_FIELDS if key not in verdict]
    if verdict.get("cut_id") != cut_id:
        errors.append(f"holistic verdict가 다른 컷({verdict.get('cut_id')!r})의 판정입니다(기대 {cut_id!r}).")
    if image_sha256 and verdict.get("submission_sha256") not in (None, image_sha256):
        errors.append("holistic verdict가 이 이미지와 다른 바이트를 심사했습니다(submission_sha256 불일치).")
    summary = verdict.get("summary", "")
    if missing:
        errors.append(f"holistic verdict 필드 누락 {missing}.")
    blockers = verdict.get("blockers") if isinstance(verdict.get("blockers"), list) else []
    unknown = sorted({str(b.get("category")) for b in blockers if isinstance(b, dict)} - set(rubric["blocker_categories"]))
    if unknown:
        errors.append(f"알 수 없는 BLOCKER 범주 {unknown}.")
    decision = verdict.get("verdict")
    if decision not in ("PASS", "REJECT"):
        errors.append(f"holistic verdict {decision!r}는 PASS/REJECT가 아닙니다(심판 오류면 다시 실행).")
    elif decision == "REJECT" or blockers:
        detail = "; ".join(f"{b.get('category')}@{b.get('location')}: {b.get('detail')}" for b in blockers if isinstance(b, dict))
        errors.append(f"holistic REJECT: {detail or 'BLOCKER 상세 없음'}.")
    if not str(summary).strip():
        errors.append("holistic verdict summary에 판정 사유가 필요합니다.")

    stamp = verdict.get("owner_stamp")
    has_project = project_state.find_project_root(project_dir) is not None if project_dir is not None else False
    strict_key = has_project or require_owner_stamp
    if author == "owner" and not errors:
        if stamp is not None:
            sub_sha = image_sha256 or str(verdict.get("submission_sha256") or "")
            key = _resolve_owner_key(project_dir, create=False, strict_project=strict_key)
            minors = verdict.get("minors") if isinstance(verdict.get("minors"), list) else []
            if key is None:
                errors.append("holistic verdict owner_stamp 검증 실패: 프로젝트 소유자 서명 키(.misen/owner_verdict.key)가 없습니다(위조 의심).")
            else:
                expected = _owner_hmac_digest(key, cut_id, str(decision), str(summary), blockers, minors, sub_sha)
                if not sub_sha or not hmac.compare_digest(str(stamp), expected):
                    errors.append("holistic verdict owner_stamp 서명 불일치(위조 또는 이미지 변경).")
        elif strict_key:
            provenance = "hand_written"

    status = "fail" if errors else "owner_review" if provenance == "hand_written" else "pass"
    return {"status": status, "errors": errors, "verdict": decision, "provenance": provenance, "author": author,
            "stamped": bool(stamp and not errors), "blocker_count": len(blockers),
            "minor_count": len(verdict["minors"]) if isinstance(verdict.get("minors"), list) else 0}


def run_gate_1a(image: Path, *, kind: str = "card", baseline: dict | None = None, anatomy: dict | None = None,
                holistic: dict | None = None, strict: bool = False, require_2k: bool = False,
                require_8k: bool = False, min_long_edge: int | None = None, fixed_gate: bool = False,
                webp_delivery: bool = False, defer_holistic: bool = False,
                require_owner_stamp: bool = False) -> dict:
    """Gate 1A in one call. status: pass | fail (a defect) | pending (evidence missing, not a defect)."""
    image = Path(image)
    if not image.is_file():
        raise ValueError(f"이미지 파일 없음: {image}")
    if not have_pixel_libs():
        raise ValueError("Gate 1A에는 Pillow/numpy가 필요합니다(시각 확장 패키지가 있는 python).")
    res = inspect_image(image, kind=kind, require_2k=require_2k, require_8k=require_8k,
                        min_long_edge=min_long_edge, fixed_gate=fixed_gate, webp_delivery=webp_delivery)
    errors, warnings, pending = list(res["errors"]), list(res["warnings"]), []
    if baseline is None:
        pending.append("Stage-0 기준선 없음: 같은 템플릿 6컷 --calibrate 결과나 보정된 프로필을 --relative-baseline으로.")
    else:
        rel = inspect_image_relative(image, baseline.get("baseline", baseline), kind=kind)
        res["relative"] = rel
        if rel["status"] == "pending_calibration":
            pending.extend(rel["errors"])
        else:
            errors.extend(rel["errors"])
            warnings.extend(rel["warnings"])
    if anatomy is None:
        pending.append("손·얼굴 박스 미측정: 1:1로 face_bbox·hand_bboxes를 재어 --anatomy-boxes로(손이 안 보이면 hand_bboxes: []).")
    else:
        res["anatomy"] = check_anatomy_boxes(anatomy, res["metrics"]["width"], res["metrics"]["height"])
        errors.extend(res["anatomy"]["errors"])
        warnings.extend(res["anatomy"]["warnings"])
    if not defer_holistic:
        rubric = judge_rubric()
        if holistic is None:
            res["holistic"] = {
                "status": "pending", **rubric,
                "manual_alternative": "소유자가 직접 1:1로 본 판정은 `misen scene record-owner-verdict`로 서명해 "
                                      "--holistic-verdict로 넘긴다. 에이전트가 쓴 판정은 owner_review로 멈춘다."}
            pending.append("전체 의미 판정 없음: 소유자 판정(record-owner-verdict)을 --holistic-verdict로.")
        else:
            res["holistic"] = check_holistic_verdict(
                holistic, image.stem, rubric, image_sha256=core_io.sha256_file(image),
                project_dir=image.parent, require_owner_stamp=require_owner_stamp,
            )
            errors.extend(res["holistic"]["errors"])
            if res["holistic"]["status"] == "owner_review":
                pending.append(f"holistic PASS 작성자 {res['holistic']['author']!r}: "
                               "소유자 서명 판정(misen scene record-owner-verdict)이 필요합니다(owner_review).")
    status = "fail" if errors or (strict and warnings) else "pending" if pending else "pass"
    ok = status != "fail" if defer_holistic else status == "pass"
    res.update(ok=ok, errors=errors, warnings=warnings,
               gate_1a={"status": status, "pending": pending, "needs_visual": warnings})
    return res


def _contract_anatomy(value) -> dict | None:
    """Anatomy boxes of a sealed contract: one object, or a list of objects merged into one."""
    if value is None or value == [] or value == {}:
        return None
    if isinstance(value, dict):
        return value
    if isinstance(value, list) and all(isinstance(v, dict) for v in value):
        merged: dict = {"hand_bboxes": []}
        for entry in value:
            merged["hand_bboxes"].extend(entry.get("hand_bboxes") or [])
            for key in ("face_bbox", "shoulder_width_px", "limb_lengths_px"):
                if entry.get(key) is not None:
                    merged.setdefault(key, entry[key])
        return merged
    raise ValueError("contract anatomy_boxes must be an object or a list of objects")


def plane1(path: Path, contract: dict) -> dict:
    """Deterministic visual sieve for ``misen submit``: Gate 1A on the frozen image.

    Pending evidence (no calibrated baseline, no measured boxes) is recorded in the report and never blocks;
    the blind judge owns the semantic verdict. ``ok`` is False only for a measured defect.
    """
    contract = contract or {}
    kind = contract.get("image_kind") or "any"
    kind = PLANE1_KINDS.get(kind, kind)
    try:
        if kind != "any" and kind not in RATIOS:
            raise ValueError(f"unsupported image_kind {contract.get('image_kind')!r}")
        profile = None
        if contract.get("template_id"):
            from misen import prompt_canon

            profile = prompt_canon.resolve_profile(contract["template_id"])
        report = run_gate_1a(Path(path), kind=kind, baseline=profile,
                             anatomy=_contract_anatomy(contract.get("anatomy_boxes")),
                             strict=bool(contract.get("strict_style")), webp_delivery=True, defer_holistic=True)
    except (*image_errors(), KeyError, TypeError) as exc:
        report = {"ok": False, "errors": [str(exc)], "warnings": [], "metrics": {},
                  "gate_1a": {"status": "fail", "pending": [], "needs_visual": []}}
    return {"ok": bool(report["ok"]), "kind": "visual", "report": report}


def _tile_starts(length: int, tile: int) -> list[int]:
    if tile >= length:
        return [0]
    step = max(1, int(tile * (1 - CALIPER_TILE_OVERLAP)))
    starts = list(range(0, length - tile, step))
    starts.append(length - tile)
    return sorted(set(starts))


def caliper_crops(path: Path, out_dir: Path) -> list[Path]:
    """Crops handed to the blind judge so it reads detail the full frame hides.

    ``mobile_360.png`` is the 360px-wide thumbnail, ``ui_right17.png`` the right-17% strip and
    ``tile_r<row>c<col>.png`` an overlapping 2x2 grid, all at native size with the long edge capped at 1568px.
    Output is deterministic for identical input bytes.
    """
    from PIL import Image

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    def save(image, name: str) -> None:
        if max(image.size) > CALIPER_LONG_EDGE_MAX:
            scale = CALIPER_LONG_EDGE_MAX / max(image.size)
            image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                                 Image.Resampling.LANCZOS)
        target = out_dir / name
        image.save(target, format="PNG")
        written.append(target)

    with Image.open(path) as source:
        rgb = source.convert("RGB")
    w, h = rgb.size
    save(rgb.resize((MOBILE_WIDTH_PX, max(1, round(h * MOBILE_WIDTH_PX / w))), Image.Resampling.LANCZOS), "mobile_360.png")
    save(rgb.crop((int(w * (1 - UI_SAFE_RIGHT_FRACTION)), 0, w, h)), "ui_right17.png")
    tile_w = min(w, math.ceil(w / 2 * (1 + CALIPER_TILE_OVERLAP)))
    tile_h = min(h, math.ceil(h / 2 * (1 + CALIPER_TILE_OVERLAP)))
    for row, y in enumerate(_tile_starts(h, tile_h)):
        for col, x in enumerate(_tile_starts(w, tile_w)):
            save(rgb.crop((x, y, x + tile_w, y + tile_h)), f"tile_r{row}c{col}.png")
    return written


def _load_json(path: Path | None):
    return json.loads(Path(path).read_text(encoding="utf-8-sig")) if path else None


def _lightbox_items(args, res: dict) -> list[dict]:
    if args.batch_dir:
        files = {p.stem: p for p in sorted(args.batch_dir.rglob("*"))
                 if p.suffix.lower() in IMAGE_SUFFIXES and "_sheet_" not in p.name}
        return [{"path": files[aid], "label": aid, "ok": row.get("ok"), "metrics": {
            k: row["metrics"][k] for k in ("tenengrad", "dark_clip_pct", "right17_edge") if k in row["metrics"]}}
            for aid, row in res.get("results", {}).items() if aid in files]
    pending = res.get("gate_1a", {}).get("status") == "pending"
    return [{"path": args.image, "label": args.image.name, "ok": None if pending else res.get("ok"),
             "metrics": {k: v for k, v in res.get("metrics", {}).items()
                         if k in ("width", "height", "tenengrad", "dark_clip_pct", "right17_edge")}}]


def _cmd_qa(args) -> int:
    try:
        if args.calibrate:
            res = {"ok": True, "warnings": [], "baseline": calibrate_stage0_distribution(args.calibrate)}
            grid_target = getattr(args, "grid_out", None) or (Path(args.out).parent / "lightbox_grid.jpg" if args.out else None)
            if grid_target and have_pixel_libs():
                res["lightbox_grid"] = str(build_coordinate_grid_overlay(args.calibrate[0], grid_target))
        else:
            holistic_data = _load_json(args.holistic_verdict)
            if args.gate_1a:
                if args.image is None or args.geometry_only:
                    raise ValueError("--gate-1a는 --image 한 장의 픽셀 검사다(배치는 컷마다 반복, --geometry-only 불가).")
                res = run_gate_1a(args.image, kind=args.kind, baseline=_load_json(args.relative_baseline),
                                  anatomy=_load_json(args.anatomy_boxes), holistic=holistic_data,
                                  strict=args.strict, require_2k=args.require_2k, require_8k=args.require_8k,
                                  min_long_edge=args.min_long_edge, fixed_gate=args.fixed_gate,
                                  require_owner_stamp=getattr(args, "require_owner_stamp", False))
                args.lightbox_out = args.lightbox_out or args.image.parent / "qa" / f"{args.image.stem}_gate_1a_360.html"
                grid_target = getattr(args, "grid_out", None) or args.lightbox_out.parent / "lightbox_grid.jpg"
                res["lightbox_grid"] = str(build_coordinate_grid_overlay(args.image, grid_target))
                if isinstance(holistic_data, dict) and res.get("holistic", {}).get("stamped") is True and holistic_data.get("verdict") in ("PASS", "REJECT"):
                    blks = [str(b.get("category")) for b in (holistic_data.get("blockers") or []) if isinstance(b, dict) and b.get("category")]
                    project_state.record_telemetry(
                        args.image.parent,
                        "scene_qa",
                        readonly=True,
                        beat_id=args.image.stem,
                        rel_path=args.image,
                        sha256_12=core_io.sha256_file(args.image)[:12],
                        ok=res["gate_1a"]["status"] == "pass",
                        template_id=getattr(args, "template_id", None) or holistic_data.get("template_id"),
                        pose_tag=normalize_pose_tag(getattr(args, "pose_tag", None) or holistic_data.get("pose_tag")),
                        verdict=str(holistic_data["verdict"]),
                        blockers=blks,
                    )
            elif args.batch_dir:
                if not args.plan:
                    raise ValueError("--batch-dir에는 --plan이 필요합니다.")
                res = inspect_batch(
                    args.batch_dir, _load_json(args.plan), require_2k=args.require_2k, require_8k=args.require_8k,
                    min_long_edge=args.min_long_edge, style_ref=args.style_ref, geometry_only=args.geometry_only,
                    strict=args.strict, max_mb=args.max_mb, sheet_out=args.sheet_out, fixed_gate=args.fixed_gate)
            else:
                res = inspect_image(
                    args.image, kind=args.kind, require_2k=args.require_2k, require_8k=args.require_8k,
                    min_long_edge=args.min_long_edge, style_ref=args.style_ref, geometry_only=args.geometry_only,
                    fixed_gate=args.fixed_gate)
                if args.relative_baseline:
                    baseline = _load_json(args.relative_baseline)
                    rel = inspect_image_relative(args.image, baseline.get("baseline", baseline))
                    res["relative"] = rel
                    res["ok"] = res["ok"] and rel["ok"]
                if getattr(args, "grid_out", None) and not args.geometry_only and have_pixel_libs():
                    res["lightbox_grid"] = str(build_coordinate_grid_overlay(args.image, args.grid_out))
            if args.lightbox_out:
                res["lightbox_html"] = str(build_local_360px_lightbox_html(
                    _lightbox_items(args, res), args.lightbox_out, embed=args.embed))
    except (ValueError, OSError, struct.error, KeyError, TypeError) as exc:
        res = {"ok": False, "errors": [str(exc)], "warnings": [], "exit": 2}
    if not res.get("ok") and "craft_remediation" not in res:
        g1a = res.get("gate_1a") or {}
        lead = "; ".join((res.get("errors") or g1a.get("pending") or ["visual QA defect"])[:2])
        res["craft_remediation"] = (
            f"Visual QA blocked ({lead}).\n"
            "Inspect `lightbox_grid.jpg` at 1:1 for `[x0,y0,x1,y1]` boxes, re-render/inpaint once or swap pose, and have the owner run `misen scene record-owner-verdict`."
        )
    text = json.dumps(res, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        core_io.atomic_write_text(args.out, text + "\n")
    if res.get("exit") == 2:
        return 2
    if res.get("gate_1a", {}).get("status") == "pending":
        return GATE_1A_EXIT_PENDING
    if not res["ok"] or (args.strict and res["warnings"]):
        return 1
    return 0


def _cmd_record_owner_verdict(args) -> int:
    try:
        blockers = json.loads(args.blockers_json) if args.blockers_json else []
        minors = json.loads(args.minors_json) if args.minors_json else []
        stamped = stamp_owner_verdict(
            args.image,
            verdict=args.verdict,
            summary=args.summary,
            cut_id=args.cut_id,
            blockers=blockers,
            minors=minors,
            project_dir=args.project,
        )
        if args.template_id:
            stamped["template_id"] = args.template_id
        if args.pose_tag:
            stamped["pose_tag"] = normalize_pose_tag(args.pose_tag)
        out_path = Path(args.out) if args.out else args.image.parent / "qa" / f"{args.image.stem}.holistic.json"
        core_io.atomic_write_json(out_path, stamped, sort_keys=False)
        report = {"ok": True, "out_path": str(out_path), "verdict": stamped}
        code = 0
    except PermissionError as exc:
        report, code = {"ok": False, "errors": [str(exc)]}, 1
    except (ValueError, OSError, TypeError) as exc:
        report, code = {"ok": False, "errors": [str(exc)]}, 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


def register(cli) -> None:
    group = cli.group("scene", "Scene art: prompts, template profiles, rights, compositing and visual QA")
    parser = group.add_parser(
        "qa", help="image gate: ratio, readability, UI safe zones, Gate 1A",
        description="Image gate. Exit 0 pass, 1 defect (or warnings with --strict), 2 input error, "
                    "3 Gate 1A evidence pending.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--image", type=Path)
    source.add_argument("--batch-dir", type=Path)
    source.add_argument("--calibrate", type=Path, nargs="+", help="Stage-0 approved cuts: compute the relative baseline")
    parser.add_argument("--relative-baseline", type=Path, help="template profile JSON or --calibrate result JSON")
    parser.add_argument("--lightbox-out", type=Path, help="360px mobile and 1:1 loupe HTML")
    parser.add_argument("--grid-out", type=Path, help="10x10 original-pixel coordinate grid JPEG (lightbox_grid.jpg)")
    parser.add_argument("--embed", action="store_true",
                        help="embed images as base64 data URIs in --lightbox-out HTML (default: file links)")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--max-mb", type=float, default=5.0)
    parser.add_argument("--sheet-out", type=Path)
    parser.add_argument("--kind", choices=[*RATIOS, "any"], default="cover")
    parser.add_argument("--require-2k", action="store_true")
    parser.add_argument("--require-8k", action="store_true")
    parser.add_argument("--min-long-edge", type=int, default=None)
    parser.add_argument("--style-ref", type=Path, default=None, help="anchor image for the CIELAB and edge-density check")
    parser.add_argument("--geometry-only", action="store_true")
    parser.add_argument("--fixed-gate", action="store_true",
                        help="fixed delivery dimensions, VP8L and absolute sharpness floors (one calibrated family)")
    parser.add_argument("--strict", action="store_true", help="warnings also fail (exit 1)")
    parser.add_argument("--gate-1a", dest="gate_1a", action="store_true",
                        help="every Gate 1A check in one call: ratio, relative Z-score, flat noise, safe zones, anatomy boxes, lightbox")
    parser.add_argument("--anatomy-boxes", type=Path,
                        help="Gate 1A: {face_bbox, hand_bboxes, shoulder_width_px?, limb_lengths_px?} JSON")
    parser.add_argument("--holistic-verdict", type=Path,
                        help="Gate 1A: owner-stamped verdict JSON from record-owner-verdict")
    parser.add_argument("--require-owner-stamp", action="store_true",
                        help="require cryptographic owner_stamp even outside initialized .misen.json projects")
    parser.add_argument("--template-id", help="optional template id recorded in QA telemetry")
    parser.add_argument("--pose-tag", help="optional pose tag recorded in QA telemetry")
    parser.add_argument("--out", help="also write the JSON report to this file")
    parser.set_defaults(func=_cmd_qa, visual=True)

    owner_cmd = group.add_parser(
        "record-owner-verdict",
        help="owner-only: stamp a cryptographic HMAC holistic verdict bound to an inspected image",
        description="Owner-only command: write a signed *.holistic.json bound to the image SHA-256.",
    )
    owner_cmd.add_argument("--image", type=Path, required=True, help="inspected image path")
    owner_cmd.add_argument("--verdict", required=True, choices=("PASS", "REJECT", "pass", "reject"))
    owner_cmd.add_argument("--summary", required=True, help="owner's inspection summary")
    owner_cmd.add_argument("--cut-id", help="cut id (default: image stem)")
    owner_cmd.add_argument("--blockers-json", help="JSON array of {category, location, detail} blockers")
    owner_cmd.add_argument("--minors-json", help="JSON array of minor notes")
    owner_cmd.add_argument("--project", type=Path, help="project directory (default: detected from --image)")
    owner_cmd.add_argument("--template-id", help="optional template id for defect memory")
    owner_cmd.add_argument("--pose-tag", help="optional pose tag for defect memory")
    owner_cmd.add_argument("--out", help="output *.holistic.json path (default: <image_dir>/qa/<stem>.holistic.json)")
    owner_cmd.set_defaults(func=_cmd_record_owner_verdict, visual=False)
