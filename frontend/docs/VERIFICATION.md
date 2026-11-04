# Отчёт о проверке — frontend 0.2.0

**Дата:** 2026-11-04 · **Контракт:** `0.11.1-working`, SHA-256 `2b37d933c53ac1a70e4a32908015c9595323fb0319506144bf95221c761ab067`

## ⚠️ Что НЕ выполнялось в среде разработки

В среде разработки закрыт доступ к npm-реестру, поэтому **`npm ci`, `npm run test` (Vitest),
`npm run build` (`tsc -b` + `vite build`) и Playwright не запускались**. Перед приёмкой выполните:

```bash
npm ci && npm run test && npm run build
npm run e2e:install && npm run e2e
```

Dockerfile выполняет `npm ci → npm run test → npm run build`, поэтому `docker build` упадёт при любой
ошибке тестов или сборки.

## Что выполнено

| Проверка | Средство | Результат |
|---|---|---|
| Unit + contract-тесты (89 тестов, 26 групп) | те же `*.test.ts`, собранные esbuild и запущенные `node --test` через адаптер API Vitest | **89 / 89 pass** |
| Проверка типов всего `src/` (включая тесты), `strict`, `noUnusedLocals`, `noUnusedParameters` | локальный `tsc 6.0` (в lock — 5.7.3); React/Router/Query/RHF/Recharts — через упрощённые декларации, `schema.d.ts` и zod — реальные | **0 ошибок** |
| Проверка типов `e2e/` и `playwright.config.ts` | `tsc` с реальными типами `playwright/test` | **0 ошибок** |
| Сборка дерева модулей приложения | esbuild (bundle, JSX automatic) | **ok**, контракт и тесты в бандл не попадают |
| Фикстуры e2e против схем ответов OpenAPI | `validateValue` | **все валидны** |
| `schema.d.ts` актуален относительно контракта | тест `сгенерированные типы актуальны` | **pass** |
| Отсутствие `innerHTML`, `localStorage`, `sessionStorage`, `eval`, `console.*`, `any` в `src/` (кроме тестов) | grep | **не найдено** |
| `package-lock.json` | сверка зависимостей с `package.json` | **совпадают** (изменено только поле `version`) |

## Группы тестов

| Группа | Статус |
|---|---|
| сгенерированные типы актуальны | ✅ |
| auth / system | ✅ |
| infrastructure models | ✅ |
| components / dependencies | ✅ |
| scenarios / parameter sets / control sets | ✅ |
| simulation runs | ✅ |
| comparisons | ✅ |
| synthetic ML | ✅ |
| pickFields | ✅ |
| валидатор контракта | ✅ |
| перечень операций | ✅ |
| покрытие | ✅ |
| readCookie | ✅ |
| formatIfMatch | ✅ |
| buildUrl | ✅ |
| apiRequest | ✅ |
| csv | ✅ |
| format | ✅ |
| rbac | ✅ |
| readyState (/health/ready) | ✅ |
| toProblem | ✅ |
| fieldErrors | ✅ |
| statusHint | ✅ |
| quantile / histogram | ✅ |
| normalizeResult | ✅ |
| compare | ✅ |
