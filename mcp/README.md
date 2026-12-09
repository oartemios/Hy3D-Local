# Hy3D MCP — генерация 3D из других проектов

MCP-сервер поверх локального конвейера [Hy3D-Local](../README.md). Любой проект
(игра, редактор, ассет-пайплайн) подключает его одной записью в конфиге и получает
инструменты «промпт/картинка → GLB» без Node, без облака и без запуска ComfyUI-канваса.

```
агент другого проекта ──MCP(stdio)──► server.py ──HTTP──► ComfyUI :8188
                                            │
                                            └─ копирует GLB в папку проекта
```

Сервер — тонкая обёртка: torch и модели живут в ComfyUI, здесь только HTTP и
stdin/stdout. Зависимость одна — официальный `mcp` SDK (он же тянет `httpx`/`pydantic`).

## Установка

Нужен уже установленный и запущенный ComfyUI с графом Hy3D (см. `../install.py`).

```bash
cd hy3d-local/mcp
python setup.py              # создаёт .venv и ставит mcp (Windows: py setup.py)
./.venv/bin/python cli.py status
```

> На Windows python venv лежит в `.venv\Scripts\python.exe` — ниже во всех примерах
> `.venv/bin/python` заменяйте на него (или вызывайте `py`).

`status` должен показать `"nodes_ok": true`, `mesh_models` и `checkpoints`.

## Подключение

### OpenCode

Глобально — `~/.config/opencode/opencode.json`, тогда сервер виден во всех проектах:

```json
{
  "mcp": {
    "hy3d": {
      "type": "local",
      "command": [
        "/Users/artemorlov/Development/games/test-3d-generations/hy3d-local/mcp/.venv/bin/python",
        "/Users/artemorlov/Development/games/test-3d-generations/hy3d-local/mcp/server.py"
      ],
      "enabled": true,
      "environment": { "HY3D_COMFYUI_URL": "http://127.0.0.1:8188" }
    }
  }
}
```

В одном проекте — такой же блок в его `opencode.json`. Пути абсолютные: сервер
запускается из рабочей папки проекта, а не из репозитория Hy3D. На Windows —
те же пути, только с `.venv\Scripts\python.exe` и обратными слэшами
(или прямыми — JSON их принимает).

### Claude Desktop / Cursor

```json
{
  "mcpServers": {
    "hy3d": {
      "command": "/Users/artemorlov/Development/games/test-3d-generations/hy3d-local/mcp/.venv/bin/python",
      "args": ["/Users/artemorlov/Development/games/test-3d-generations/hy3d-local/mcp/server.py"],
      "env": { "HY3D_COMFYUI_URL": "http://127.0.0.1:8188" }
    }
  }
}
```

## Инструменты

| Инструмент | Что делает |
|---|---|
| `server_status()` | ComfyUI жив? ноды на месте? модели/чекпойнты, очередь, память, output dir |
| `generate_3d(prompt, destination, ...)` | текст → GLB, блокирующий вызов (~3–6 мин) |
| `start_text_to_3d(prompt, ...)` | то же, но сразу возвращает `job_id` |
| `generate_3d_from_image(image, destination, ...)` | своя картинка → GLB (~2–4 мин) |
| `start_image_to_3d(image, ...)` | то же, но сразу возвращает `job_id` |
| `job_status(job_id)` | `queued` / `running` / `completed` / `failed`, время, путь, размер + live `progress` |
| `wait_for_job(job_id, timeout_seconds)` | дождаться; таймаут не убивает задачу — можно позвать снова; шлёт progress-нотификации |
| `cancel_job(job_id)` | прервать выполняющуюся или убрать из очереди |
| `copy_result(job_id, destination)` | скопировать готовый меш в другую папку |
| `list_outputs(limit)` | последние меши в `ComfyUI/output/3D` |
| `free_memory(unload_models, release_ram)` | выгрузить модели и освободить RAM без перезапуска ComfyUI |

Ключевые параметры генерации:

| Параметр | Дефолт | Смысл |
|---|---|---|
| `prompt` | — | описание объекта, **по-русски можно** (перевод внутри графа) |
| `seed` | `-1` | `-1` — случайный; значение возвращается в ответе для повтора |
| `steps` | `30` | шаги mesh-диффузии, `50` — качественнее |
| `octree_resolution` | `256` | детализация, `384`/`512` — тяжелее и дольше |
| `max_facenum` | `40000` | бюджет полигонов после decimation |
| `output_format` | `glb` | `glb`, `obj`, `stl`, `ply`, `3mf` |
| `destination` | — | папка или путь к файлу внутри проекта — сюда копируется результат |
| `timeout_seconds` | `1200` | сколько ждать в блокирующем вызове |
| `free_after` | `false` | выгрузить модели сразу после успешного прогона (освобождает RAM, следующий запуск холодный) |

`destination` — главное для чужих проектов: без него меш остаётся в
`ComfyUI/output/3D`, с ним — появляется ровно там, где нужен:

```
generate_3d(
  prompt="сундук с металлическими уголками",
  destination="/Users/me/Development/games/my-game/assets/models/chest.glb",
)
```

Если путь оканчивается на `/` или не имеет расширения — он считается папкой и
сохраняется исходное имя ComfyUI (`hy3d_..._00001_.glb`).

## Асинхронный сценарий

Генерация дольше типичного таймаута MCP-клиента, поэтому есть двухфазный режим:

```
start_text_to_3d(prompt="...") -> {"job_id": "5f68..."}
job_status("5f68...")          -> {"state": "running", "elapsed_seconds": 87,
                                   "progress": {"stage": "Hy3DGenerateMesh",
                                                "step": 12, "steps": 30,
                                                "percent": 41.3, "estimated": true}}
wait_for_job("5f68...", 300)   -> {"state": "completed", "result": {...}}
```

Задача продолжает жить в очереди ComfyUI, даже если MCP-сервер перезапустился:
`job_status` восстанавливает состояние из `/history` и `/queue` по `prompt_id`.

## CLI (та же логика, без MCP)

```bash
cd hy3d-local/mcp
./.venv/bin/python cli.py status
./.venv/bin/python cli.py generate "фонарь со стеклом" -o ./lantern.glb
./.venv/bin/python cli.py image ref.png -o ./assets/helmet.glb --octree 384
./.venv/bin/python cli.py jobs
./.venv/bin/python cli.py wait <job-id>
./.venv/bin/python cli.py outputs -n 10
./.venv/bin/python cli.py free            # выгрузить модели, освободить RAM
```

Удобно для CI и для проверки, что проблема не в MCP-клиенте.

## Память

ComfyUI после генерации держит модели и torch-аллокации резидентными (на этой
связке — 4–6 ГБ, пик до 16 ГБ). Если Mac уходит в swap, не обязательно
перезапускать ComfyUI:

```
free_memory()                       # MCP: выгрузить модели + освободить RAM
./.venv/bin/python cli.py free      # то же из терминала
curl -X POST localhost:8188/free \
  -H 'Content-Type: application/json' \
  -d '{"unload_models": true, "free_memory": true}'
```

Возвращает `before`/`after` и `freed_ram_gb`. Следующая генерация будет холодной:
модели заново читаются с диска. Для пакетной работы удобно ставить
`free_after=True` в `generate_3d` / `generate_3d_from_image` — память
освобождается сразу после копирования результата.

## Переменные окружения

| Переменная | Дефолт | Назначение |
|---|---|---|
| `HY3D_COMFYUI_URL` | `http://127.0.0.1:8188` | адрес ComfyUI (можно удалённый) |
| `HY3D_COMFY_OUTPUT_DIR` | выводится из `argv` ComfyUI | если output лежит нестандартно |
| `HY3D_HTTP_TIMEOUT` | `30` | таймаут обычных HTTP-запросов, сек |

## Как устроено

- `hy3d_client.py` — HTTP-клиент ComfyUI, сборка графа, опрос задач, WebSocket-прогресс, копирование файлов.
- `server.py` — MCP-инструменты (stdio, FastMCP).
- `cli.py` — командная строка для отладки и CI.
- `state/jobs.json` — время старта и параметры задач (необязательный кэш; истина — в ComfyUI).

Прогресс читается не через HTTP (там его нет), а по WebSocket `/ws`: сервер
подключается с тем же `client_id`, что и `/prompt`, и складывает
`executing`/`progress` события в кэш. Поэтому `job_status` показывает этап и
`step/steps`, а блокирующие инструменты шлют MCP progress-нотификации.

Image-режим не трогает ноды и не требует перезапуска ComfyUI: картинка загружается
в `input/hy3d`, а в графе ветка SDXL просто удаляется. Обязательный вход
`Hy3DPrepareImage.image` закрывается крошечным `EmptyImage`, реальная картинка идёт
в `override_image`.

## Ограничения

- **Только геометрия.** Текстур нет: Hunyuan3D-Paint требует CUDA-растеризатор и на
  macOS не собирается. Красить — в Blender (`../scripts/texture_project.py`) или Meshy.
- **Один вид.** Скрытые стороны додумываются моделью; тонкие/прозрачные детали теряются.
- **Время.** ~2–4 мин image-режим, ~3–6 мин text-режим на Mac MPS 16 ГБ.
- **Пост-обработка пока не в MCP.** Ремеш и валидация живут в
  `scripts/remesh.py` / `scripts/validate_asset.py` и вызываются Blender'ом;
  инструменты MCP для них появятся вместе с `make_asset`.
- **Прогресс живёт, пока жив процесс-отправитель.** ComfyUI рассылает события
  `executing`/`progress` только тому sid, который отправил prompt, поэтому
  отслеживание идёт по WebSocket с тем же `client_id`. После перезапуска
  MCP-сервера `job_status` восстановит состояние из `/history` и `/queue`, но
  проценты до конца текущей задачи уже не появятся. Общий процент — оценка по
  весам этапов (`estimated: true`); точны только `step/steps` активной ноды.

## Разработка и тесты

Юнит-тесты ядра и smoke-тест MCP-хендшейка не требуют ни ComfyUI, ни Blender:

```bash
./.venv/bin/pip install -r ../tests/requirements-dev.txt   # pytest
./.venv/bin/python -m pytest ../tests -q
```

Смоук-тест всего пайплайна (нужен запущенный ComfyUI; опционально Blender для
валидации результата):

```bash
./.venv/bin/python ../scripts/smoke_test.py --timeout 900   # из папки mcp/
# или из корня репозитория:
mcp/.venv/bin/python scripts/smoke_test.py
```

CI (`.github/workflows/ci.yml`) на каждый push/PR гоняет compileall, юнит-тесты
и хендшейк на Ubuntu и Windows. Версии зависимостей зафиксированы в `requirements.lock`
(`pip install -r requirements.lock` — точное воспроизведение рабочего стека).

## Если что-то не работает

1. `cli.py status` — если `"error"`, ComfyUI не запущен или не тот `HY3D_COMFYUI_URL`.
2. `"nodes_ok": false` — не установлен wrapper или `hy3d-prep`; запустите `../install.py`.
3. `"mesh_models": []` — не скачана модель Hunyuan3D; см. `../install.py`.
4. Задача `failed` — в `error` будет текст исключения из ComfyUI и имя ноды.
5. MCP-клиент не видит сервер — проверьте абсолютные пути в конфиге и что
   python из `.venv` существует; клиенту нужен перезапуск после правки конфига.
6. Mac уходит в swap после генераций — `free_memory()` или `cli.py free`
   выгрузит модели без перезапуска ComfyUI.
7. **После перезагрузки OpenCode остаются висящие процессы `server.py`** —
   известный баг жизненного цикла MCP-клиентов: клиент обрывает stdio-соединение, а
   дочерний процесс не получает EOF и ждёт нового ввода. Это безопасно (сервер
   почти ничего не держит в памяти и не трогает ComfyUI), но плодит дубли:
   `pgrep -fl "mcp/server.py"`. Освободиться: `pkill -f "mcp/server.py"` —
   живой клиент переподключится сам при следующем вызове инструментов.
   Сервер защищён от гонок: состояние задач пишется атомарно в `state/jobs.json`,
   несколько процессов не портят друг другу данные. Полное решение — на стороне
   клиента (закрытие stdin при reload), за нами только мониторинг.