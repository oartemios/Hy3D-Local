# Changelog

Формат — [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/),
версионирование — [Semantic Versioning](https://semver.org/lang/ru/).

## [0.2.0] — 2026-11-26

### Добавлено
- Ремеш в квады (`scripts/remesh.py`): QuadriFlow + voxel-резерв, `--unwrap`.
- Валидатор игровых ассетов (`scripts/validate_asset.py`): топология, UV,
  материалы, scale/origin, скиннинг; JSON-отчёт, коды возврата.
- Освобождение памяти ComfyUI: `free_memory` в MCP и `cli.py free`.
- Live-прогресс генерации по WebSocket (этап, шаг/всего, оценка процента).
- MCP-сервер: 11 инструментов, двухфазные длинные задачи, копирование в проект.
- Замеры времени и воспроизводимость (фиксация коммита, sha256, патч).

## [0.1.0] — 2026-11-24

### Добавлено
- Локальный пайплайн текст/картинка → GLB: ComfyUI-граф `Hy3D_Unified`
  (SDXL-концепт, rembg, Hunyuan3D-2 mini, экспорт 40k граней).
- RU-промпты через встроенный переводчик (Opus-MT) в нодах `Hy3DPromptTranslate`.
- CLI и MCP-сервер для генерации из других проектов.
- Патч wrapper'а для mini-модели (512 латентов), `install.sh --check`.

### Исправлено
- `install.sh --check` больше не трогает git-состояние и не скачивает модели.

## [Unreleased]

### Добавлено
- Юнит-тесты ядра (37) и MCP-хендшейк-тест; GitHub Actions CI.
- `scripts/smoke_test.py` — end-to-end смоук против живого ComfyUI.
- `cli.py --version`; `hy3d_local_version` в `server_status`; `CHANGELOG.md`;
  зафиксированные версии зависимостей в `mcp/requirements.lock`.
- Документация: дубли MCP-процессов после reload клиента, раздел «Разработка и тесты».
- `scripts/normalize_asset.py`: масштаб в метры, yaw, pivot в центр основания,
  apply transforms, сварка/чистка, опциональные триангуляция и развёртка.
- `scripts/lod.py`: LOD1–3 через Decimate с сохранением UV; имена `*_LOD1`,
  режимы `--split` (файл на уровень) и отказ на скинутом мешe.
- `scripts/collision.py`: convex hull (`UCX_<Name>_00` / `<Name>_Col`) или
  simplified-прокси, бюджет граней, `--embed` в файл ассета.
- Валидатор: поля `fix`/`fix_mode` (auto/manual/fatal) у каждой упавшей
  проверки и машиночитаемый `fix_plan` ordered-шагов.
- `scripts/postprocess.py`: цикл validate → plan → fix → revalidate (≤2
  итерации); отчёт fixed/steps/remaining. 10 юнит-тестов планировщика.
- `scripts/bake_maps.py`: запекание Normal/AO/Curvature/ORM с HP на LP
  (selected-to-active, Cycles CPU); cage/ray как доли от bbox, margin 16 px,
  AO-денуаз OIDN через композитор (`--denoise`), ORM = R:AO + G:roughness +
  B:metalness. 12 юнит-тестов чистых функций.
- `docs/bake-timing.md`: замер бюджета bake (M1, CPU): 5.3 с @1k, 35.3 с @2k
  худший случай; риск этапа 2 «bake медленный» закрыт, бюджет < 45 с.
- `scripts/texture_project.py` переписан: проекция референса на HP → vertex
  colors → EMIT-bake перенос на LP (seam-развёртка, margin 16 px);
  de-lighting masked blur с сохранением средней яркости; опции `--delight`,
  `--unwrap seams|smart|none`, `--normal-map`, `--orm-map` — на выходе GLB
  с baseColor+normal+ORM за один вызов (цепочка проверена на фонаре).
  13 юнит-тестов чистых функций.
