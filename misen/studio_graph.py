"""Scene studio: ComfyUI graph guards, batch rendering, plate compositing, WebP delivery and typesetting.

Production renders decode with VAE Decode + Lanczos 2K. The PixelDecoder x2 head is only attached for Stage-0
calibration runs (``allow_candidates``); the guard replaces it everywhere else.
"""
from __future__ import annotations

import asyncio
import copy
import io
import json
import math
import ntpath
import os
import re
import sys
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit

from misen import core_io
from misen.prompt_canon import resolve_profile, template_in_profile, template_short_id

MATCHED_TIERS = {"Pure_10s": "Master_2K_Pure", "Flash_4s": "Master_2K_Fast"}
AGE_GATED = {"safe_alluring", "adult_private"}
TWO_SHOTS = {"two_shot", "two_shot_masked"}
STATES = {"pending", "draft_selected", "qa_pass", "final_ok"}
ASPECTS = {"cover": "2:3", "ending": "2:3", "banner": "16:9"}
KINDS = ("cover", "card", "ending", "cut", "banner")
SAFETY_LABELS = {
    "safe_clothed": "safe_clothed (세이프티 본편 · 완전 착의)",
    "safe_alluring": "safe_alluring (남성향 과감의상 · 심의통과)",
    "suggestive_opaque": "suggestive_opaque (아슬한 룩 · 불투명 고정)",
    "adult_private": "adult_private (성인 비공개 · 표현 자유)",
}
MAX_WEBP_BYTES = 4_850_000
WEBP_FALLBACK_QUALITIES = (95, 92, 90, 88)
PRODUCTION_DECODE = "vae_lanczos_2k"
BAND_FEATHER_PX, BAND_INSET_PX, BAND_EDGE_PX = 32, 12, 8
REGISTRY_RELATIVE = ("custom_nodes", "ComfyUI-CrackStudio", "templates_registry.json")
_windows_reserved = getattr(ntpath, "isreserved", lambda name: PureWindowsPath(name).is_reserved())


class ComfyUnavailable(RuntimeError):
    """The selected ComfyUI endpoint cannot serve studio requests."""


class RenderFailed(RuntimeError):
    """ComfyUI rejected a graph, or an asset needs further work."""


class GraphConflictError(ValueError):
    """An Anima custom-node combination violates one of the seven conflict guards (strict mode)."""


class PlateSignatureError(ValueError):
    """pass1_color_plate.png does not match its stage_plate_manifest.json signature."""


def _load_rig():
    from misen.rig import load_rig

    return load_rig()


def resolve_comfy_root(flag: Path | str | None = None) -> Path | None:
    """ComfyUI instance folder: ``--comfy-root``, then ``$COMFY_ROOT``, then ``comfy.instance_root`` in the rig."""
    value = flag or os.environ.get("COMFY_ROOT") or _load_rig().get("comfy.instance_root")
    return Path(value) if value else None


def models_roots(flag: Path | str | None = None) -> list[Path]:
    """Model folders searched for weights, most specific first."""
    if flag:
        return [Path(flag)]
    roots: list[Path] = []
    if os.environ.get("COMFY_ROOT"):
        roots.append(Path(os.environ["COMFY_ROOT"]) / "models")
    rig = _load_rig()
    for key in ("comfy.models_root", "comfy.instance_models_root"):
        if rig.get(key):
            roots.append(Path(rig.get(key)))
    return roots


def comfy_api_url(flag: str | None = None) -> str:
    return flag or _load_rig().get("comfy.api_url") or "http://127.0.0.1:8188"


def _lint():
    from misen import prompt_canon

    if not hasattr(prompt_canon, "lint_prompt"):
        raise ValueError("misen.prompt_canon.lint_prompt is required to build studio graphs")
    return prompt_canon


def _label(options, key: str) -> str:
    if key in options:
        return key
    prefix = key.casefold()
    matches = [label for label in options if label.casefold() == prefix
               or any(label.casefold().startswith(prefix + sep) for sep in (" ", "_"))]
    if len(matches) == 1:
        return matches[0]
    if key:
        try:
            profile = resolve_profile(key)
        except ValueError:
            profile = None
        if isinstance(profile, dict):
            reg_matches = [
                label for rk in (profile.get("registry_template_keys") or [])
                for label in options
                if label == rk or label.casefold().startswith(rk.casefold() + " ")
            ]
            if len(reg_matches) == 1:
                return reg_matches[0]
    raise ValueError(f"CrackStudio 옵션을 하나로 고를 수 없습니다: {key!r}")


def _tier_inputs(asset: dict, registry: dict | None = None, *, draft: bool = False) -> tuple[str, str, float]:
    sensitive = asset.get("kind") in {"cover", "ending"} or asset.get("safety") in AGE_GATED
    requested_final = asset.get("final_tier", asset.get("speed_tier", asset.get("tier_name")))
    inverse = {final: initial for initial, final in MATCHED_TIERS.items()}
    if requested_final not in (None, *inverse):
        raise ValueError("최종 티어는 Master_2K_Pure 또는 Master_2K_Fast여야 합니다.")
    initial = asset.get("draft_tier", inverse.get(requested_final, "Pure_10s"))
    final = requested_final or MATCHED_TIERS.get(initial)
    if initial not in MATCHED_TIERS or final != MATCHED_TIERS[initial]:
        raise ValueError("시안·최종 UNet 티어 조합 불일치.")
    cfg = asset.get("cfg_override", asset.get("cfg", 3.8 if initial == "Pure_10s" else 0.0))
    if type(cfg) not in (int, float) or not math.isfinite(cfg) or not 0 <= cfg <= 12:
        raise ValueError("cfg_override는 0~12 수치여야 합니다.")
    if initial == "Pure_10s" and not 3.8 <= cfg <= 4.0:
        raise ValueError("Pure 티어는 CFG 3.8~4.0이 필요합니다.")
    if sensitive and initial != "Pure_10s":
        raise ValueError("표지·엔딩·성인 외형 검수 컷에 Turbo 티어를 쓸 수 없습니다.")
    template = asset.get("template")
    if not template:
        raise ValueError(f"{asset.get('asset_id')}: template이 필요합니다(에셋 또는 계획의 template).")
    speed = initial if draft else final
    if registry is not None:
        template = _label(registry["templates"], template)
        speed = _label(registry["speed_tiers"], speed)
        style = registry["templates"][template]
        switch = style.get("prefer_tier_if_flash") if initial == "Flash_4s" else None
        if switch and not registry["speed_tiers"][switch].get("turbo"):
            raise ValueError("템플릿이 Flash 시안에서 Pure로 자동 전환되어 UNet이 불일치합니다.")
        if sensitive and style.get("override_mode") == "2k_pixel_turbo":
            raise ValueError("민감 컷에는 두 번째 패스가 CFG 1.0인 템플릿을 사용할 수 없습니다.")
    return template, speed, float(cfg)


def _join(*parts: str) -> str:
    return ", ".join(part.strip(" ,") for part in parts if part.strip(" ,"))


def _unoccupied(asset: dict) -> bool:
    return asset.get("tier") == 4 and asset.get("composition", "") in {"", "empty_location", "location", "prop", "empty"}


def _prompt_slots(asset: dict, kind: str) -> tuple[str, str, str, bool, str | None]:
    safety = asset.get("safety", "safe_clothed")
    compos = asset.get("composition", "")
    unoccupied = _unoccupied(asset)
    male = asset.get("gender") == "male"
    bypass = bool(asset.get("bypass_composer") or male or compos in TWO_SHOTS or unoccupied)
    character = asset.get("character", asset.get("base_prompt", ""))
    extra = asset.get("positive_text", "")
    if male:
        character = re.sub(r"\badult woman\b", "", character, flags=re.I)
        extra = re.sub(r"\badult woman\b", "", extra, flags=re.I)
    background = asset.get("bg", asset.get("background", ""))
    negative = asset.get("negative_text", "")
    lint = _lint()
    state = asset.get("state", asset.get("situation", ""))
    state_prompt = lint.SAFE_STATE_PROMPT_MAP.get(state, "")
    combined = _join(character, extra)
    if not combined and not background:
        raise ValueError("컷의 인물/장면 묘사 또는 배경 묘사가 필요합니다.")
    if unoccupied and safety in AGE_GATED:
        raise ValueError("무인 컷에 성인 외형 검수 프리셋을 쓸 수 없습니다.")
    result = lint.lint_prompt(
        safety=safety, character=combined or ("unoccupied scene" if unoccupied else ""),
        costume=asset.get("costume", ""), bg=background or "contextual scenery", pose=asset.get("pose", ""),
        extra=asset.get("expression", ""), kind=kind if kind in {"cover", "ending"} else "cut",
        state=state, strict_adult_gate=True,
    )
    if not result["ok"]:
        raise ValueError("; ".join(result["errors"]))
    if compos in TWO_SHOTS:
        negative = re.sub(r"\bextra people\b", "", negative, flags=re.I)
    if male:
        negative = re.sub(r"\badult woman\b", "", negative, flags=re.I)
    required = lint.REQUIRED_NEGATIVES if safety in AGE_GATED else None
    return combined, _join(negative, required or ""), state_prompt, bypass, required


def _add(graph: dict, key: str, node: str, **inputs) -> list:
    graph[key] = {"class_type": node, "inputs": inputs}
    return [key, 0]


def pipeline_mode(asset: dict) -> str:
    """Which recipe mode a cut renders with: ``empty`` (no people), ``duo`` (two-shot) or ``solo``."""
    if _unoccupied(asset):
        return "empty"
    return "duo" if asset.get("composition") in TWO_SHOTS else "solo"


def pipeline_recipe(asset: dict) -> dict:
    """The ``pipelines`` recipe of the template profile that the asset's ``pipeline`` field names."""
    name, template = asset["pipeline"], asset.get("template")
    profile = resolve_profile(template)
    recipe = profile.get("pipelines", {}).get(name)
    if not isinstance(recipe, dict) or template_in_profile(profile, template) not in recipe.get("template_ids", []):
        raise ValueError(f"{asset.get('asset_id')}: 템플릿 {template}의 프로필에 pipeline {name!r}이 없습니다.")
    return recipe


def _pipeline_sizes(recipe: dict, asset: dict) -> list:
    aspect = str(asset.get("aspect", ASPECTS.get(asset.get("kind", "cut"), "3:2"))).split(" ", 1)[0]
    if asset.get("kind") == "cover" and aspect != "2:3":
        raise ValueError("표지는 2:3 구도가 필요합니다.")
    sizes = recipe["sizes"].get(aspect)
    if not sizes:
        raise ValueError(f"{asset.get('asset_id')}: pipeline이 화면비 {aspect}를 지원하지 않습니다.")
    return sizes


def band_mask_png(width: int, height: int, band) -> bytes:
    """One person's region of a two-shot: a white vertical band (fractions of the width) on black, feathered."""
    from PIL import Image, ImageDraw, ImageFilter

    left, right = int(band[0] * width), int(band[1] * width)
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rectangle([left + (BAND_INSET_PX if left > 0 else 0), BAND_EDGE_PX,
                                    right - (BAND_INSET_PX if right < width else 0), height - BAND_EDGE_PX], fill=255)
    out = io.BytesIO()
    mask.filter(ImageFilter.GaussianBlur(BAND_FEATHER_PX)).convert("RGB").save(out, "PNG")
    return out.getvalue()


def pipeline_band_masks(asset: dict) -> list[bytes]:
    """Region mask PNGs a pipeline two-shot needs (left person first); empty for every other cut."""
    if not asset.get("pipeline") or pipeline_mode(asset) != "duo":
        return []
    recipe = pipeline_recipe(asset)
    duo_cfg = recipe["modes"]["duo"]
    if duo_cfg.get("region_mode", "set_mask") == "set_area":
        return []
    _, (width, height), _ = _pipeline_sizes(recipe, asset)
    return [band_mask_png(width, height, band) for band in duo_cfg["bands"]]


def build_pipeline_graph(asset: dict, registry: dict, *, band_masks=()) -> dict:
    """Two-pass graph from a profile ``pipelines`` recipe: compose small, upscale the latent, refine, then
    upscale the pixels. Supports SnapRef or ``style_ref_mode='none'`` (unmerged base UNET + LoRA stack) and
    ``set_mask`` or two-pass scaled ``set_area`` regional conditioning for two-shots."""
    kind, mode, recipe = asset.get("kind", "cut"), pipeline_mode(asset), pipeline_recipe(asset)
    profile = resolve_profile(asset.get("template"))
    aid = asset.get("asset_id")
    try:
        stage1, stage2 = recipe["modes"][mode]["stage1"], recipe["modes"][mode]["stage2"]
        (w1, h1), (wm, hm), (w2, h2) = _pipeline_sizes(recipe, asset)
        safety = asset.get("safety", "safe_clothed")
        if safety == "adult_private" and (stage1["cfg"] <= 1.0 or stage2["cfg"] <= 1.0):
            raise ValueError(f"{aid}: adult_private 프리셋은 CFG 1.0 패스가 있는 pipeline으로 그릴 수 없습니다.")
        if safety == "safe_alluring" and not (
            stage1["cfg"] >= 3.8 and (stage2["cfg"] >= 1.5 or stage2["denoise"] <= 0.42)
        ):
            raise ValueError(
                f"{aid}: safe_alluring 프리셋은 1단계 CFG 3.8 이상이고 "
                "2단계 CFG 1.5 이상 또는 denoise 0.42 이하일 때만 허용됩니다."
            )
        if kind in {"cover", "ending"} and stage1["cfg"] < 3.8:
            raise ValueError(f"{aid}: 표지·엔딩은 1단계가 CFG 3.8 이상인 1인 구도로만 그립니다.")
        if asset.get("anchors"):
            raise ValueError(f"{aid}: pipeline 컷은 인물 참조(anchors)를 쓰지 않습니다.")
        template, _, _ = _tier_inputs(asset, registry)
        style = registry["templates"][template]
        style_ref_mode = recipe.get("style_ref_mode", "snapref")
        if style_ref_mode not in {"snapref", "none"}:
            raise ValueError(f"{aid}: 지원하지 않는 style_ref_mode입니다: {style_ref_mode!r}")
        duo_cfg = recipe["modes"].get("duo", {})
        duo_mode = duo_cfg.get("region_mode", "set_mask")
        if duo_mode not in {"set_mask", "set_area"}:
            raise ValueError(f"{aid}: 지원하지 않는 duo region_mode입니다: {duo_mode!r}")
        combined, negative, state, _, _ = _prompt_slots(asset, kind)
        head = _join(style.get("trig", ""), recipe.get("quality_tags", ""))
        tag = recipe.get("safety_tag", "")
        guard = "" if mode == "empty" else tag if mode == "duo" or asset.get("gender") == "male" \
            else _join(tag, recipe.get("wear_guard", ""))
        base_negative = recipe["negative_solo" if mode == "solo" else "negative_multi"]
        graph: dict = {}
        clip = _add(graph, "clip", "CLIPLoader", clip_name=registry["default_clip"], type=registry["default_clip_type"])
        vae = _add(graph, "vae", "VAELoader", vae_name=registry["default_vae"])

        def _lora_entries() -> list[tuple[str, float]]:
            if "lora_stack" in recipe:
                raw = recipe["lora_stack"]
            elif style.get("loras"):
                raw = style["loras"]
            else:
                short = template_in_profile(profile, template)
                raw = [
                    item for item in profile.get("style_loras", [])
                    if not item.get("templates") or short in item.get("templates", [])
                ]
            entries: list[tuple[str, float]] = []
            for item in raw:
                if isinstance(item, dict):
                    entries.append((item["name"], float(item.get("weight", 1.0))))
                elif isinstance(item, (list, tuple)) and len(item) == 2:
                    entries.append((str(item[0]), float(item[1])))
                else:
                    raise ValueError(f"{aid}: 잘못된 lora_stack 항목입니다: {item!r}")
            return entries

        def model(which: str, weight: float | None) -> list:
            merged_key = which + "_unet_merged"
            if which + "_unet" not in graph:
                if merged_key in style:
                    unet_name = style[merged_key]
                    chain_base = _add(graph, which + "_unet", "UNETLoader", unet_name=unet_name,
                                      weight_dtype=style.get("weight_dtype", "fp8_e4m3fn"))
                else:
                    unet_name = style.get("unet") or style.get("base_checkpoint") or profile.get("base_checkpoint")
                    if not unet_name:
                        raise KeyError(merged_key)
                    chain_base = _add(graph, which + "_unet", "UNETLoader", unet_name=unet_name,
                                      weight_dtype=style.get("weight_dtype", "fp8_e4m3fn"))
                    for idx, (lora_name, lora_weight) in enumerate(_lora_entries()):
                        chain_base = _add(graph, f"{which}_lora{idx}", "LoraLoaderModelOnly",
                                          model=chain_base, lora_name=lora_name, strength_model=lora_weight)
            base_link = [which + "_unet", 0]
            if merged_key not in style:
                count = len(_lora_entries())
                if count > 0:
                    base_link = [f"{which}_lora{count - 1}", 0]
            detailer_lora = recipe.get("detailer_lora")
            if detailer_lora and weight is not None:
                key = f"{which}_model{round(weight * 100)}"
                if key not in graph:
                    _add(graph, key, "LoraLoaderModelOnly", model=base_link,
                         lora_name=detailer_lora, strength_model=weight)
                return [key, 0]
            return base_link

        stage1_unet = stage1.get("unet", "pure")
        stage2_unet = stage2.get("unet", "flash")
        if style_ref_mode == "snapref":
            refs = None
            for index, ref in enumerate(style.get("refs", [])):
                loaded = _add(graph, f"ref{index}", "LoadImage", image=ref)
                refs = _add(graph, f"ref_batch{index}", "ImageBatch", image1=refs, image2=loaded) if refs else loaded
            if refs is None:
                raise ValueError(f"{aid}: 템플릿에 화풍 참조(refs)가 없습니다.")
            composer = _add(graph, "snap", "SnapRef", model=model(stage1_unet, stage1.get("detailer")),
                            clip=clip, vae=vae, image=refs, adapter=registry["default_snapref_adapter"],
                            mode="style", ref_in_uncond=False, ref_megapixels=stage1["ref_megapixels"],
                            strength=0.0, ref_caption="", ref_guidance_on=False, use_batch=True,
                            multi_layout="stitch", weight_1=1.0, weight_2=1.0, weight_3=1.0, fidelity=1.0)
        else:
            composer = model(stage1_unet, stage1.get("detailer"))
        positive = _add(graph, "positive", "CLIPTextEncode", clip=clip, text=_join(
            head, guard, combined, *(asset.get(key, "") for key in ("costume", "pose", "expression")),
            asset.get("bg", asset.get("background", "")), state))
        positive_s1 = positive
        positive_s2 = positive
        negative = _add(graph, "negative", "CLIPTextEncode", clip=clip,
                        text=_join(base_negative.replace("{neg_style}", style.get("neg_style", "")), negative))
        if mode == "duo":
            regions = asset.get("regions")
            if not isinstance(regions, list) or len(regions) != 2 or not all(isinstance(r, str) and r.strip() for r in regions):
                raise ValueError(f"{aid}: pipeline 2인 컷에는 regions(왼쪽·오른쪽 인물 묘사 두 개)가 필요합니다.")
            lint = _lint()
            for text in regions:
                findings = lint.lint_prompt(safety=safety, character=text, costume="",
                                            bg="contextual scenery", kind="cut", strict_adult_gate=True)
                if not findings["ok"]:
                    raise ValueError("; ".join(findings["errors"]))
            if duo_mode == "set_mask":
                if len(band_masks) != 2:
                    raise ValueError(f"{aid}: 2인 컷의 영역 마스크 두 장이 필요합니다.")
                for index, (text, mask) in enumerate(zip(regions, band_masks)):
                    area = _add(graph, f"band_mask{index}", "ImageToMask", channel="red",
                                image=_add(graph, f"band{index}", "LoadImage", image=mask))
                    region = _add(graph, f"region{index}", "CLIPTextEncode", clip=clip, text=_join(head, text))
                    region = _add(graph, f"region_area{index}", "ConditioningSetMask", conditioning=region, mask=area,
                                  strength=duo_cfg["region_strength"], set_cond_area="default")
                    positive = _add(graph, f"region_join{index}", "ConditioningCombine", conditioning_1=positive,
                                    conditioning_2=region)
                positive_s1 = positive
                positive_s2 = positive
            else:
                area_strength = float(duo_cfg.get("region_strength", 0.82))
                region_nodes = [
                    _add(graph, f"region{index}", "CLIPTextEncode", clip=clip, text=_join(head, text))
                    for index, text in enumerate(regions)
                ]
                s1_boxes = ((0, 0, w1 // 2, h1), (w1 // 2, 0, w1 - w1 // 2, h1))
                s2_boxes = ((0, 0, wm // 2, hm), (wm // 2, 0, wm - wm // 2, hm))
                for index, (x, y, rw, rh) in enumerate(s1_boxes):
                    area = _add(graph, f"region_area_s1_{index}", "ConditioningSetArea",
                                conditioning=region_nodes[index], width=rw, height=rh, x=x, y=y,
                                strength=area_strength)
                    positive_s1 = _add(graph, f"region_join_s1_{index}", "ConditioningCombine",
                                       conditioning_1=positive_s1, conditioning_2=area)
                for index, (x, y, rw, rh) in enumerate(s2_boxes):
                    area = _add(graph, f"region_area_s2_{index}", "ConditioningSetArea",
                                conditioning=region_nodes[index], width=rw, height=rh, x=x, y=y,
                                strength=area_strength)
                    positive_s2 = _add(graph, f"region_join_s2_{index}", "ConditioningCombine",
                                       conditioning_1=positive_s2, conditioning_2=area)
        seed = asset.get("seed", 42)
        stage2_seed = (seed + int(stage2.get("seed_offset", 0))) % 2**64
        latent = _add(graph, "latent", "EmptyLatentImage", width=w1, height=h1, batch_size=1)
        latent = _add(graph, "compose", "KSampler", model=composer, positive=positive_s1, negative=negative,
                      latent_image=latent, seed=seed, steps=stage1["steps"], cfg=stage1["cfg"],
                      sampler_name=stage1["sampler_name"], scheduler=stage1["scheduler"], denoise=1.0)
        latent = _add(graph, "latent_up", "LatentUpscale", samples=latent, upscale_method="bislerp", width=wm,
                      height=hm, crop="disabled")
        latent = _add(graph, "refine", "KSampler", model=model(stage2_unet, stage2.get("detailer")),
                      positive=positive_s2, negative=negative, latent_image=latent, seed=stage2_seed,
                      steps=stage2["steps"], cfg=stage2["cfg"], sampler_name=stage2["sampler_name"],
                      scheduler=stage2["scheduler"], denoise=stage2["denoise"])
        image = _add(graph, "decode", "VAEDecodeTiled", samples=latent, vae=vae, tile_size=512, overlap=64,
                     temporal_size=64, temporal_overlap=8)
        image = _add(graph, "upscale", "ImageUpscaleWithModel", image=image, upscale_model=_add(
            graph, "upscale_model", "UpscaleModelLoader", model_name=recipe["upscale_model"]))
        image = _add(graph, "final_size", "ImageScale", image=image, upscale_method="lanczos", width=w2, height=h2,
                     crop="disabled")
    except KeyError as exc:
        raise ValueError(f"{aid}: pipeline {asset['pipeline']!r} 레시피 또는 레지스트리에 {exc} 항목이 없습니다.") from exc
    if kind == "ending":
        image = _add(graph, "ending_size", "ImageScale", image=image, upscale_method="lanczos",
                     width=1005, height=1490, crop="center")
    _add(graph, "save", "SaveImage", images=image, filename_prefix="crack_batch/" + asset["asset_id"])
    return graph


def build_comfy_graph(asset: dict, *, registry: dict | None = None, uploaded_anchors=(), draft: bool = False,
                      band_masks=()) -> dict:
    """Build a CrackStyleEngine prompt graph. Registry options expand to their exact server labels.

    A cut with a ``pipeline`` field is drawn by that profile recipe instead (``build_pipeline_graph``)."""
    if asset.get("pipeline"):
        if registry is None:
            raise ValueError(f"{asset.get('asset_id')}: pipeline 컷에는 엔진 레지스트리가 필요합니다.")
        return build_pipeline_graph(asset, registry, band_masks=band_masks)
    kind = asset.get("kind", "cut")
    template, speed, cfg = _tier_inputs(asset, registry, draft=draft)
    aspect = asset.get("aspect", ASPECTS.get(kind, "3:2"))
    if registry is not None:
        aspect = _label(registry["aspect_ratios"], aspect)
    if kind == "cover" and not aspect.startswith("2:3"):
        raise ValueError("표지는 2:3 구도가 필요합니다.")
    character, negative, state, bypass, _ = _prompt_slots(asset, kind)
    graph: dict = {}
    safety = asset.get("safety", "safe_clothed")
    costume, pose, expression = (asset.get(key, "") for key in ("costume", "pose", "expression"))
    background = asset.get("bg", asset.get("background", ""))
    if bypass:
        fully_clothed = "thick opaque lined garment, intact clothing" if character and safety != "adult_private" else ""
        if _unoccupied(asset):
            fully_clothed = ""
        positive = _join(character, costume, pose, expression, background, state, fully_clothed)
        if asset.get("gender") == "male":
            positive = _join(*re.split(r"\badult woman\b", positive, flags=re.I))
        safety_guard = ("transparent fabric, exposed body, blood, gore, school uniform"
                        if safety != "adult_private" else "")
        negative = _join(negative, "worst quality, blurry, watermark, text, bad hands",
                         "child, loli, underage, teen", safety_guard)
    else:
        positive = _add(graph, "composer", "CrackPromptComposer", rating_and_safety=SAFETY_LABELS[safety],
                        character_desc=character, costume=costume, pose_preset="직접 입력 (Custom)",
                        pose_custom=pose, expression=expression, background_lighting=background,
                        extra_positive=state, extra_negative=negative)
        negative = ["composer", 1]
    inputs = {"style_template": template, "speed_tier": speed, "aspect_ratio": aspect,
              "positive_text": positive, "negative_text": negative, "seed": asset.get("seed", 42),
              "batch_size": 1, "use_torch_compile": asset.get("use_torch_compile", True),
              "style_strength": 1.0, "character_strength": 1.0, "fidelity": 1.0,
              "steps_override": 0, "cfg_override": cfg}
    anchors = uploaded_anchors if asset.get("composition") not in TWO_SHOTS else uploaded_anchors[:1]
    if asset.get("composition") == "two_shot_masked":
        anchors = ()
    for index, filename in enumerate(anchors):
        loaded = _add(graph, f"anchor{index}", "LoadImage", image=filename)
        prev = inputs.get("character_ref")
        inputs["character_ref"] = _add(graph, f"ref_batch{index}", "ImageBatch", image1=prev, image2=loaded) if prev else loaded
    image = _add(graph, "style", "CrackStyleEngine", **inputs)
    if kind == "ending":
        image = _add(graph, "ending_size", "ImageScale", image=image, upscale_method="lanczos",
                     width=1005, height=1490, crop="center")
    _add(graph, "save", "SaveImage", images=image, filename_prefix="crack_batch/" + asset["asset_id"])
    return graph


def sort_batch_queue(assets: list[dict], phase: str | None = None) -> list[dict]:
    selected = [asset for asset in assets if phase is None or asset.get("phase", "gate_a") == phase]
    return sorted(selected, key=lambda a: (a.get("phase", "gate_a") != "gate_a", a.get("kind") != "cover",
                                           str(a.get("template", "")), str(a.get("final_tier", "")),
                                           str(a.get("aspect", "")), a["asset_id"]))


def checkpoint_key(spec_hash: str, asset_id: str, template: str, aspect: str, seed: int,
                   anchor_hash: str, safety: str) -> str:
    key_parts = (spec_hash, asset_id, template, aspect, seed, anchor_hash, safety)
    return core_io.sha256_bytes(json.dumps(key_parts, separators=(",", ":"), ensure_ascii=False).encode())


def build_face_inpaint_graph(asset: dict, registry: dict, *, previous: str, mask: str,
                             anchor: str, face_prompt: str, pass_number: int) -> dict:
    """Refine one masked face with its own SnapRef, preserving pixels outside the mask."""
    pure_asset = {**asset, "draft_tier": "Pure_10s", "final_tier": "Master_2K_Pure", "cfg_override": 3.8}
    template, _, cfg = _tier_inputs(pure_asset, registry)
    style = registry["templates"][template]
    if style.get("backend") != "anima":
        raise ValueError("얼굴 인페인트는 Anima/SnapRef 템플릿이 필요합니다.")
    graph: dict = {}
    model = _add(graph, "model", "UNETLoader", unet_name=style.get("pure_unet_merged") or style["unet"],
                 weight_dtype=style.get("weight_dtype", "fp8_e4m3fn"))
    if not style.get("pure_unet_merged"):
        for index, (name, weight) in enumerate(style.get("loras", [])):
            model = _add(graph, f"lora{index}", "LoraLoaderModelOnly", model=model, lora_name=name,
                         strength_model=weight)
    clip = _add(graph, "clip", "CLIPLoader", clip_name=registry["default_clip"], type=registry["default_clip_type"])
    vae = _add(graph, "vae", "VAELoader", vae_name=registry["default_vae"])
    reference = _add(graph, "anchor", "LoadImage", image=anchor)
    model = _add(graph, "snap", "SnapRefMixSockets", model=model, clip=clip, vae=vae,
                 adapter=registry["default_snapref_adapter"], character_mode="Character", character=reference,
                 character_strength=1.0, style_strength=0.0, fidelity=1.0)
    original = _add(graph, "original", "LoadImage", image=previous)
    mask_link = _add(graph, "mask", "LoadImageMask", image=mask, channel="red")
    encoded = _add(graph, "encode", "VAEEncode", pixels=original, vae=vae)
    latent = _add(graph, "noise_mask", "SetLatentNoiseMask", samples=encoded, mask=mask_link)
    _, negative, _, _, _ = _prompt_slots(pure_asset, asset.get("kind", "cut"))
    findings = _lint().lint_prompt(safety=asset.get("safety", "safe_clothed"), character=face_prompt,
                                   costume="", bg="contextual scenery", kind=asset.get("kind", "cut"),
                                   strict_adult_gate=True)
    if not findings["ok"]:
        raise ValueError("; ".join(findings["errors"]))
    positive = _add(graph, "positive", "CLIPTextEncode", clip=clip,
                    text=_join(style.get("trig", ""), face_prompt))
    negative = _add(graph, "negative", "CLIPTextEncode", clip=clip,
                    text=_join(negative, style.get("neg_style", "")))
    samples = _add(graph, "sample", "KSampler", model=model, positive=positive, negative=negative,
                   latent_image=latent, seed=(asset.get("seed", 42) + pass_number) % 2**64,
                   steps=12, cfg=cfg, sampler_name="euler", scheduler="simple", denoise=0.48)
    decoded = _add(graph, "decoded", "VAEDecode", samples=samples, vae=vae)
    result = _add(graph, "composite", "ImageCompositeMasked", destination=original, source=decoded,
                  x=0, y=0, resize_source=False, mask=mask_link)
    _add(graph, "save", "SaveImage", images=result,
         filename_prefix=f"crack_batch/{asset['asset_id']}_face{pass_number}")
    return graph


CLASS_COMPONENT = {
    "UNETLoader": "model", "CheckpointLoaderSimple": "model",
    "LoraLoaderModelOnly": "template_lora", "LoraLoader": "template_lora",
    "AnimaRefAdapter": "ref_adapter", "AnimaRefGuider": "ref_adapter",
    "SnapRef": "snap_ref", "SnapRefMixSockets": "snap_ref", "SnapRefSimple": "snap_ref",
    "AnimaNormalizedAttentionGuidance": "nag", "AnimaModGuidance": "mod_guidance",
    "AnimaLLLiteApply": "anima_lllite", "AnimaPixelHeadTap": "pixel_head_tap", "AnimaPixelDecode": "pixel_decode",
    "DiTSpectrumPatch": "spectrum", "SpectrumKSampler": "spectrum", "SpectrumKSamplerAdvanced": "spectrum",
    "SpectrumKSamplerModGuidance": "spectrum", "SpectrumSEAKSamplerModGuidance": "spectrum",
    "SpectrumSPDKSampler": "spectrum", "SpectrumSPDLoRAKSampler": "spectrum", "EasyCache": "easycache",
    "ConditioningSetArea": "area", "ConditioningSetAreaPercentage": "area", "ConditioningSetMask": "area",
}
CHAIN_RANK = {"model": 0, "template_lora": 1, "ref_adapter": 2, "snap_ref": 2, "anima_lllite": 3,
              "pixel_head_tap": 4, "spectrum": 5, "pixel_decode": 6}
MODEL_PASSTHROUGH = {"LoraLoaderModelOnly", "AnimaRefAdapter", "SnapRef", "SnapRefMixSockets", "SnapRefSimple",
                     "AnimaNormalizedAttentionGuidance", "AnimaModGuidance", "AnimaLLLiteApply", "AnimaPixelHeadTap",
                     "DiTSpectrumPatch", "EasyCache"}
CAPABILITY_FOR = {
    "nag": ("anima_nag",), "ref_adapter": ("ref_adapter_v2",), "snap_ref": ("snap_ref_stitch_2p", "ref_adapter_v2"),
    "mod_guidance": ("anima_mod_guidance",), "anima_lllite": ("anima_lllite_depth_lineart",),
    "spectrum": ("spectrum_ksampler",),
}
PIXEL_DECODER_CAPABILITIES = ("pixel_decoder_x2", "pixel_decoder_x2_candidate")
SPECTRUM_SMC_INPUTS = ("adaptive_smc_alpha", "smc_cfg_scale")
LLLITE_3DPOSE = "anima_3dpose_outline_7000.safetensors"
LLLITE_SUBFOLDERS = ("controlnet/crack_allow", "model_patches", "controlnet")


def _is_graph(value) -> bool:
    return isinstance(value, dict) and bool(value) and all(
        isinstance(node, dict) and "class_type" in node for node in value.values())


def _model_link(node: dict):
    link = node.get("inputs", {}).get("model")
    return link if isinstance(link, list) and len(link) == 2 else None


def _model_chain(graph: dict) -> list[str]:
    """Longest MODEL-link chain from a loader to a terminal consumer (node ids, upstream first)."""
    best: list[str] = []
    upstream_of = {nid: _model_link(node)[0] for nid, node in graph.items() if _model_link(node)}
    for start in graph:
        chain, cursor, seen = [start], start, {start}
        while cursor in upstream_of and upstream_of[cursor] in graph and upstream_of[cursor] not in seen:
            cursor = upstream_of[cursor]
            seen.add(cursor)
            chain.append(cursor)
        if len(chain) > len(best):
            best = chain
    return list(reversed(best))


def cfg_from_graph(graph: dict, *, shot_kind: str = "1p", steps: int | None = None,
                   unskipped_final_steps: int | None = None, template_id: str | None = None) -> dict:
    """Read a ComfyUI API graph into the declarative view the conflict guards check."""
    comps: dict[str, list[str]] = {}
    for nid, node in graph.items():
        comps.setdefault(CLASS_COMPONENT.get(node["class_type"], "other"), []).append(nid)

    def first(comp: str) -> dict:
        return graph[comps[comp][0]]["inputs"] if comps.get(comp) else {}

    ref, lllite = first("ref_adapter"), first("anima_lllite")
    mod_profiles = [graph[n]["inputs"]["mod_w_profile"] for comp in ("mod_guidance", "spectrum")
                    for n in comps.get(comp, []) if "mod_w_profile" in graph[n]["inputs"]]
    mod_profile = next((p for p in mod_profiles if p != "off"), "off")

    def lllite_weight(inputs: dict) -> str:
        link = inputs.get("model_patch")
        if not inputs.get("lllite_name") and isinstance(link, list) and len(link) == 2 and link[0] in graph:
            return graph[link[0]].get("inputs", {}).get("name", "")
        return inputs.get("lllite_name", "")

    lllite_names = [lllite_weight(graph[n]["inputs"]) for n in comps.get("anima_lllite", [])]
    lllite_name = next((n for n in lllite_names if "3dpose" in n.lower()), lllite_names[0] if lllite_names else "")
    smc = next((graph[n]["inputs"][k] for n in comps.get("spectrum", []) for k in SPECTRUM_SMC_INPUTS
                if k in graph[n]["inputs"]), None)
    tails = [graph[n]["inputs"]["tail_actual_steps"] for n in comps.get("spectrum", [])
             if type(graph[n]["inputs"].get("tail_actual_steps")) is int]
    if unskipped_final_steps is None and tails:
        unskipped_final_steps = min(tails)
    return {
        "template_id": template_id, "shot_kind": shot_kind, "steps": steps,
        "chain": [CLASS_COMPONENT.get(graph[n]["class_type"]) for n in _model_chain(graph)
                  if CLASS_COMPONENT.get(graph[n]["class_type"]) in CHAIN_RANK],
        "nag": {"enabled": bool(comps.get("nag"))},
        "ref_adapter": {"enabled": bool(comps.get("ref_adapter")), **{k: ref[k] for k in ("ref_guidance", "ref_end")
                                                                      if k in ref}},
        "snap_ref": {"enabled": bool(comps.get("snap_ref"))},
        "mod_guidance": {"enabled": mod_profile != "off" and bool(comps.get("mod_guidance") or comps.get("spectrum")),
                         "profile": mod_profile},
        "anima_lllite": {"enabled": bool(comps.get("anima_lllite")), "model": lllite_name,
                         "end_percent": lllite.get("end_percent", 1.0),
                         "preserve_wrapper": lllite.get("preserve_wrapper", True)},
        "pixel_decoder": {"enabled": bool(comps.get("pixel_decode")),
                          "unskipped_final_steps": unskipped_final_steps if unskipped_final_steps is not None
                          else (None if comps.get("spectrum") else steps or 2)},
        "spectrum": {"enabled": bool(comps.get("spectrum")), "easycache": bool(comps.get("easycache")),
                     **({"smc_cfg_scale": smc} if smc is not None else {})},
        "conditioning_areas": len(comps.get("area", [])),
        "decode": "pixel_decoder_x2" if comps.get("pixel_decode") else PRODUCTION_DECODE,
    }


def check_sequential_vram_clear(probe=None) -> dict:
    """Sequential VRAM lock: no concurrent Blender render and no foreign CUDA compute process."""
    state = (probe or _default_vram_probe)()
    blockers = [p for p in state.get("processes", []) if str(p).lower().startswith("blender")]
    apps = state.get("compute_apps", [])
    pythons = [a for a in apps if Path(str(a[1])).name.lower().startswith(("python", "pythonw"))]
    blockers += [f"{name} (pid {pid}, {mem})" for pid, name, mem in apps if (pid, name, mem) not in pythons]
    if len(pythons) > 1:
        blockers.append(f"{len(pythons)} python CUDA processes (expected only the ComfyUI server): "
                        + ", ".join(f"pid {pid}" for pid, _, _ in pythons))
    return {"clear": not blockers, "blockers": blockers, "notes": state.get("notes", [])}


def _default_vram_probe() -> dict:
    import subprocess

    notes, processes, apps = [], [], []
    try:
        command = ["tasklist", "/FO", "CSV", "/NH"] if sys.platform.startswith("win") else ["ps", "-eo", "comm="]
        raw = subprocess.run(command, capture_output=True, timeout=20).stdout or b""
        out = raw.decode("utf-8", errors="replace")
        processes = [line.split('","')[0].strip('"').strip() for line in out.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError) as exc:
        notes.append(f"process list unavailable: {exc}")
    try:
        raw = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory",
                              "--format=csv,noheader"], capture_output=True, timeout=20).stdout or b""
        for line in raw.decode("utf-8", errors="replace").splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 3:
                apps.append((parts[0], parts[1], parts[2]))
    except (OSError, subprocess.SubprocessError) as exc:
        notes.append(f"nvidia-smi unavailable: {exc}")
    return {"processes": processes, "compute_apps": apps, "notes": notes}


def _resolve_lllite(name: str, roots: list[Path]) -> Path | None:
    base = PureWindowsPath(name).name
    for root in roots:
        for sub in LLLITE_SUBFOLDERS:
            candidate = Path(root) / sub / base
            if candidate.is_file():
                return candidate
    return None


def _graph_bypass(graph: dict, nid: str) -> bool:
    """Remove a MODEL pass-through node and point its consumers at its model input.

    Refuses (returns False, graph untouched) for nodes that do not output a patched MODEL at index 0 or whose
    other outputs are consumed, so a GUIDER or CLIP link is never rewired to a MODEL.
    """
    node_def = graph.get(nid, {})
    link = _model_link(node_def)
    if link is None or node_def.get("class_type") not in MODEL_PASSTHROUGH:
        return False
    if any(isinstance(v, list) and len(v) == 2 and v[0] == nid and v[1] != 0
           for node in graph.values() for v in node.get("inputs", {}).values()):
        return False
    for node in graph.values():
        for key, value in node.get("inputs", {}).items():
            if value == [nid, 0]:
                node["inputs"][key] = list(link)
    del graph[nid]
    return True


def _graph_vae_lanczos(graph: dict) -> bool:
    """Replace AnimaPixelDecode with VAEDecode + 2x Lanczos and drop the head tap."""
    vae_ids = [nid for nid, n in graph.items() if n["class_type"] in {"VAELoader", "CheckpointLoaderSimple"}]
    for nid in [n for n, node in graph.items() if node["class_type"] == "AnimaPixelDecode"]:
        inputs = graph[nid]["inputs"]
        vae = inputs.get("vae") or ([vae_ids[0], 2 if graph[vae_ids[0]]["class_type"] == "CheckpointLoaderSimple" else 0]
                                    if vae_ids else None)
        if vae is None or "samples" not in inputs:
            return False
        graph[nid] = {"class_type": "VAEDecode", "inputs": {"samples": inputs["samples"], "vae": vae}}
        scale_id = f"{nid}_lanczos2k"
        graph[scale_id] = {"class_type": "ImageScaleBy",
                           "inputs": {"image": [nid, 0], "upscale_method": "lanczos", "scale_by": 2.0}}
        for other_id, node in graph.items():
            if other_id == scale_id:
                continue
            for key, value in node.get("inputs", {}).items():
                if value == [nid, 0]:
                    node["inputs"][key] = [scale_id, 0]
    for nid in [n for n, node in graph.items() if node["class_type"] == "AnimaPixelHeadTap"]:
        _graph_bypass(graph, nid)
    return True


def _graph_reorder_chain(graph: dict, rank: dict | None = None) -> bool:
    """Rewire the linear MODEL wrapper chain into the profile's wrapper order.

    Refuses (returns False, graph untouched) when other MODEL nodes such as ModelSamplingAuraFlow sit between the
    wrappers, or when a wrapper output also feeds a node outside the chain, because a blind rewire would drop them.
    """
    rank = rank or CHAIN_RANK
    chain = _model_chain(graph)

    def is_wrapper(n: str) -> bool:
        return (CLASS_COMPONENT.get(graph[n]["class_type"]) in rank and graph[n]["class_type"] in MODEL_PASSTHROUGH
                and _model_link(graph[n]) is not None)

    positions = [i for i, n in enumerate(chain) if is_wrapper(n)]
    if len(positions) < 2:
        return False
    wrappers = chain[positions[0]:positions[-1] + 1]
    if not all(is_wrapper(n) for n in wrappers):
        return False
    inner = set(wrappers[:-1])
    if any(v == [w, 0] for w in inner for nid, node in graph.items() if nid not in wrappers
           for v in node.get("inputs", {}).values()):
        return False
    head = _model_link(graph[wrappers[0]])
    tail = wrappers[-1]
    consumers = [(nid, key) for nid, node in graph.items() for key, value in node.get("inputs", {}).items()
                 if value == [tail, 0] and nid not in wrappers]
    ordered = sorted(wrappers, key=lambda n: rank[CLASS_COMPONENT[graph[n]["class_type"]]])
    previous = list(head)
    for nid in ordered:
        graph[nid]["inputs"]["model"] = previous
        previous = [nid, 0]
    for nid, key in consumers:
        graph[nid]["inputs"][key] = previous
    return True


def validate_and_guard_anima_graph(workflow_or_cfg: dict, template_profile, *, strict: bool = False,
                                   shot_kind: str | None = None, steps: int | None = None,
                                   unskipped_final_steps: int | None = None, models_root=None,
                                   vram_probe=None, template_id: str | None = None,
                                   allow_candidates: bool = False) -> dict:
    """Enforce the seven Anima custom-node conflict guards on a ComfyUI API graph or a declarative cfg.

    Non-strict mode repairs what can be repaired and reports the rest; strict mode raises GraphConflictError
    on the first violation. The decoder is locked to VAE Decode + Lanczos 2K unless ``allow_candidates`` marks a
    Stage-0 calibration run on a profile that lists a PixelDecoder capability; that lock never raises.
    """
    profile = resolve_profile(template_profile)
    guards_cfg = profile["conflict_guards"]
    caps = set(profile["verified_capabilities"])
    rank = {name: i for i, name in enumerate(guards_cfg.get("wrapper_chain_order") or CHAIN_RANK)}
    rank.setdefault("snap_ref", rank.get("ref_adapter", CHAIN_RANK["snap_ref"]))
    tail_needed = 2 if guards_cfg.get("pixel_decoder_tail_guard") == "require_unskipped_final_2_steps" else 1
    roots = [Path(models_root)] if isinstance(models_root, (str, Path)) else list(models_root or models_roots())
    graph_mode = _is_graph(workflow_or_cfg)
    graph = copy.deepcopy(workflow_or_cfg) if graph_mode else None
    if graph_mode:
        cfg = cfg_from_graph(graph, shot_kind=shot_kind or "1p", steps=steps,
                             unskipped_final_steps=unskipped_final_steps, template_id=template_id)
    else:
        cfg = copy.deepcopy(workflow_or_cfg)
        for key in ("nag", "ref_adapter", "snap_ref", "mod_guidance", "anima_lllite", "pixel_decoder", "spectrum"):
            cfg.setdefault(key, {"enabled": False})
        cfg.setdefault("chain", [])
        cfg.setdefault("conditioning_areas", 0)
        cfg.setdefault("decode", "pixel_decoder_x2" if cfg["pixel_decoder"].get("enabled") else PRODUCTION_DECODE)
        if shot_kind:
            cfg["shot_kind"] = shot_kind
    cfg.setdefault("shot_kind", "1p")
    short = template_in_profile(profile, template_id or cfg.get("template_id"))
    fixes: list[dict] = []
    violations: list[dict] = []
    warnings: list[str] = []
    status = {str(i): "pass" for i in range(1, 8)}

    def violate(guard: int, message: str, *, fixed: bool, force_raise: bool = True):
        if strict and force_raise:
            raise GraphConflictError(f"guard {guard}: {message}")
        violations.append({"guard": guard, "message": message, "fixed": fixed})
        status[str(guard)] = "fixed" if fixed and status[str(guard)] != "violation" else "violation"
        if fixed:
            fixes.append({"guard": guard, "action": message})

    def by_class(*classes):
        return [nid for nid, node in (graph or {}).items() if node["class_type"] in classes]

    def disable(component: str):
        cfg[component]["enabled"] = False
        cfg["chain"] = [c for c in cfg["chain"] if c != component]
        if graph_mode:
            classes = [c for c, comp in CLASS_COMPONENT.items() if comp == component]
            return all(_graph_bypass(graph, nid) for nid in by_class(*classes))
        return True

    def lock_vae_lanczos():
        cfg["pixel_decoder"]["enabled"] = False
        cfg["decode"] = PRODUCTION_DECODE
        cfg["chain"] = [c for c in cfg["chain"] if c not in {"pixel_head_tap", "pixel_decode"}]
        return _graph_vae_lanczos(graph) if graph_mode else True

    for component in ("ref_adapter", "snap_ref", "nag", "mod_guidance", "anima_lllite", "spectrum"):
        if cfg[component].get("enabled") and not caps & set(CAPABILITY_FOR[component]):
            ok = disable(component)
            violate(7, f"{component} is not in {profile['profile_id']}.verified_capabilities; detached", fixed=ok)
    if cfg["pixel_decoder"].get("enabled"):
        if not allow_candidates:
            violate(7, "PixelDecoder x2 is calibration-only; production decode locked to VAE Decode + Lanczos 2K",
                    fixed=lock_vae_lanczos(), force_raise=False)
        elif not caps & set(PIXEL_DECODER_CAPABILITIES):
            violate(7, "pixel_decoder_x2 not verified for this profile; fell back to VAE Decode + Lanczos 2K",
                    fixed=lock_vae_lanczos(), force_raise=False)
    ref_active = cfg["ref_adapter"].get("enabled") or cfg["snap_ref"].get("enabled")
    pd_active = cfg["pixel_decoder"].get("enabled")

    if cfg["nag"].get("enabled") and ref_active:
        violate(1, "Anima-NAG cannot share a graph with RefAdapter v2/SnapRef; NAG stripped", fixed=disable("nag"))

    ref = cfg["ref_adapter"]
    if ref.get("enabled"):
        if "ref_guidance" not in ref and cfg["shot_kind"] == "1p":
            ref["ref_guidance"] = guards_cfg["default_1p_ref_guidance"]
            fixes.append({"guard": 2, "action": f"1P default ref_guidance={ref['ref_guidance']}"})
        guidance = float(ref.get("ref_guidance", guards_cfg["default_1p_ref_guidance"]))
        limit = guards_cfg["ref_guidance_gt1_max_ref_end"]
        if guidance > 1.0 and float(ref.get("ref_end", 1.0)) > limit:
            ref["ref_end"] = limit
            for nid in by_class("AnimaRefAdapter", "AnimaRefGuider"):
                graph[nid]["inputs"]["ref_end"] = limit
            violate(2, f"ref_guidance {guidance:g} > 1.0 requires ref_end <= {limit}; clamped", fixed=True)
        tail = cfg["pixel_decoder"].get("unskipped_final_steps")
        if guidance > 1.0 and pd_active and (tail is None or tail < tail_needed):
            if graph_mode:
                violate(2, f"PixelDecoder needs >= {tail_needed} unskipped final steps but Spectrum may forecast the "
                           f"tail; declare unskipped_final_steps>={tail_needed} or remove Spectrum", fixed=False)
            else:
                cfg["pixel_decoder"]["unskipped_final_steps"] = tail_needed
                violate(2, f"PixelDecoder tail guard: unskipped_final_steps raised to {tail_needed}", fixed=True)

    mod = cfg["mod_guidance"]
    profile_name = (mod.get("profile") or guards_cfg["mod_w_profile"]) if mod.get("enabled") else "off"
    if profile_name == "off":
        mod.update({"enabled": False, "profile": "off"})
    target = reason = None
    if profile_name != "off" and (ref_active or guards_cfg.get("mod_w_profile") == "off"):
        target = "off"
        reason = "RefAdapter active" if ref_active else f"{profile['profile_id']} sets mod_w_profile off"
    elif profile_name == "step_i14" and not ref_active:
        target, reason = "step_i8_skip27", "pure LoRA without RefAdapter"
    if target:
        mod.update({"profile": target, "enabled": target != "off"})
        mod_classes = [c for c, comp in CLASS_COMPONENT.items() if comp in {"mod_guidance", "spectrum"}]
        for nid in by_class(*mod_classes):
            if graph[nid]["inputs"].get("mod_w_profile", "off") != "off":
                graph[nid]["inputs"]["mod_w_profile"] = target
        violate(3, f"mod_w_profile {profile_name} -> {target} ({reason})", fixed=True)

    if pd_active and cfg.get("conditioning_areas", 0) > 1:
        ok = lock_vae_lanczos()
        pd_active = False
        violate(4, f"PixelDecoder x2 with {cfg['conditioning_areas']} spatial regions; use 3D camera shift_x + "
                   f"AnimaLLLite instead (fell back to VAE Decode + Lanczos 2K)", fixed=ok)
    if pd_active and "shift_x" not in cfg.get("camera", {"shift_x": None}):
        warnings.append("PixelDecoder x2 layout should come from the 3D camera shift_x, not conditioning areas")

    ranks = [rank[c] for c in cfg["chain"] if c in rank]
    if ranks != sorted(ranks):
        if graph_mode:
            ok = _graph_reorder_chain(graph, rank)
            cfg["chain"] = [CLASS_COMPONENT.get(graph[n]["class_type"]) for n in _model_chain(graph)
                            if CLASS_COMPONENT.get(graph[n]["class_type"]) in rank]
        else:
            cfg["chain"] = sorted(cfg["chain"], key=lambda c: rank.get(c, 99))
            ok = True
        violate(5, ("wrapper chain reordered to " if ok else "wrapper chain out of order and not auto-fixable "
                    "(other MODEL nodes interleave); expected ") + " → ".join(guards_cfg["wrapper_chain_order"]),
                fixed=ok)
    extra = [float(e.get("weight", 0)) for e in cfg.get("extra_loras", []) if isinstance(e, dict)]
    cap_sum = profile.get("recommended_extra_lora_sum_max")
    if cap_sum is not None and sum(extra) > cap_sum:
        warnings.append(f"extra LoRA weight sum {sum(extra):g} > recommended {cap_sum} for {profile['profile_id']}")
    lllite = cfg["anima_lllite"]
    if lllite.get("enabled"):
        if lllite.get("preserve_wrapper") is not True:
            lllite["preserve_wrapper"] = True
            for nid in by_class("AnimaLLLiteApply"):
                graph[nid]["inputs"]["preserve_wrapper"] = True
            violate(5, "AnimaLLLite preserve_wrapper forced True", fixed=True)
        cap = guards_cfg["lllite_end_percent_max"]
        if float(lllite.get("end_percent", 1.0)) > cap:
            lllite["end_percent"] = cap
            for nid in by_class("AnimaLLLiteApply"):
                graph[nid]["inputs"]["end_percent"] = cap
            violate(5, f"AnimaLLLite end_percent clamped to {cap}", fixed=True)
    spectrum = cfg["spectrum"]
    if spectrum.get("enabled"):
        if spectrum.get("easycache"):
            spectrum["easycache"] = False
            ok = all(_graph_bypass(graph, nid) for nid in by_class("EasyCache")) if graph_mode else True
            violate(5, "EasyCache disabled under Spectrum", fixed=ok)
        want = guards_cfg["spectrum_smc_cfg_scale"]
        if "smc_cfg_scale" in spectrum and spectrum["smc_cfg_scale"] != want:
            spectrum["smc_cfg_scale"] = want
            for nid in by_class(*[c for c, comp in CLASS_COMPONENT.items() if comp == "spectrum"]):
                for key in SPECTRUM_SMC_INPUTS:
                    if key in graph[nid]["inputs"]:
                        graph[nid]["inputs"][key] = want
            violate(5, f"Spectrum SMC-CFG gain (adaptive_smc_alpha) set to {want}", fixed=True)
        elif "smc_cfg_scale" not in spectrum:
            if not graph_mode:
                spectrum["smc_cfg_scale"] = want
            warnings.append(f"no Spectrum node in this graph carries adaptive_smc_alpha (the live input behind "
                            f"spectrum_smc_cfg_scale={want}); the sampler default applies")

    if lllite.get("enabled"):
        name = lllite.get("model") or ""
        if LLLITE_3DPOSE in name or "3dpose" in name.lower():
            resolved = _resolve_lllite(LLLITE_3DPOSE, roots)
            if resolved is None:
                where = ", ".join(str(r) for r in roots) or "no models root configured"
                violate(6, f"{LLLITE_3DPOSE} not found under ({where})/({' | '.join(LLLITE_SUBFOLDERS)})",
                        fixed=False)
            else:
                lllite["resolved_path"] = str(resolved)
            vram = check_sequential_vram_clear(vram_probe)
            cfg["vram_lock"] = vram
            if not vram["clear"]:
                violate(6, f"sequential VRAM lock busy: {vram['blockers']}", fixed=False)

    unresolved = [v for v in violations if not v["fixed"]]
    result = {"ok": not unresolved, "mode": "graph" if graph_mode else "cfg", "profile_id": profile["profile_id"],
              "template_id": short, "cfg": cfg, "fixes": fixes, "violations": violations, "warnings": warnings,
              "guards": status,
              "production_lock": {"decode": cfg["decode"], "canonical": cfg["decode"] == PRODUCTION_DECODE,
                                  "mode": "stage0_calibration" if allow_candidates else "production"}}
    if graph_mode:
        result["graph"] = graph
    return result


LLLITE_ALIGN_PX = 16


def verify_inpaint_stitch(original_path, result_path, mask_path, *, crop_box=None, passes_used: int = 1) -> dict:
    """Check a crop-inpaint rescue: one pass, 16-aligned crop, and every mask == 0 pixel bit-identical."""
    import numpy as np
    from PIL import Image

    errors: list[str] = []
    if passes_used > 1:
        errors.append(f"{passes_used} inpaint passes; the rescue allows one, then change the pose")
    if crop_box is not None:
        x0, y0, x1, y1 = (int(v) for v in crop_box)
        if x1 <= x0 or y1 <= y0:
            errors.append(f"crop box {crop_box} is empty")
        elif (x1 - x0) % LLLITE_ALIGN_PX or (y1 - y0) % LLLITE_ALIGN_PX:
            errors.append(f"crop {x1 - x0}x{y1 - y0} is not a multiple of {LLLITE_ALIGN_PX}; LLLite is silently bypassed")
    with Image.open(original_path) as im:
        original = np.asarray(im.convert("RGB"), dtype=np.int16)
    with Image.open(result_path) as im:
        result = np.asarray(im.convert("RGB"), dtype=np.int16)
    with Image.open(mask_path) as im:
        mask = np.asarray(im.convert("L"), dtype=np.uint8) > 0
    if original.shape != result.shape or mask.shape != original.shape[:2]:
        raise ValueError("original, result and mask must have the same size")
    outside = ~mask
    diff = np.abs(original - result).max(axis=-1)
    unmasked_max = int(diff[outside].max()) if outside.any() else 0
    changed_outside = int((diff[outside] > 0).sum())
    if unmasked_max:
        errors.append(f"{changed_outside} pixels outside the mask changed (max diff {unmasked_max}); "
                      "stitch with ImageUncropByMask, do not re-encode the whole frame")
    if not mask.any():
        errors.append("mask is empty")
    return {"ok": not errors, "errors": errors, "unmasked_max_pixel_diff": unmasked_max,
            "changed_pixels_outside_mask": changed_outside, "masked_pixels": int(mask.sum()), "passes_used": passes_used}


def _dilate(mask, radius: int):
    import numpy as np

    out = mask.copy()
    for _ in range(max(0, radius)):
        grown = out.copy()
        grown[1:, :] |= out[:-1, :]
        grown[:-1, :] |= out[1:, :]
        grown[:, 1:] |= out[:, :-1]
        grown[:, :-1] |= out[:, 1:]
        out = grown
    return out.astype(np.bool_)


def composite_character_onto_signed_plate(pass1_color_path, character_rgba_or_rgb_path, character_mask_path, *,
                                          stage_manifest_path=None, pass4_object_id_path=None,
                                          foreground_object_colors=None, pass5_contact_ao_path=None,
                                          seam_feather_px: int = 3, contact_ao_strength: float = 0.35,
                                          out_path=None) -> dict:
    """Composite a character over the signed 3D color plate.

    Every pixel outside the effective character mask and the contact band stays bit-identical to the plate
    (``unmasked_max_pixel_diff == 0``). Foreground props from pass 4 occlude the character; pass 5 contact AO
    darkens only a narrow band just outside the silhouette.
    """
    import numpy as np
    from PIL import Image

    from misen import visual_qa

    pass1_color_path = Path(pass1_color_path)
    plate_sha = core_io.sha256_file(pass1_color_path)
    if stage_manifest_path is not None:
        from misen.stage_3d import verify_stage_plate_manifest

        report = verify_stage_plate_manifest(Path(stage_manifest_path), pass1_path=pass1_color_path)
        if not report["ok"]:
            raise PlateSignatureError("; ".join(report["errors"]))
    if not 0.0 <= contact_ao_strength <= 1.0:
        raise ValueError("contact_ao_strength must be within 0..1")
    with Image.open(pass1_color_path) as im:
        plate = np.asarray(im.convert("RGB"), dtype=np.uint8)
    h, w = plate.shape[:2]
    with Image.open(character_rgba_or_rgb_path) as im:
        has_alpha = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
        rgba = np.asarray(im.convert("RGBA"), dtype=np.float64)
    char = rgba[..., :3]
    with Image.open(character_mask_path) as im:
        mask = np.asarray(im.convert("L"), dtype=np.float64) / 255.0
    if char.shape[:2] != (h, w) or mask.shape != (h, w):
        raise ValueError(f"character and mask must match the plate size {w}x{h}")
    if has_alpha:
        mask = mask * (rgba[..., 3] / 255.0)
    occluder = np.zeros((h, w), dtype=np.bool_)
    if pass4_object_id_path is not None and foreground_object_colors:
        with Image.open(pass4_object_id_path) as im:
            ids = np.asarray(im.convert("RGB"), dtype=np.uint8)
        if ids.shape[:2] != (h, w):
            raise ValueError("pass4_object_id must match the plate size")
        for color in foreground_object_colors:
            occluder |= np.all(ids == np.asarray(color, dtype=np.uint8), axis=-1)
    binary = mask > 0.5
    soft = visual_qa.box_mean(binary.astype(np.float64), int(seam_feather_px)) if seam_feather_px > 0 else 1.0
    alpha = np.where(binary, np.clip(mask * soft, 0.0, 1.0), 0.0)
    alpha = np.where(occluder, 0.0, alpha)
    effective = alpha > 0.0
    band = np.zeros((h, w), dtype=np.bool_)
    ao = None
    if pass5_contact_ao_path is not None and contact_ao_strength > 0:
        with Image.open(pass5_contact_ao_path) as im:
            ao = np.asarray(im.convert("L"), dtype=np.float64) / 255.0
        if ao.shape != (h, w):
            raise ValueError("pass5_contact_ao must match the plate size")
        ring = _dilate(binary, int(seam_feather_px) + 2) & ~binary & ~occluder
        band = ring & (ao < 1.0)
    out = plate.astype(np.float64)
    a3 = alpha[..., None]
    out = np.where(effective[..., None], char * a3 + out * (1.0 - a3), out)
    if ao is not None:
        shade = 1.0 - contact_ao_strength * (1.0 - ao)
        out = np.where(band[..., None], out * shade[..., None], out)
    result = np.clip(np.rint(out), 0, 255).astype(np.uint8)
    untouched = ~(effective | band)
    diff = int(np.abs(result.astype(np.int16) - plate.astype(np.int16))[untouched].max()) if untouched.any() else 0
    if diff != 0:
        raise AssertionError(f"signed plate background changed outside the character and contact band ({diff})")
    receipt = {"ok": True, "plate_sha256": plate_sha, "background_preserved_ratio": round(float(untouched.mean()), 6),
               "unmasked_max_pixel_diff": diff, "character_pixels": int(effective.sum()),
               "occluded_pixels": int((occluder & binary).sum()), "contact_band_pixels": int(band.sum()),
               "size": [w, h]}
    if out_path is not None:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(result, "RGB").save(out_path, format="PNG")
        receipt["out_path"] = str(out_path)
        receipt["out_sha256"] = core_io.sha256_file(out_path)
    return receipt


def webp_chunk_type(data: bytes) -> str | None:
    """First chunk of a RIFF/WEBP stream (``VP8L`` lossless, ``VP8`` lossy, ``VP8X`` extended), else None."""
    if len(data) >= 16 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return data[12:16].decode("ascii", errors="replace").strip()
    return None


def encode_webp(source, *, max_bytes: int = MAX_WEBP_BYTES) -> tuple[bytes, dict]:
    """Encode lossless VP8L; only when that exceeds ``max_bytes`` fall back to lossy quality 95..88."""
    from PIL import Image

    if isinstance(source, (bytes, bytearray)):
        with Image.open(io.BytesIO(source)) as im:
            image = im.convert("RGB")
    elif isinstance(source, (str, Path)):
        with Image.open(source) as im:
            image = im.convert("RGB")
    else:
        image = source.convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", lossless=True, quality=100, method=6, exact=True)
    attempts = [{"codec": "VP8L", "bytes": buffer.tell()}]
    if buffer.tell() <= max_bytes:
        data = buffer.getvalue()
        return data, {"webp_codec": "VP8L", "chunk": webp_chunk_type(data), "lossless": True, "quality": None,
                      "bytes": len(data), "max_bytes": max_bytes, "size": list(image.size),
                      "sha256": core_io.sha256_bytes(data), "attempts": attempts}
    for quality in WEBP_FALLBACK_QUALITIES:
        buffer = io.BytesIO()
        image.save(buffer, format="WEBP", quality=quality, method=6)
        attempts.append({"codec": "VP8", "quality": quality, "bytes": buffer.tell()})
        if buffer.tell() <= max_bytes:
            data = buffer.getvalue()
            return data, {"webp_codec": "VP8_size_capped", "chunk": webp_chunk_type(data), "lossless": False,
                          "quality": quality, "bytes": len(data), "max_bytes": max_bytes, "size": list(image.size),
                          "sha256": core_io.sha256_bytes(data), "attempts": attempts}
    raise RenderFailed(f"{image.size[0]}x{image.size[1]} WebP는 품질 {WEBP_FALLBACK_QUALITIES[-1]}에서도 "
                       f"{max_bytes} B를 넘습니다. 해상도는 유지하고 원판을 다시 확인하세요.")


def load_engine_registry(path: Path) -> dict:
    value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict) or not all(isinstance(value.get(k), dict) for k in
                                              ("templates", "speed_tiers", "aspect_ratios")):
        raise ValueError("CrackStudio 템플릿 레지스트리 형식이 다릅니다.")
    return value


def registry_path(*, registry: Path | None = None, comfy_root: Path | None = None) -> Path:
    if registry:
        return Path(registry)
    root = resolve_comfy_root(comfy_root)
    if root is None:
        raise ValueError("ComfyUI 루트를 찾지 못했습니다: --comfy-root, COMFY_ROOT 또는 rig comfy.instance_root를 지정하세요.")
    return root.joinpath(*REGISTRY_RELATIVE)


def normalize_plan(plan: dict) -> dict:
    """Validate a matrix plan and fill each asset's template from the plan-level ``template`` when missing."""
    if not isinstance(plan, dict) or not re.fullmatch(r"[a-f0-9]{64}", str(plan.get("spec_hash", ""))):
        raise ValueError("matrix_plan에는 SHA-256 spec_hash가 필요합니다.")
    if not isinstance(plan.get("assets"), list):
        raise ValueError("matrix_plan에는 assets 배열이 필요합니다.")
    used = set()
    assets = []
    for asset in plan["assets"]:
        if not isinstance(asset, dict):
            raise ValueError("matrix_plan의 asset은 객체여야 합니다.")
        aid = asset.get("asset_id")
        if (not isinstance(aid, str) or not re.fullmatch(r'[^\\/:*?"<>|\x00-\x1f]+', aid)
                or aid.strip(" .") != aid or _windows_reserved(aid + ".webp") or aid.casefold() in used):
            raise ValueError("유효하고 고유한 asset_id가 필요합니다.")
        used.add(aid.casefold())
        if asset.get("phase", "gate_a") not in {"gate_a", "gate_b"}:
            raise ValueError(f"{aid}: phase는 gate_a 또는 gate_b.")
        seed = asset.get("seed", 42)
        if type(seed) is not int or not 0 <= seed < 2**64:
            raise ValueError(f"{aid}: seed는 uint64여야 합니다.")
        if asset.get("kind", "cut") not in KINDS:
            raise ValueError(f"{aid}: 지원하지 않는 kind.")
        if asset.get("safety", "safe_clothed") not in SAFETY_LABELS:
            raise ValueError(f"{aid}: 지원하지 않는 safety.")
        if not isinstance(asset.get("anchors", []), list):
            raise ValueError(f"{aid}: anchors는 PNG 경로 배열이어야 합니다.")
        passes = asset.get("face_inpaint")
        if passes is not None and (
            asset.get("composition") != "two_shot_masked" or not isinstance(passes, list) or len(passes) != 2 or
            not all(isinstance(row, dict) and all(isinstance(row.get(key), str) and row[key].strip()
                    for key in ("anchor", "mask", "prompt")) for row in passes)
        ):
            raise ValueError(f"{aid}: two_shot_masked 얼굴 인페인트에는 anchor/mask/prompt 두 세트가 필요합니다.")
        template = asset.get("template") or plan.get("template")
        if not template:
            raise ValueError(f"{aid}: template이 필요합니다(에셋 또는 계획의 template).")
        assets.append({**asset, "template": template})
    return {**plan, "assets": assets}


def _reference_files(asset: dict, base: Path) -> list[Path]:
    names = list(asset.get("anchors", []))
    for face in asset.get("face_inpaint", []):
        names.extend((face["anchor"], face["mask"]))
    paths = []
    for name in names:
        path = (base / name).resolve()
        if not path.is_relative_to(base.resolve()) or path.suffix.lower() != ".png":
            raise ValueError("참조 파일은 스펙 폴더 아래의 PNG여야 합니다.")
        with path.open("rb") as stream:
            if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                raise ValueError(f"참조 파일의 PNG 서명이 잘못됐습니다: {path.name}")
        paths.append(path)
    return paths


def engine_contract(info: dict, graph: dict) -> None:
    """Fail when the live CrackStyleEngine sockets or option lists differ from the graph we built."""
    node = info.get("CrackStyleEngine", {})
    schema = node.get("input", {})
    required, optional = schema.get("required", {}), schema.get("optional", {})
    engine_inputs = graph["style"]["inputs"]
    if required.keys() - engine_inputs.keys() or engine_inputs.keys() - (required.keys() | optional.keys()):
        raise ComfyUnavailable("CrackStyleEngine 입력 소켓이 로컬 계약과 다릅니다.")
    for key in ("style_template", "speed_tier", "aspect_ratio"):
        entry = required.get(key)
        if not isinstance(entry, list) or not entry:
            raise ComfyUnavailable(f"CrackStyleEngine {key} 스키마가 없습니다.")
        options = entry[0] if isinstance(entry[0], list) else (entry[1].get("options", []) if len(entry) > 1 else [])
        if engine_inputs[key] not in options:
            raise ComfyUnavailable(f"서버 CrackStyleEngine {key}에 요청한 옵션이 없습니다.")


def _hashed_names(payloads) -> list[str]:
    """Server-side names ComfyClient.upload gives these PNG payloads."""
    return ["crack_batch/" + core_io.sha256_bytes(payload) + ".png" for payload in payloads]


async def _server_contract(client, info: dict, graph: dict, served: set[str]) -> None:
    """Engine graphs are checked against the live engine sockets; pipeline graphs need every node class served."""
    if "style" in graph:
        return engine_contract(info, graph)
    for name in sorted({node["class_type"] for node in graph.values()} - served):
        found = await client.request("GET", "/object_info/" + name)
        if not isinstance(found, dict) or not found.get(name):
            raise ComfyUnavailable(f"ComfyUI에 {name} 노드가 없습니다.")
        served.add(name)


class ComfyClient:
    def __init__(self, session, base_url: str, form_factory):
        self.session = session
        self.base_url = base_url.rstrip("/")
        self.form_factory = form_factory
        self.uploads: dict[str, str] = {}

    async def request(self, method: str, path: str, *, binary: bool = False, **kwargs):
        async with self.session.request(method, self.base_url + path, allow_redirects=False, **kwargs) as response:
            if response.status >= 500:
                raise ComfyUnavailable(f"{path}: HTTP {response.status}")
            if not 200 <= response.status < 300:
                raise RenderFailed(f"{path}: HTTP {response.status}")
            return await response.read() if binary else await response.json()

    async def upload(self, payload: bytes) -> str:
        digest = core_io.sha256_bytes(payload)
        if digest not in self.uploads:
            form = self.form_factory()
            form.add_field("image", payload, filename=digest + ".png", content_type="image/png")
            form.add_field("overwrite", "true")
            form.add_field("subfolder", "crack_batch")
            item = await self.request("POST", "/upload/image", data=form)
            if item.get("name") != digest + ".png" or item.get("subfolder") != "crack_batch":
                raise RenderFailed("ComfyUI가 해시 참조 파일을 업로드하지 않았습니다.")
            self.uploads[digest] = "crack_batch/" + item["name"]
        return self.uploads[digest]

    async def render(self, graph: dict, *, save_node: str | None = None) -> bytes:
        queued = await self.request("POST", "/prompt", json={"prompt": graph})
        job = queued.get("prompt_id")
        if not isinstance(job, str) or not re.fullmatch(r"[\w-]+", job):
            raise RenderFailed("ComfyUI가 프롬프트를 접수하지 않았습니다.")
        limit = asyncio.get_running_loop().time() + 900
        while asyncio.get_running_loop().time() < limit:
            rows = await self.request("GET", "/history/" + job)
            if job in rows:
                record = rows[job]
                if record.get("status", {}).get("status_str") == "error":
                    raise RenderFailed("ComfyUI 그래프 실행 실패. 서버 로그를 확인하세요.")
                outputs = record.get("outputs") or {}
                images = None
                if save_node is not None:
                    images = (outputs.get(save_node) or {}).get("images")
                else:
                    for nid, node in graph.items():
                        if isinstance(node, dict) and node.get("class_type") == "SaveImage":
                            candidate = (outputs.get(nid) or {}).get("images")
                            if candidate:
                                images = candidate
                                break
                    if not images:
                        for entry in outputs.values():
                            if isinstance(entry, dict) and entry.get("images"):
                                images = entry["images"]
                                break
                if not images:
                    raise RenderFailed("ComfyUI 그래프에서 출력 이미지가 반환되지 않았습니다.")
                params = {key: images[0][key] for key in ("filename", "subfolder", "type")}
                return await self.request("GET", "/view", params=params, binary=True)
            await asyncio.sleep(0.5)
        raise ComfyUnavailable("ComfyUI 출력 대기 시간 초과.")


def _asset_context(asset: dict, base: Path, spec_hash: str, registry: dict) -> tuple[list[Path], str]:
    refs = _reference_files(asset, base)
    anchor_hash = core_io.sha256_bytes(b"".join(bytes.fromhex(core_io.sha256_file(path)) for path in refs))
    tpl, _, _ = _tier_inputs(asset, registry)
    key = checkpoint_key(spec_hash, asset["asset_id"], tpl,
                         asset.get("aspect", ASPECTS.get(asset.get("kind"), "3:2")),
                         asset.get("seed", 42), anchor_hash, asset.get("safety", "safe_clothed"))
    return refs, key


def _read_json(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else default


def verified_state(path: Path, row: dict, receipt: dict, spec_hash: str, asset: dict) -> str:
    """pending, draft_selected, qa_pass or final_ok, from the file hash, the QA receipt and the age review."""
    aid = asset["asset_id"]
    digest = core_io.sha256_file(path)
    if row.get("image_sha256") != digest:
        return "pending"
    if receipt.get("spec_hash") != spec_hash or receipt.get("pixel_qa") is not True:
        return "draft_selected"
    qa = receipt.get("results", {}).get(aid, {})
    if qa.get("ok") is not True or qa.get("image_sha256") != digest:
        return "draft_selected"
    if asset.get("safety") in AGE_GATED:
        approved = any(item.get("asset_id") == aid and item.get("image_sha256") == digest
                       and item.get("age_review") == "ok" for item in receipt.get("queue", []))
        if not approved:
            return "qa_pass"
    return "final_ok"


def _save_checkpoint(path: Path, records: dict) -> None:
    core_io.atomic_write_json(path, records, sort_keys=False)


def batch_output_dir(plan_path: Path) -> Path:
    return Path(plan_path).parent / "assets" / "media_upload" / "chunk_01"


async def run_batch(client: ComfyClient, plan: dict, queue: list[dict], registry: dict, *,
                    root: Path, base: Path, phase: str, resume: bool, qa_path: Path) -> dict:
    """Render a plan phase. Covers stay text-free; titles are typeset later on the delivery master."""
    info = await client.request("GET", "/object_info/CrackStyleEngine")
    if not isinstance(info, dict) or (not info.get("CrackStyleEngine") and not all(a.get("pipeline") for a in queue)):
        raise ComfyUnavailable("ComfyUI에 CrackStyleEngine이 없습니다.")
    served: set[str] = set()
    out = root / "assets" / "media_upload" / "chunk_01"
    checkpoints = root / "crack_batch_checkpoint.json"
    stored = _read_json(checkpoints, {})
    receipt = _read_json(qa_path, {})
    spec_hash = plan["spec_hash"]
    if phase == "gate_b":
        for first in sort_batch_queue(plan["assets"], "gate_a"):
            aid = first["asset_id"]
            _, key = _asset_context(first, base, spec_hash, registry)
            file = out / (aid + ".webp")
            if not file.is_file() or verified_state(file, stored.get(key, {}), receipt, spec_hash, first) != "final_ok":
                raise RenderFailed(f"Gate A 검수 완료 필요: {aid}")
    prepared = []
    for asset in queue:
        refs, key = _asset_context(asset, base, spec_hash, registry)
        masks = pipeline_band_masks(asset)
        await _server_contract(client, info, build_comfy_graph(asset, registry=registry, band_masks=_hashed_names(masks)),
                               served)
        prepared.append((asset, refs, key, masks))
    records = []
    out.mkdir(parents=True, exist_ok=True)
    for asset, refs, key, masks in prepared:
        aid = asset["asset_id"]
        destination = out / (aid + ".webp")
        entry = stored.get(key, {})
        status = verified_state(destination, entry, receipt, spec_hash, asset) if resume and destination.is_file() else "pending"
        if status != "pending" and entry.get("state") in STATES:
            entry["state"] = status
            _save_checkpoint(checkpoints, stored)
            records.append(entry)
            continue
        stored[key] = {"asset_id": aid, "state": "pending"}
        _save_checkpoint(checkpoints, stored)
        count = len(asset.get("anchors", []))
        uploaded = [await client.upload(path.read_bytes()) for path in refs[:count]]
        graph = build_comfy_graph(asset, registry=registry, uploaded_anchors=uploaded,
                                  band_masks=[await client.upload(mask) for mask in masks])
        await _server_contract(client, info, graph, served)
        data = await client.render(graph)
        for index, face in enumerate(asset.get("face_inpaint", [])):
            from PIL import Image

            anchor_path, mask_path = refs[count + 2 * index:count + 2 * index + 2]
            with Image.open(io.BytesIO(data)) as picture, Image.open(mask_path) as mask:
                if mask.size != picture.size or mask.convert("RGB").getchannel("R").getextrema()[1] == 0:
                    raise RenderFailed(f"{aid}: 마스크는 출력과 같은 크기이며 흰색 검수 영역이 필요합니다.")
            face_graph = build_face_inpaint_graph(asset, registry, previous=await client.upload(data),
                                                  mask=await client.upload(mask_path.read_bytes()),
                                                  anchor=await client.upload(anchor_path.read_bytes()),
                                                  face_prompt=face["prompt"], pass_number=index + 1)
            data = await client.render(face_graph)
        final, webp = encode_webp(data)
        core_io.atomic_write_bytes(destination, final)
        entry = {"asset_id": aid, "state": "draft_selected", "image_sha256": webp["sha256"],
                 "webp_codec": webp["webp_codec"]}
        stored[key] = entry
        _save_checkpoint(checkpoints, stored)
        records.append(entry)
    return {"ok": True, "assets": records, "output": str(out)}


async def _run_remote(url: str, plan_path: Path, plan: dict, queue: list[dict], registry: dict, base: Path,
                      phase: str, resume: bool, qa_path: Path) -> dict:
    import aiohttp

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=90), trust_env=False) as session:
            client = ComfyClient(session, url, aiohttp.FormData)
            try:
                return await run_batch(client, plan, queue, registry, root=plan_path.parent, base=base,
                                       phase=phase, resume=resume, qa_path=qa_path)
            except RenderFailed as exc:
                if str(exc).startswith("/object_info/"):
                    raise ComfyUnavailable(str(exc)) from exc
                raise
    except (aiohttp.ClientConnectionError, asyncio.TimeoutError) as exc:
        raise ComfyUnavailable("ComfyUI 서버에 연결할 수 없습니다.") from exc
    except aiohttp.ClientError as exc:
        raise RenderFailed("ComfyUI HTTP 응답을 처리할 수 없습니다.") from exc


def check_url(url: str) -> str:
    parts = urlsplit(url)
    if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password
            or parts.query or parts.fragment):
        raise ValueError("ComfyUI 서버 HTTP(S) URL이 필요합니다.")
    return url


def load_plan(path: Path) -> tuple[dict, Path]:
    """Read and normalize a matrix plan; return it with the folder its reference files resolve from."""
    plan = normalize_plan(json.loads(Path(path).read_text(encoding="utf-8-sig")))
    base = Path(plan.get("source_dir", Path(path).parent)).resolve()
    return plan, base


def dry_run_graphs(plan: dict, base: Path, phase: str, registry: dict) -> dict:
    from misen import visual_qa
    graphs, warnings = {}, []
    for asset in sort_batch_queue(plan["assets"], phase):
        refs, _ = _asset_context(asset, base, plan["spec_hash"], registry)
        names = _hashed_names(path.read_bytes() for path in refs[:len(asset.get("anchors", []))])
        graphs[asset["asset_id"]] = build_comfy_graph(asset, registry=registry, uploaded_anchors=names,
                                                      band_masks=_hashed_names(pipeline_band_masks(asset)))
        warnings.extend(f"{asset['asset_id']}: {m}" for m in visual_qa.pose_failure_warnings(
            base, asset.get("template"), asset.get("pose_tag") or asset.get("pose")))
    return {"ok": True, "phase": phase, "graphs": graphs, "warnings": warnings}

def probe_comfy_server_schema(url: str, *, graphs: dict | None = None, registry: dict | None = None,
                              fetch=None, timeout: float = 2.0) -> dict:
    import urllib.error
    from misen import scene_env
    clean_url, getter, fb = check_url(url), (fetch or scene_env._get_json), ("templates_registry" if registry is not None else "offline_profile")
    try:
        stats = getter(clean_url.rstrip("/") + "/system_stats", timeout)
        info = getter(clean_url.rstrip("/") + "/object_info", timeout)
        if not isinstance(info, dict):
            raise ValueError("invalid /object_info payload")
    except (OSError, ValueError, urllib.error.URLError, TimeoutError) as exc:
        return {"online": False, "schema_ok": True, "fallback": fb, "url": clean_url, "comfyui_version": None,
                "checked_classes": [], "errors": [], "warnings": [f"ComfyUI offline ({type(exc).__name__}); fell back to {fb}."]}
    system = stats.get("system") if isinstance(stats, dict) and isinstance(stats.get("system"), dict) else {}
    safe = scene_env._check_safe_flags(system.get("argv"))
    errors: list[str] = [] if safe["ok"] else [f"forbidden ComfyUI flags: {', '.join(safe['forbidden_found'])}"]
    checked: set[str] = set()
    for aid, graph in (graphs or {}).items():
        if not isinstance(graph, dict):
            continue
        if "style" in graph:
            checked.add("CrackStyleEngine")
            try:
                engine_contract(info, graph)
            except ComfyUnavailable as exc:
                errors.append(f"{aid}: {exc}")
            continue
        for nid, node in graph.items():
            if not isinstance(node, dict) or "class_type" not in node:
                continue
            checked.add(cls_name := str(node["class_type"]))
            if not isinstance(spec := info.get(cls_name), dict):
                errors.append(f"{aid}.{nid}: ComfyUI missing node class {cls_name}")
            elif isinstance(req := ((spec.get("input") or {}).get("required") or {}), dict) and (
                missing := sorted(set(req) - set((node.get("inputs") or {}).keys()))
            ):
                errors.append(f"{aid}.{nid} ({cls_name}): missing required inputs {missing}")
    return {"online": True, "schema_ok": not errors, "fallback": None, "url": clean_url,
            "comfyui_version": system.get("comfyui_version"), "safe_flags": safe,
            "checked_classes": sorted(checked), "errors": errors, "warnings": []}


def _emit(result: dict, out: Path | None = None) -> None:
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if out is not None:
        core_io.atomic_write_text(out, text + "\n")
    print(text)


def _run(handler, args) -> int:
    """Map studio exceptions to exit codes: 3 ComfyUI unavailable, 1 render or plate failure, 2 bad input."""
    try:
        result, code = handler(args)
    except ComfyUnavailable as exc:
        result, code = {"ok": False, "error": str(exc)}, 3
    except (RenderFailed, GraphConflictError, PlateSignatureError, AssertionError) as exc:
        result, code = {"ok": False, "error": str(exc)}, 1
    except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        result, code = {"ok": False, "error": str(exc)}, 2
    _emit(result, getattr(args, "out_report", None))
    return code


def _guard(a):
    source = json.loads(a.graph.read_text(encoding="utf-8-sig"))
    result = validate_and_guard_anima_graph(
        source, a.template_profile, strict=a.strict, shot_kind=a.shot_kind, steps=a.steps,
        unskipped_final_steps=a.unskipped_final_steps, models_root=a.models_root,
        template_id=a.template_id, allow_candidates=a.allow_candidates)
    if a.out:
        core_io.atomic_write_text(a.out, json.dumps(result.get("graph", result["cfg"]), ensure_ascii=False, indent=2))
    return result, 0 if result["ok"] else 1


def _preflight(a):
    from misen.scene_env import preflight

    rig = _load_rig()
    profile = resolve_profile(a.template_profile) if a.template_profile else None
    result = preflight(url=check_url(comfy_api_url(a.url)), visual_python=rig.tool("visual_python"),
                       comfy_root=resolve_comfy_root(a.comfy_root), models=models_roots(a.models_root),
                       profile=profile)
    return result, 0 if result["ok"] else 1


def _ring0_fallback_registry(plan: dict) -> tuple[dict, dict]:
    """Build a standalone Ring 0 registry from template profiles when no ComfyUI registry exists."""
    templates: dict[str, dict] = {}
    updated_assets: list[dict] = []
    for asset in plan["assets"]:
        item = dict(asset)
        tpl = item["template"]
        profile = resolve_profile(tpl)
        reg_keys = [k for k in profile.get("registry_template_keys") or [] if k]
        reg_key = reg_keys[0] if reg_keys else (template_in_profile(profile, tpl) or profile["profile_id"])
        templates.setdefault(reg_key, {
            "backend": profile.get("backend", "anima"),
            "base_checkpoint": profile["base_checkpoint"],
            "unet": profile["base_checkpoint"],
            "trig": ", ".join(profile.get("mandatory_style_triggers") or []),
            "neg_style": "",
            "loras": [(entry["name"], float(entry.get("weight", 1.0))) for entry in profile.get("style_loras", [])],
        })
        if not item.get("pipeline"):
            default_recipe = (profile.get("pipelines") or {}).get("default")
            short = template_in_profile(profile, tpl)
            if (
                isinstance(default_recipe, dict)
                and short in default_recipe.get("template_ids", [])
                and not item.get("anchors")
                and (pipeline_mode(item) != "duo" or item.get("regions"))
            ):
                item["pipeline"] = "default"
        updated_assets.append(item)
    registry = {
        "default_clip": "qwen_3_4b.safetensors",
        "default_clip_type": "qwen_image",
        "default_vae": "ae.safetensors",
        "default_snapref_adapter": "snapref_adapter.safetensors",
        "templates": templates,
        "speed_tiers": {
            "Pure_10s": {"turbo": False},
            "Master_2K_Pure": {"turbo": False},
            "Flash_4s": {"turbo": True},
            "Master_2K_Fast": {"turbo": True},
        },
        "aspect_ratios": {"2:3": {}, "3:2": {}, "16:9": {}, "1:1": {}},
    }
    return registry, {**plan, "assets": updated_assets}


def _plan(a):
    plan, base = load_plan(a.plan)
    if a.registry is not None or resolve_comfy_root(a.comfy_root) is not None:
        registry = load_engine_registry(registry_path(registry=a.registry, comfy_root=a.comfy_root))
    else:
        registry, plan = _ring0_fallback_registry(plan)
    result = dry_run_graphs(plan, base, a.phase, registry)
    if getattr(a, "probe_server", False):
        probe = probe_comfy_server_schema(comfy_api_url(getattr(a, "url", None)), graphs=result["graphs"], registry=registry)
        result["server_probe"] = probe
        result["warnings"] = list(result.get("warnings", [])) + list(probe.get("warnings", []))
        if probe["online"] and not probe["schema_ok"]:
            result["ok"] = False
            result["errors"] = probe["errors"]
            return result, 1
    return result, 0


def _studio(a):
    plan, base = load_plan(a.plan)
    url = check_url(comfy_api_url(a.url))
    registry = load_engine_registry(registry_path(registry=a.registry, comfy_root=a.comfy_root))
    dry = dry_run_graphs(plan, base, a.phase, registry)
    probe = probe_comfy_server_schema(url, graphs=dry["graphs"], registry=registry)
    if probe["online"] and not probe["schema_ok"]:
        raise ComfyUnavailable("; ".join(probe["errors"]))
    queue = sort_batch_queue(plan["assets"], a.phase)
    qa_path = a.qa_receipt or batch_output_dir(a.plan) / "qa" / "reroll_queue.json"
    return asyncio.run(_run_remote(url, a.plan, plan, queue, registry, base, a.phase, a.resume, qa_path)), 0


def _composite(a):
    colors = [tuple(int(v) for v in c.split(",")) for c in a.foreground_color or []]
    if any(len(c) != 3 for c in colors):
        raise ValueError("--foreground-color needs R,G,B")
    receipt = composite_character_onto_signed_plate(
        a.plate, a.character, a.mask, stage_manifest_path=a.stage_manifest, pass4_object_id_path=a.object_id,
        foreground_object_colors=colors, pass5_contact_ao_path=a.contact_ao, seam_feather_px=a.feather,
        contact_ao_strength=a.ao_strength, out_path=a.out)
    return receipt, 0


def _inpaint_check(a):
    crop = [int(v) for v in a.crop.split(",")] if a.crop else None
    if crop is not None and len(crop) != 4:
        raise ValueError("--crop needs x0,y0,x1,y1")
    result = verify_inpaint_stitch(a.original, a.result, a.mask, crop_box=crop, passes_used=a.passes)
    return result, 0 if result["ok"] else 1


def _encode_webp(a):
    data, receipt = encode_webp(a.input, max_bytes=a.max_bytes)
    if a.require_lossless and receipt["webp_codec"] != "VP8L":
        return {"ok": False, "out_path": None, "error": "lossless VP8L exceeds the byte cap; nothing was written. "
                "Lower this cut's detail and render again at full resolution.", **receipt}, 1
    out = a.out or a.input.with_suffix(".webp")
    core_io.atomic_write_bytes(out, data)
    return {"ok": True, "out_path": str(out), **receipt}, 0


def _typeset(a):
    from misen.typeset import compose_poster_cover

    size = None
    if a.size:
        width, _, height = a.size.lower().partition("x")
        size = (int(width), int(height))
    options = {
        "size": size,
        "preset": a.preset,
        "badge": a.badge,
        "font_role": a.font_role,
        "require_lossless": not a.allow_lossy,
        "allow_ui_overlap": getattr(a, "allow_ui_overlap", False),
    }
    if a.plan is None:
        if a.image is None or a.title is None or a.out is None:
            raise ValueError("typeset needs --image, --title and --out, or --plan")
        return compose_poster_cover(a.image, a.title, a.out, **options), 0
    plan, base = load_plan(a.plan)
    out = batch_output_dir(a.plan)
    posters = []
    for asset in sort_batch_queue(plan["assets"], a.phase):
        if asset.get("kind") != "cover":
            continue
        aid = asset["asset_id"]
        title = a.title or asset.get("poster_title", plan.get("title", ""))
        source = base / asset["poster_source"] if asset.get("poster_source") else out / (aid + ".webp")
        output = out / "posters" / (aid + ".png")
        compose_poster_cover(source, title, output, **options)
        posters.append(str(output))
    if not posters:
        raise RenderFailed("선택한 Gate에 포스터 표지가 없습니다.")
    return {"ok": True, "posters": posters}, 0


def register(cli) -> None:
    group = cli.group("scene", "Scene studio: graph guards, batch render, compositing, WebP delivery, typesetting, QA")

    def command(name: str, help_text: str, handler, *, visual: bool):
        parser = group.add_parser(name, help=help_text, description=help_text)
        parser.set_defaults(func=lambda args: _run(handler, args), visual=visual)
        return parser

    guard = command("guard", "run the seven Anima custom-node conflict guards on a graph or cfg", _guard, visual=False)
    guard.add_argument("--graph", type=Path, required=True, help="ComfyUI API graph JSON or declarative cfg JSON")
    guard.add_argument("--template-profile", required=True, help="profile id, template id or profile JSON")
    guard.add_argument("--template-id")
    guard.add_argument("--shot-kind", choices=("1p", "2p", "empty_3d"))
    guard.add_argument("--steps", type=int)
    guard.add_argument("--unskipped-final-steps", type=int)
    guard.add_argument("--models-root", type=Path)
    guard.add_argument("--allow-candidates", action="store_true",
                       help="Stage-0 calibration: allow the PixelDecoder candidate instead of the VAE + Lanczos lock")
    guard.add_argument("--strict", action="store_true")
    guard.add_argument("--out", type=Path, help="write the repaired graph or cfg here")

    def plan_args(parser, *, required=True):
        parser.add_argument("--plan", type=Path, required=required, help="compiled matrix_plan.json")
        parser.add_argument("--phase", choices=("gate_a", "gate_b"), required=required)

    def engine_args(parser):
        parser.add_argument("--comfy-root", type=Path, help="ComfyUI instance folder (default: $COMFY_ROOT, then rig)")
        parser.add_argument("--registry", type=Path, help="templates_registry.json (default: under the ComfyUI root)")
        parser.add_argument("--out", dest="out_report", type=Path, help="write the JSON report here")

    plan = command("plan", "build the batch graphs for a phase without rendering", _plan, visual=False)
    plan_args(plan)
    engine_args(plan)
    plan.add_argument("--probe-server", action="store_true",
                      help="probe live ComfyUI /system_stats and /object_info, falling back cleanly offline")
    plan.add_argument("--url", help="ComfyUI API URL for --probe-server (default: rig comfy.api_url)")

    studio = command("studio", "render a plan phase against the ComfyUI API", _studio, visual=True)
    plan_args(studio)
    engine_args(studio)
    studio.add_argument("--url", help="ComfyUI API URL (default: rig comfy.api_url)")
    studio.add_argument("--resume", action="store_true")
    studio.add_argument("--qa-receipt", type=Path, help="QA receipt JSON (default: <out>/qa/reroll_queue.json)")

    composite = command("composite", "composite a character onto a signed 3D color plate", _composite, visual=True)
    composite.add_argument("--plate", type=Path, required=True, help="pass1_color_plate.png")
    composite.add_argument("--character", type=Path, required=True, help="character render (RGB or RGBA)")
    composite.add_argument("--mask", type=Path, required=True, help="character mask (white = character)")
    composite.add_argument("--stage-manifest", type=Path, help="stage_plate_manifest.json to verify the plate")
    composite.add_argument("--object-id", type=Path, help="pass4_object_id.png")
    composite.add_argument("--foreground-color", action="append", help="R,G,B of a foreground occluder (repeat)")
    composite.add_argument("--contact-ao", type=Path, help="pass5_contact_ao.png")
    composite.add_argument("--feather", type=int, default=3)
    composite.add_argument("--ao-strength", type=float, default=0.35)
    composite.add_argument("--out", type=Path, required=True)

    inpaint = command("inpaint-check", "verify a one-pass crop inpaint stitch", _inpaint_check, visual=True)
    inpaint.add_argument("--original", type=Path, required=True)
    inpaint.add_argument("--result", type=Path, required=True)
    inpaint.add_argument("--mask", type=Path, required=True, help="white = edited, black = preserved")
    inpaint.add_argument("--crop", help="x0,y0,x1,y1 crop box used for the inpaint")
    inpaint.add_argument("--passes", type=int, default=1)

    webp = command("encode-webp", "encode a delivery WebP: lossless VP8L under the byte cap", _encode_webp, visual=True)
    webp.add_argument("--input", type=Path, required=True)
    webp.add_argument("--out", type=Path, help="default: input with .webp suffix")
    webp.add_argument("--max-bytes", type=int, default=MAX_WEBP_BYTES)
    webp.add_argument("--require-lossless", action="store_true",
                      help="delivery gate: exit 1 and write nothing unless the result is lossless VP8L")

    preflight = command("preflight", "check ComfyUI, the studio node, Python modules and model roots",
                        _preflight, visual=False)
    preflight.add_argument("--url", help="ComfyUI API URL (default: rig comfy.api_url)")
    preflight.add_argument("--comfy-root", type=Path, help="ComfyUI instance folder (default: $COMFY_ROOT, then rig)")
    preflight.add_argument("--models-root", type=Path)
    preflight.add_argument("--template-profile", help="also compare this profile's measured environment")
    preflight.add_argument("--out", dest="out_report", type=Path, help="write the JSON report here")

    typeset = command("typeset", "typeset the cover title on the final delivery master", _typeset, visual=True)
    typeset.add_argument("--image", type=Path, help="delivery master image")
    typeset.add_argument("--title")
    typeset.add_argument("--out", type=Path, help="poster output (.png or .webp)")
    typeset.add_argument("--size", help="WxH, 2:3 (default: master width)")
    typeset.add_argument("--preset", default="default_cream",
                         help="preset name (default_cream, playful_pop, cool_editorial, noir_gold) or JSON file path")
    typeset.add_argument("--badge", help="optional pill badge text above the title")
    typeset.add_argument("--font-role", choices=("title_bold", "title_playful", "title_round", "title_heavy", "body"),
                         help="override the preset font role")
    typeset.add_argument("--allow-lossy", action="store_true",
                         help="allow lossy VP8 fallback when lossless VP8L exceeds the WebP byte cap")
    typeset.add_argument("--allow-ui-overlap", action="store_true",
                         help="allow title/badge intrusion into the right-17%% mobile UI overlay zone")
    plan_args(typeset, required=False)
