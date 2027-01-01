# Anima 7 Custom-Node Conflict Guards (`scene guard`)

```text
python "<skill_dir>/scripts/misen.py" scene guard --graph g.json --template-profile <id> [--strict] [--allow-candidates] [--out fixed.json]
```

## Seven Deterministic Guards (`misen/studio_graph.py`)

| Guard | Conflict Invariant | Auto-Repair (`--strict` raises `GraphConflictError`) |
|---:|---|---|
| 1 | `Anima-NAG` cannot coexist with `RefAdapter v2` / `SnapRef` | Strip NAG, rewire `MODEL` link |
| 2 | `ref_guidance > 1.0` requires `ref_end <= 0.60` + `>= 2` unskipped tail steps under PixelDecoder (`1p` default `1.0`) | Clamp `ref_end`; block unverified Spectrum tail |
| 3 | `mod_w_profile = off` when RefAdapter active or profile sets `off`; pure LoRA rewrites `step_i14 -> step_i8_skip27` | Rewrite `mod_w_profile` across modulation/Spectrum nodes |
| 4 | `PixelDecoder x2` forbids `> 1` spatial `ConditioningSetArea`/`SetMask` regions (use 3D `shift_x` + LLLite) | Lock decode to `VAEDecode + Lanczos 2K` |
| 5 | Wrapper order `model -> template_lora -> ref_adapter -> anima_lllite -> pixel_head_tap -> spectrum -> pixel_decode`; LLLite `preserve_wrapper=True`, `end_percent <= 0.45`; `EasyCache=False`; `adaptive_smc_alpha=0.2` | Reorder linear wrapper chain, clamp params, bypass EasyCache |
| 6 | 8 GB sequential VRAM lock: `anima_3dpose_outline_7000.safetensors` present + `0` Blender / foreign CUDA / extra Python CUDA processes | Hard block (never auto-fixed) |
| 7 | Only nodes in `profile.verified_capabilities`; production locks to `vae_lanczos_2k` (`VAEDecode + Lanczos 2K`, 24/24 QA vs 16/24 PixelDecoder noise) | Detach unverified nodes; allow PixelDecoder only with `--allow-candidates` |

## NEVER

- Ship `PixelDecoder x2` in production, hand-edit graphs around `guard`, or run concurrent CUDA processes on an 8 GB GPU.
