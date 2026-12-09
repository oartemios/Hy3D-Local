# Hy3D Local — генерация 3D-моделей из картинок на своём компьютере

Воспроизводимый локальный конвейер **image → 3D** на Hunyuan3D-2 mini внутри ComfyUI.
Без облака, без кредитов и без LLM в рантайме: весь путь — один граф и одна кнопка.

```
промпт (RU/EN) ──► SDXL (концепт-картинка) ──► rembg + кроп 518²
                                                      │
      GLB + интерактивное 3D-превью ◄── Hunyuan3D-2 mini (30 шагов)
```

![пример: рюкзак, сгенерированный из русского промпта](docs/preview_backpack.png)

## Что умеет

- Текст → картинка → **3D-меш** (GLB) полностью локально.
- Своя картинка → 3D (фон снимается автоматически).
- Промпты **по-русски**: локальный переводчик RU→EN встроен в граф.
- Интерактивный просмотр модели прямо в канвасе ComfyUI (нода Preview3D).
- Выход: `output/3D/*.glb`, 40 000 полигонов, watertight-меш.
- **MCP-сервер и CLI**: генерация из другого проекта, файл сразу в его папке,
  live-прогресс по этапам и шагам.
- **Пост-обработка локально**: ремеш в квады, валидация ассета, освобождение
  памяти ComfyUI — без облака и платных аддонов.

## Требования

| Компонент | Проверено на |
|---|---|
| ComfyUI | 0.26.0, Python 3.11.15, PyTorch 2.12.1 |
| Железо | Mac (Apple Silicon, MPS, 16 ГБ unified) — тесты ниже; Linux и Windows + NVIDIA (CUDA) тоже поддерживаются |
| Диск | ~12 ГБ на модели |
| Blender | 4.x/5.x — для `.blend`, превью, ремеша, валидации и текстур (сама генерация работает без него) |

Установка одинакова на всех трёх ОС: один скрипт `install.py`, только stdlib.

## Установка

```bash
git clone https://github.com/oartemios/Hy3D-Local.git hy3d-local
cd hy3d-local
python install.py                       # ComfyUI по умолчанию: ~/ComfyUI
# или: python install.py --comfyui /path/to/ComfyUI
```

На Windows — то же самое в PowerShell или cmd (`py` — стандартный лаунчер):

```powershell
py install.py --comfyui C:\path\to\ComfyUI
```

Скрипт идемпотентен: ставит wrapper на зафиксированный коммит, применяет патч,
качает две модели (~10.7 ГБ, с докачкой при обрыве), кладёт граф в библиотеку workflow.
Проверить уже установленное без изменений: `python install.py --check`.

Затем перезапустите ComfyUI → `Workflows → Hy3D_Unified`.

При первом запуске графа автоматически скачаются ещё два небольших файла:
u2net для rembg (~176 МБ) и модель перевода RU→EN (~300 МБ).

## Использование

1. Откройте `Hy3D_Unified` в ComfyUI.
2. Пишите промпт **по-русски** в ноде `2 · ПРОМПТ (RU/EN)` (негатив — `3 · НЕГАТИВ`).
3. `Cmd+Enter` (Mac) / `Ctrl+Enter`. Готово: GLB в `output/3D/`, модель — в ноде `14 · 3D PREVIEW`.

**Своя картинка вместо генерации:** размьютьте `LoadImage` (Ctrl+M) и выберите файл;
ветку SDXL (ноды `1–6`) замьютьте, чтобы не тратить время.

## Из других проектов: MCP-сервер

Для генерации без канваса — из другого репозитория, агента или скрипта — есть
MCP-сервер на Python в `mcp/`. Он ходит в запущенный ComfyUI по HTTP и умеет
класть готовый GLB прямо в папку вызывающего проекта.

```bash
cd hy3d-local/mcp
python setup.py         # venv + mcp SDK + проверка ComfyUI (Windows: py setup.py)
```

Подключение в `~/.config/opencode/opencode.json` (или в конфиг конкретного проекта);
`setup.py` в конце печатает готовый сниппет с правильным путём к python вашего venv
(`.venv/bin/python` на Unix, `.venv\Scripts\python.exe` на Windows):

```json
{
  "mcp": {
    "hy3d": {
      "type": "local",
      "command": [
        "/absolute/path/to/hy3d-local/mcp/.venv/bin/python",
        "/absolute/path/to/hy3d-local/mcp/server.py"
      ],
      "enabled": true,
      "environment": { "HY3D_COMFYUI_URL": "http://127.0.0.1:8188" }
    }
  }
}
```

Инструменты: `generate_3d` (текст → GLB, по-русски можно), `generate_3d_from_image`,
`start_*` + `job_status`/`wait_for_job` для длинных задач, `cancel_job`,
`copy_result`, `list_outputs`, `server_status`, `free_memory` (выгрузить модели
и освободить RAM без перезапуска ComfyUI). Длинные вызовы отдают live-прогресс:
этап, шаг/всего и оценку процента. Полное описание и примеры —
[`mcp/README.md`](mcp/README.md).

```bash
# то же без MCP, для CI и отладки (нужен venv из setup.py)
python mcp/cli.py generate "фонарь со стеклом" -o ./lantern.glb
```

На Windows вместо `python` — путь к venv: `mcp\.venv\Scripts\python.exe mcp\cli.py generate ...`

## Замеры (Mac, MPS, 16 ГБ)

| Этап | Сундук | Фонарь | Рюкзак (RU-промпт) |
|---|---|---|---|
| Концепт-картинка (SDXL, 6 шагов) | 3:03 | 4:14 | ~4:00 |
| Подготовка референса | 0:50 | 0:09 | в графе |
| **3D-меш** (30 шагов) | 3:21 | 2:46 | ~2:00 |
| **Полный цикл** | 13:33* | 10:00 | **5:53** |

\* с установкой и правками; «чистый» повтор — около 6.5 минут.

## На более мощных машинах

Всё меняется прямо в канвасе ComfyUI — код править не нужно. Влияние на качество по убыванию:
`octree_resolution` → модель геометрии → `steps` → `max_facenum`.

### Полная модель вместо mini

```bash
curl -L -o models/diffusion_models/hunyuan3d-dit-v2-0-fp16.safetensors \
  https://huggingface.co/Kijai/Hunyuan3D-2_safetensors/resolve/main/hunyuan3d-dit-v2-0-fp16.safetensors
```

Затем в ноде `9 · Hunyuan3D model` выберите `hunyuan3d-dit-v2-0-fp16.safetensors` (4.9 ГБ, 1.3B).
Патч совместим с обеими моделями: число латентов берётся из VAE (512 у mini, 3072 у полной).

Готовый вариант настроек: **`workflows/Hy3D_Unified_hq.json`** — полная модель, 50 шагов,
octree 512, 100 000 граней. Загрузите его вместо обычного графа.

> Скачайте модель **до** открытия HQ-графа: ComfyUI не принимает неизвестное значение в
> выпадающем списке моделей, и нода `9 · Hunyuan3D model` подсветится красным. После
> скачивания достаточно выбрать модель в списке (или перезагрузить граф).

### Параметры

| Параметр | Нода | Дефолт | Максимум смысла | Что даёт / цена |
|---|---|---|---|---|
| `octree_resolution` | `11 · Mesh decode` | 256 | 384 / 512 / 768 | главный рычаг детализации; время и RAM растут ~кубически |
| `steps` | `10 · Mesh diffusion` | 30 | 50 | чище поверхность, +70% времени |
| `max_facenum` | `12 · Cleanup` | 40 000 | 100k–300k | больше полигонов в GLB — для рендера/печати |
| `num_chunks` | `11 · Mesh decode` | 4 000 | 8 000–20 000 | быстрее декод при достаточной RAM |
| `smooth_normals` | `12 · Cleanup` | false | true | мягче затенение |
| `attention_mode` | `9 · Loader` | `sdpa` | `sageattn` | только CUDA, быстрее |
| torch.compile | нода `Hy3DTorchCompileSettings` → лоадер | — | — | CUDA + Triton, ускорение после прогрева |

После правок сохраните граф (`Cmd+S`), иначе изменения останутся только в сессии.

### Ориентиры по памяти

| Конфиг | Память | Время (ориентир) |
|---|---|---|
| mini, 256, 40k граней | 6–8 ГБ | 2:45–3:30 (MPS, 16 ГБ) |
| mini, 384, 100k граней | 10–12 ГБ | ×1.5–2 |
| full, 384, 50 шагов | 12–16 ГБ | ×2–3 к mini |
| full, 512, 200k граней | 20+ ГБ | ×3–4; на CUDA 24 ГБ — минуты |

Числа — ориентиры: замеры на MPS плюс объём весов (full 4.9 ГБ + DINOv2 2.2 ГБ + VAE + активации).
На NVIDIA с CUDA всё заметно быстрее, особенно декодирование.

После прогона ComfyUI держит модели резидентными (4–6 ГБ, пик до 16 ГБ). Если
нужна память — выгрузить без перезапуска: `python mcp/cli.py free` (из venv,
см. выше) или `POST /free {"unload_models": true, "free_memory": true}`. Следующий запуск
будет холодным.

### Мультивиды и текстуры (продвинутое)

- **Multi-view**: нода `Hy3DGenerateMeshMultiView` + модель `tencent/Hunyuan3D-2mv`
  (subfolder `hunyuan3d-dit-v2-mv-turbo`). 2–4 согласованных вида (front/left/back/right)
  дают точную геометрию асимметричных объектов вместо догадок.
- **Текстуры — только CUDA.** Цепочка нод wrapper'а:
  `DownloadAndLoadHy3DPaintModel` → `Hy3DRenderMultiView` → `Hy3DSampleMultiView` →
  `Hy3DBakeFromMultiview` → `Hy3DApplyTexture`. Требуется собрать `custom_rasterizer`
  (инструкция в readme wrapper'а; для Windows есть готовые wheel'ы).

## Пост-обработка: ремеш и валидация

### Ремеш под риггинг и текстуры

Hunyuan отдаёт triangle soup: 40 000 треугольников, watertight, без UV. Для
авто-весов и внятной развёртки нужна квадровая топология. Всё делается локально,
без аддонов, одним скриптом (Blender 3.6+ / проверено на 5.2):

```bash
blender -b -P scripts/remesh.py -- chest_local.glb chest_6k.glb --faces 6000
blender -b -P scripts/remesh.py -- hero.glb hero_12k.glb --faces 12000 --unwrap
blender -b -P scripts/remesh.py -- chest_local.glb chest_voxel.glb --method voxel
```

По умолчанию: чистка (merge by distance + delete loose + recalc normals) →
QuadriFlow → заливка дырок → smooth → GLB. Если QuadriFlow отказывается от меша
(частая ошибка «needs to be manifold…» на AI-моделях), скрипт сам делает voxel
pre-pass и повторяет; в крайнем случае остаётся voxel-результат.

| Метод | 40k → 6k, M-series | Плюсы | Минусы |
|---|---|---|---|
| QuadriFlow | ~2–3 с | равномерные квады, форма сохраняется | теряет мелкие детали (заклёпки, тонкие ремни) |
| Voxel remesh | ~0,2 с | моментально, всегда manifold, квады | скругляет углы, «пластилиновый» вид |
| Decimate | <1 с | сохраняет силуэт лучше всего | остаются треугольники, топология не для риггинга |

Практика: ремеш **до** UV и текстур (он уничтожает UV и vertex colors). Для
риггинга персонажей берите 10–15k, для пропсов 6–8k; если тонкие ремни/трубки
важны для рендера — оставляйте исходный меш, а ремеш используйте только для
скиннинга. `--unwrap` даёт быстрый Smart UV Project; для продакшена швы и
texel density всё равно раскладываются вручную.

### Валидация ассета

Проверка того, что обычно ломает импорт в движок — топология, UV, материалы,
масштаб, скиннинг. Работает headless, отдаёт JSON и код возврата:

```bash
blender -b -P scripts/validate_asset.py -- model.glb
blender -b -P scripts/validate_asset.py -- model.glb \
  --strict --max-tris 60000 --target-height 1.8 --json report.json
```

Что проверяется: manifold/watertight, zero-area faces, loose и split vertices,
число островов, направление нормалей, бюджет треугольников, UV (наличие,
выход за 0..1, нулевая площадь), материалы и текстуры (пропавшие файлы,
размер), не применённый scale, origin не в основании, арматура и веса
(невесомые вершины, >4 влияний, ненормализованные суммы). Всё остальное —
в `stats` отчёта.

Каждая упавшая проверка помечена `fix` (что сделать) и `fix_mode`: `auto` —
чинится скриптом (шаг `normalize`/`remesh`/`unwrap`), `manual` — нужен
человек, `fatal` — не чинится. Из auto-шагов собирается `fix_plan` —
машиночитаемый план починки для `postprocess.py`.

Нюанс: glTF разбивает вершины по UV/normal seams, поэтому топология считается
на сваренной копии — иначе любой текстурированный меш выглядит как 40 000
островов. Квады после glTF-экспорта не восстановить: `--expect-quads` имеет
смысл только для OBJ или данных до экспорта.

Код возврата: `0` — ок, `1` — ошибки (или предупреждения с `--strict`),
`2` — сбой валидатора. Машинный отчёт печатается строкой
`VALIDATION_RESULT <json>` и/или в `--json <файл>`.

### Детерминированные фиксеры

Три скрипта чинят то, что валидатор помечает `fix_mode: auto`:

```bash
# масштаб в метры, оси, pivot в центр основания, apply transforms, чистка
blender -b -P scripts/normalize_asset.py -- in.glb out.glb \
  --target-height 0.8 --weld-dist 1e-4 --unwrap

# LOD1–3 через Decimate (UV сохраняются), имена *_LOD1..3
blender -b -P scripts/lod.py -- out.glb out_lods.glb --levels 3
blender -b -P scripts/lod.py -- out.glb lods/ --split   # файл на уровень

# коллизии: UCX_<Name>_00 (UE) или <Name>_Col (Unity)
blender -b -P scripts/collision.py -- out.glb collision.glb --naming ue
blender -b -P scripts/collision.py -- out.glb with_col.glb --embed --max-faces 64
```

`normalize_asset.py` попутно убирает loose/zero-area граней, пересчитывает
нормали наружу, объединяет части (кроме скинутых), удаляет мусорные объекты;
`--triangulate` — если движок хочет только треугольники. `lod.py` отказывается
работать со скинутым мешем (decimate не сохраняет vertex groups — LODы делают
до риггинга). `collision.py` строит convex hull (замкнутый, manifold,
триангулированный, в бюджете `--max-faces`) или упрощённый меш (`--type
simplified`).

### Конвейер: validate → plan → fix → revalidate

`postprocess.py` — оркестратор без Blender-API (обычный python, запускает
Blender подпроцессами). Читает `fix_plan` валидатора, выполняет auto-шаги
(порядок: normalize → remesh, unwrap входит в normalize) и переоценивает,
максимум `--iterations` (2) круга:

```bash
python3 scripts/postprocess.py chest_local.glb chest_ready.glb \
  --target-height 0.8 --json postprocess_report.json
```

Отчёт `POSTPROCESS_RESULT`/`--json`: что исправлено (`fixed`), какие шаги и за
сколько секунд выполнены, что осталось человеку (`remaining` с `fix_mode`).
Сундук/рюкзак/шлем проходят цикл за 1 итерацию ~3 с; с жёстким бюджетом
`--max-tris 8000` добавляется remesh-шаг (2 итерации, ~7 с).

## Ограничения — честно

- **Текстур нет.** Hunyuan3D-Paint требует CUDA-растеризатор и на Mac не собирается.
  Геометрия — везде, покраска — либо нейросеть (Meshy `retexture`), либо проекция
  референса в Blender (`scripts/texture_project.py`, демо-уровень).
- **Один вид.** Скрытые стороны додумываются; тонкие и прозрачные элементы теряются
  (стекло фонаря стало сплошным, перчатки на шлангах слились с трубками).
- **Топология** проще, чем Smart Topology в Meshy; для риггинга нужен ремеш
  (`scripts/remesh.py`), иначе авто-веса дают грязь.
- **LOD/коллизии — прокси, не рукотворные**: decimate и convex hull годятся для
  игры, но не для «правильных» UCX-халлов сложной формы — там ручная работа.
- Это **mini**-модель (~0.6B) для скорости. Полная Hunyuan3D-2 качественнее, но
  требует заметно больше VRAM.

## Структура

```
install.py                  установка/проверка (Windows/macOS/Linux)
models.json                 URL + sha256 моделей
patches/                    патч wrapper'а (mini-модель: 512 латентов)
nodes/hy3d-prep/            свои ноды: подготовка картинки + перевод RU→EN
workflows/Hy3D_Unified.json граф ComfyUI (UI-формат)
workflows/Hy3D_Unified_api.json  тот же граф в API-формате
workflows/Hy3D_Unified_hq.json   вариант для мощных машин (full-модель, 50 шагов, 512)
mcp/                        MCP-сервер + CLI: генерация, прогресс, память
scripts/                    утилиты: граф, превью, текстуры, ремеш, валидатор,
                            normalize/lod/collision + postprocess (конвейер)
```

## Воспроизводимость

Всё, что влияет на результат, зафиксировано:

| Что | Значение |
|---|---|
| wrapper | `kijai/ComfyUI-Hunyuan3DWrapper` @ `2609efa` |
| патч | `patches/hunyuan3d-mini-latents.patch` (2 строки) |
| Hunyuan3D-2mini | sha256 `3cc66f3b…b522b` |
| DreamShaperXL Lightning | sha256 `832e7bb2…9899f` |
| Граф | `workflows/Hy3D_Unified.json` (17 нод) |

`python install.py --check` проверяет commit, патч, наличие файлов и контрольные суммы.

### Проверено на чистой установке (2026-11-26)

Ноды были удалены с машины и поставлены заново **только из этого репозитория**:

1. `./install.sh` — свежий clone wrapper'а на зафиксированный коммит, патч применился без конфликтов,
   ноды зарегистрировались, контрольные суммы моделей сошлись.
2. Полный прогон из UI-графа: **5 мин 54 с**, на выходе GLB 40 000 граней, watertight.
3. Повторный прогон с теми же входами: **2 мин 44 с** и тот же самый GLB — ComfyUI
   переиспользует кэш нод по хэшу входов. Результат детерминирован в пределах кэша;
   при «холодном» пересчёте возможны микроскопические расхождения от плавающей точки MPS.

## Лицензии и кредиты

- Код этого репозитория — **MIT** (см. `LICENSE`).
- [Hunyuan3D-2](https://github.com/Tencent/Hunyuan3D-2) — Tencent Hunyuan Community
  License: прочитайте перед коммерческим использованием.
- [ComfyUI-Hunyuan3DWrapper](https://github.com/kijai/ComfyUI-Hunyuan3DWrapper) — по
  лицензии автора (kijai).
- [DreamShaper XL Lightning](https://huggingface.co/Lykon/dreamshaper-xl-lightning) —
  лицензия OpenRAIL++ (см. карточку модели).
- [ComfyUI](https://github.com/comfyanonymous/ComfyUI), [rembg](https://github.com/danielgatis/rembg),
  [Opus-MT](https://huggingface.co/Helsinki-NLP/opus-mt-ru-en).