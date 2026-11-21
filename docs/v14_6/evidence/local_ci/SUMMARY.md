# Локальный прогон CI (GitHub Actions недоступен до ~24.11)

Дата: 2026-11-21, ПК Project Lead, Docker Desktop. Шаги `run:` взяты из `.github/workflows/ci.yml` без изменений;
репозиторий — merge-ref каждого PR (`refs/pull/N/merge`), как делает Actions. Раннер: `local_ci.py` +
`runner.Dockerfile` (Python 3.13, Docker CLI/buildx, psql). Сервис PostgreSQL 17 (`postgres:17-alpine`).
Эмулируются checkout/setup-python/setup-node; `upload-artifact` пропущен. Это не официальный CI-результат.

Merge-ref: PR #69 = `1fb0fc9` (base `6313079`), PR #70 = `cd15318` (base `6313079`) — см. `merge_refs.txt`.

| Job | PR #69 | PR #70 |
|---|---|---|
| Release · V14 external dataset smoke (12 шагов) | PASSED | PASSED |
| Release · 0.15.1 on the 0012 schema | PASSED | PASSED |
| Release · 0.16.0 on the 0013 schema (169 tests + smoke) | PASSED | PASSED |
| Release · 0.16.1 on the 0014 schema | PASSED | PASSED |
| Docker · build images (+ серверные тесты в образе) | PASSED | PASSED |
| Frontend · Playwright smoke (123 теста) | не запускался | PASSED |

Не запускались: `backend`, `frontend`, `e2e` (на #69), `e2e-real`, `security`, `main-guard`. В #69 job `e2e-real`
отдельно не гонялся в этом раннере (E2E уже прогнан локально ранее, см. `../e2e_real_stack_run.txt`).

История: первые попытки падали из-за дефектов раннера, а не кода (нет credentials для `git fetch origin`,
нет buildx, tmp-путь невидим для Docker-демона, working-directory с `${{ runner.temp }}`, остаточный контейнер).
Раннер исправлен и все перечисленные jobs перезапущены; в логах — последний прогон каждого job.
Ограничение: прогон один, повторяемость и поведение на ubuntu-latest не проверялись.
