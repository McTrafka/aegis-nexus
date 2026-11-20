# Запуск LLM-черновика на Windows (PowerShell)

Цель: на своём компьютере запустить локальную модель, измерить качество на синтетическом наборе
и записать демо. Данные никуда не отправляются: Ollama работает на `127.0.0.1`.

Что получится в конце: файл `benchmarks/llm_draft/results/<имя>.json` с реальными метриками и запись экрана.
До этого шага метрик качества модели нет, и в материалы конкурса их вносить нельзя.

## 0. Что нужно

- Windows 10/11, 16 ГБ ОЗУ (для 7B; на 8 ГБ берите `qwen2.5:1.5b-instruct`), свободно около 10 ГБ.
- Python 3.12+ (`python --version`), Git.
- Репозиторий склонирован, ветка с LLM-модулем: `git checkout <ветка из PR>`.

## 1. Установить Ollama и скачать модель

1. Скачайте установщик с https://ollama.com/download и установите.
2. В новом окне PowerShell:

```powershell
ollama --version
ollama pull qwen2.5:7b-instruct
```

Результат: загрузка около 4–5 ГБ без ошибок. Проверка: `ollama list` показывает модель.
Если памяти мало: `ollama pull qwen2.5:1.5b-instruct` и ниже подставляйте это имя.

Проверьте лицензию модели на странице https://ollama.com/library/qwen2.5 (для 7B заявлена Apache 2.0; сверьте сами).

## 2. Проверить, что сервер отвечает

```powershell
Invoke-RestMethod http://127.0.0.1:11434/api/tags | ConvertTo-Json -Depth 3
```

Должен быть виден список моделей. Ошибка соединения: запустите приложение Ollama из меню «Пуск».

## 3. Подготовить Python-окружение

Из корня репозитория:

```powershell
cd <путь к aegis-nexus>
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e backend
```

Если PowerShell запрещает скрипты: `Set-ExecutionPolicy -Scope Process Bypass`, затем снова активация.
Если `pip install -e backend` не срабатывает, откройте `backend/pyproject.toml` и установите зависимости оттуда.

## 4. Проверка стенда без модели (1 минута)

```powershell
python benchmarks/llm_draft/run_eval.py --mock oracle --cases 5 --out benchmarks/llm_draft/results/mock.json
```

Ожидаемо: F1 = 1.0. Это проверка скриптов, не качество модели. В файле стоит пометка MOCK RUN.

## 5. Измерение на реальной модели

Сначала 3 примера, чтобы оценить скорость:

```powershell
python benchmarks/llm_draft/run_eval.py --model qwen2.5:7b-instruct --cases 3 --out benchmarks/llm_draft/results/smoke.json
```

Затем полный прогон (30 синтетических случаев; на CPU может занять 30–90 минут):

```powershell
python benchmarks/llm_draft/run_eval.py --model qwen2.5:7b-instruct --cases 30 --out benchmarks/llm_draft/results/qwen25-7b.json
```

Что смотреть в конце вывода: `components_micro`, `dependencies_micro` (precision / recall / F1),
`dependencies_reversed_arrows` (сколько связей получилось с обратной стрелкой), `valid_without_edits_rate`,
`injection_cases_still_extracted`, `generation_failures`.

Честные правила для отчёта:
- Тексты синтетические и шаблонные, на реальных документах качество может быть ниже.
- Измеряются только компоненты и направление зависимостей.
- Приводите числа из файла как есть, плохие тоже. Параметры запуска сохранены в `meta`.

## 6. Запустить бэкенд с включённой функцией

Нужна база PostgreSQL как для обычного запуска (см. основной README). Переменные окружения для этой же сессии PowerShell:

```powershell
$env:AEGIS_LLM_DRAFT_ENABLED = "true"
$env:AEGIS_LLM_BASE_URL = "http://127.0.0.1:11434"
$env:AEGIS_LLM_MODEL = "qwen2.5:7b-instruct"
$env:AEGIS_LLM_TIMEOUT_SECONDS = "300"
```

Дальше запустите бэкенд обычным способом проекта. Если сервер уже запущен, перезапустите его после установки переменных.

Откройте `http://127.0.0.1:8000/ui/`, войдите ролью Modeler или Admin, затем откройте
`http://127.0.0.1:8000/ui/llm-draft.html`. Нажмите «Подставить пример» и «Создать черновик (ИИ)».

Ожидаемо: плашка «Создано ИИ — проверьте перед загрузкой», таблицы компонентов и связей, статус проверки.
Скачайте JSON и загрузите его через обычный импорт, затем подтвердите связи вручную.

Типичные ошибки:
| Сообщение | Причина |
|---|---|
| `llm_draft.disabled` (503) | не задан `AEGIS_LLM_DRAFT_ENABLED=true` или сервер не перезапущен |
| `llm_draft.unavailable` | Ollama не запущен или другой адрес |
| `llm_draft.model_missing` | модель не скачана, имя в `AEGIS_LLM_MODEL` не совпадает с `ollama list` |
| `llm_draft.busy` (429) | уже идёт другая генерация |
| `llm_draft.invalid_output` | модель вернула невалидный JSON; повторите или возьмите модель крупнее |
| 401 на странице | сначала войдите на `/ui/` |

## 7. Запись демо

1. Win+G (Xbox Game Bar) или OBS. Запись окна браузера, 1080p.
2. Сценарий на 2 минуты: сервис недоступен → вставка текста → черновик → проверка человеком → загрузка → симуляция каскада.
3. На экране не должно быть паролей, токенов, путей с именем пользователя.

## 8. Что внести в материалы конкурса после замера

- Из `qwen25-7b.json` в карточку ИИ, версия А: precision / recall / F1, число случаев, модель, дата, ограничения (синтетика).
- Формулировку про LLM-черновик в презентации версии А можно писать только если демо отработало.
- Если метрики слабые, оставьте версию Б (метрики ML-эксперимента) и честно скажите об этом.
