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
- **Поддержка Windows**: единый кроссплатформенный инсталлер `install.py`
  (stdlib, `python install.py` на macOS/Linux/Windows, `--comfyui`, `--check`,
  докачка моделей через Range-запросы) вместо `install.sh`; `mcp/setup.py`
  вместо `mcp/setup.sh`. Поиск python ComfyUI понимает `venv\Scripts`,
  `.venv\Scripts` и portable `python_embeded`.
- Автопоиск Blender на Windows (`Program Files\Blender Foundation\...`) в
  `postprocess.py`.
- CI-матрица Ubuntu + Windows.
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

### Исправлено
- `mcp/setup.py`: `--python` / `$PYTHON` теперь действительно определяет базовый
  интерпретатор для создания venv; `--check` проверяет установленный mcp SDK.
- `install.py`: модели с несовпадением sha256 перекачиваются заново; устаревший
  `.part` при HTTP 416 — самолечение и старт с нуля; переименование через
  `os.replace` (Windows); `--check` завершается с ошибкой при отсутствующих
  или битых моделях.
- Автопоиск Blender на Windows: корректная сортировка версий и `Program Files (x86)`.
