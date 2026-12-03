# Bake timing budget (stage 2 measurements)

Measured 2026-12-02 on Apple M1 (8 cores, 16 GB), Blender 5.2.0 LTS,
Cycles **CPU**, selected-to-active HP (40k tris, `chest_local.glb`) ->
LP (5414 quads, QuadriFlow + Smart UV, remesh takes 3.3 s).
Cage extrusion 0.05 x bbox, ray distance 0.2 x bbox, margin 16 px.

| Config | Normal | AO | Curvature | Total script | Peak RSS |
|---|---|---|---|---|---|
| 1024^2, AO 16 samples | 0.31 s | 2.11 s | 0.69 s | **3.2 s** | 567 MB |
| 1024^2, AO 32 samples (bake_maps default) | 0.29 s | 3.94 s | 0.69 s | **5.3 s** | 705 MB |
| 1024^2, AO 32 + OIDN denoise | 0.29 s | 4.23 s | 0.69 s | **5.6 s** | 873 MB |
| 2048^2, AO 64 + OIDN denoise (`hq`) | 0.95 s | 30.5 s | 2.5 s | **35.3 s** | 2.2 GB |
| 1024^2, AO 4 samples | — | 0.77 s | — | 0.9 s | 550 MB |

AO scales ~ linearly with pixels x samples. The roadmap risk "CPU bake may
exceed 90 s per asset" is closed: the full map set costs 5 s at 1k and 35 s
at 2k worst case. Stage 2 budget is tightened to **< 45 s per asset at 2k**.

Findings that shaped `scripts/bake_maps.py`:

- `scene.cycles.use_denoising` is **ignored during baking** (byte-identical
  output with and without, verified by hash). AO denoising is a separate
  compositor pass (OpenImageDenoise node): +0.3 s at 1024^2.
- Curvature via Geometry->Pointiness emission on the HP and an `EMIT` bake
  costs 0.7 s at 1k - cheaper than any ML approach, no CUDA needed.
- 16 AO samples show visible noise; 32 at 1k (or 16 + denoise) is enough for
  props; `hq` preset uses 64 at 2k.
- Black holes in AO are ray misses on thin/deep features, not noise: fixed by
  `--cage-scale` / `--ray-scale`, not by samples. Defaults stay 0.05 / 0.2;
  prop-class assets may need ray 0.3.
