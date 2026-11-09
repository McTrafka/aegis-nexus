// Подмена API для Playwright (в production-сборку не попадает).
// Каждый запрос UI проверяется против OpenAPI 0.13.0-working, каждая фикстура — против схемы ответа.

import type { Page, Route } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { validateRequest, validateValue, type OpenApiDoc } from '../src/api/openapiValidator';

// Playwright загружает e2e как ESM: импорт JSON без import attributes в Node 22 запрещён,
// поэтому контракт читается из файла.
const spec = JSON.parse(readFileSync(new URL('../contract/openapi-0.13.0-working.json', import.meta.url), 'utf8')) as OpenApiDoc;
const T0 = '2026-11-04T08:00:00Z';
const ORG = '00000000-0000-4000-8000-000000000000';
const U = '00000000-0000-4000-8000-0000000000aa';
export const M = '11111111-1111-4111-8111-111111111111';
export const M2 = '11111111-1111-4111-8111-111111111112';
const cid = (n: number) => `22222222-2222-4222-8222-2222222222${String(n).padStart(2, '0')}`;
const did = (n: number) => `33333333-3333-4333-8333-3333333333${String(n).padStart(2, '0')}`;
export const B = '44444444-4444-4444-8444-444444444441';
export const T = '44444444-4444-4444-8444-444444444442';
export const F = '44444444-4444-4444-8444-444444444444';
export const NEW_RUN = '44444444-4444-4444-8444-444444444443';
const svid = (n: number) => `55555555-5555-4555-8555-5555555555${String(n).padStart(2, '0')}`;
export const SV = svid(1);
export const PV = '66666666-6666-4666-8666-666666666666';
export const CS = '77777777-7777-4777-8777-777777777777';
const DS = '88888888-8888-4888-8888-888888888888';
export const ML = '99999999-9999-4999-8999-999999999999';
export const PCID = '13131313-1313-4313-8313-131313131313';
export const CS_NEW = '77777777-7777-4777-8777-777777777799';
export const IMP = 'abababab-abab-4bab-8bab-abababababab';
export const IMPORTED_MODEL = '11111111-1111-4111-8111-1111111111aa';

/** Фикстура, проверенная по схеме ответа из OpenAPI. */
export function fx<T>(schema: string, value: T): T {
  const errors = validateValue(spec, { $ref: `#/components/schemas/${schema}` }, value);
  if (errors.length) throw new Error(`Фикстура ${schema} не соответствует контракту: ${errors.join('; ')}`);
  return value;
}

const user = fx('UserSummary', { id: U, username: 'a.kim', roles: ['Admin'] });
const mk = (id: string, name: string, status: 'published' | 'validating', v: number) =>
  fx('aegis_nexus__routers__infrastructure__ModelRead', {
    id, organization_id: ORG, version_no: v, status, name, description: null, checksum: 'sha256:' + 'a'.repeat(64),
    created_by: U, created_at: T0, updated_at: T0, published_at: status === 'published' ? T0 : null, archived_at: null,
  });
const model = mk(M, 'Core Banking', 'published', 3);
const model2 = mk(M2, 'Филиальная сеть', 'validating', 1);

const ASSETS: Array<[string, string, string, 'low' | 'medium' | 'high' | 'critical']> = [
  ['fw', 'Межсетевой экран', 'firewall', 'critical'],
  ['vpn', 'VPN-шлюз', 'network', 'high'],
  ['mail', 'Почтовый шлюз', 'mail gateway', 'high'],
  ['ad', 'Active Directory', 'identity', 'critical'],
  ['erp', 'ERP', 'application', 'critical'],
  ['db', 'База данных', 'database', 'critical'],
  ['bkp', 'Резервные копии', 'backup storage', 'high'],
  ['branch', 'Рабочие места филиалов', 'endpoint', 'medium'],
];
const components = ASSETS.map(([key, name, type, crit], i) =>
  fx('ComponentRead', { id: cid(i + 1), model_id: M, external_key: key, name, component_type: type, criticality: crit, capacity: null, created_at: T0, updated_at: T0 }),
);
const byKey = (k: string) => components[ASSETS.findIndex((a) => a[0] === k)].id;
const LINKS: Array<[string, string, 'hard' | 'soft' | 'data' | 'control' | 'capacity']> = [
  ['fw', 'vpn', 'hard'], ['fw', 'mail', 'hard'], ['fw', 'ad', 'control'], ['vpn', 'branch', 'hard'],
  ['ad', 'erp', 'control'], ['db', 'erp', 'data'], ['db', 'bkp', 'data'], ['ad', 'mail', 'soft'],
];
const dependencies = LINKS.map(([p, d, t], i) =>
  fx('DependencyRead', { id: did(i + 1), model_id: M, provider_id: byKey(p), dependent_id: byKey(d), dependency_type: t, weight: '0.8', propagation_probability: '0.5', delay_steps: 1, created_at: T0, updated_at: T0 }),
);
export const COMPONENT_KEY = 'fw';

const SCEN = [
  ['Фишинг и компрометация', 'Целевой фишинг и первичный доступ'],
  ['Ransomware', 'Шифрование данных и отказ сервисов'],
  ['Латеральное перемещение', 'Распространение по сети через избыточные права'],
  ['DDoS', 'Нагрузка на критические сервисы'],
];
const scenarios = SCEN.map(([name, description], i) =>
  fx('ScenarioVersionRead', { scenario_id: svid(50 + i), version_id: svid(i + 1), organization_id: ORG, model_id: M, name, description, version_no: 2, status: 'published', validation_status: 'valid', checksum: 'c1', created_at: T0, published_at: T0 }),
);
const pset = fx('ParameterSetRead', { id: PV, organization_id: ORG, model_id: M, name: 'MC 200', version_no: 1, mode: 'monte_carlo', max_steps: 10, step_duration_minutes: '60', monte_carlo_iterations: 200, parameters: {}, checksum: 'p1', status: 'published', created_at: T0, published_at: T0 });
const cset = fx('ControlSetRead', { id: CS, organization_id: ORG, model_id: M, name: 'EDR + резервирование', version_no: 1, status: 'published', checksum: 'k1', effect_count: 3, created_at: T0, published_at: T0 });
const run = (id: string, control: string | null, status = 'completed', sv = SV, created = T0) =>
  fx('RunRead', {
    id, model_id: M, scenario_version_id: sv, parameter_set_version_id: PV, mode: 'monte_carlo', control_set_id: control, status, phase: status === 'completed' ? 'finished' : status,
    progress_percent: status === 'completed' ? 100 : status === 'failed' ? 35 : 40, current_step: 10, iterations_completed: 200, iteration_count: 200, simulator_version: '1.0', impact_method_version: '1.0',
    master_seed: 9090, validation_status: 'valid', error: status === 'failed' ? { detail: 'Worker timeout' } : null, created_at: created, updated_at: created, started_at: created, finished_at: status === 'completed' ? created : null,
  });
const runs = [
  run(B, null, 'completed', SV, '2026-11-05T09:20:00Z'),
  run(T, CS, 'completed', SV, '2026-11-05T11:05:00Z'),
  run(F, null, 'failed', svid(2), '2026-11-06T16:40:00Z'),
];
const result = (impact: number) => ({
  impact_score: impact,
  quantiles: { p50: impact - 5, p90: impact + 10, p95: impact + 15 },
  confidence_interval: { level: 0.95, lower: impact - 1, upper: impact + 1 },
  components: components.slice(0, 5).map((c, i) => ({ id: c.id, name: c.name, state: i < 2 ? 'failed' : 'degraded', risk_contribution: (impact / 100) * (1 - i * 0.15) })),
  business_services: [{ id: 'pay', name: 'Платежи', availability: 0.991, impact: impact / 2 }, { id: 'cards', name: 'Карты', availability: 0.997, impact: impact / 3 }],
  samples: Array.from({ length: 200 }, (_, i) => impact - 20 + ((i * 7) % 40)),
  trace_event_count: 321,
  warnings: ['synthetic warning'],
  checksum: 'sha256:' + 'f'.repeat(64),
  synthetic: true,
});
const trace = {
  events: [0, 1, 1, 2, 2, 2, 3, 3, 4].map((step, i) => ({ step, type: i % 3 === 0 ? 'propagation' : 'failure' })),
};
const page = <T,>(schema: string, items: T[]) => fx(schema, { items, total: items.length, limit: 200, offset: 0 });
const dataset = fx('DatasetRead', { id: DS, name: 'Synthetic Dataset', version_no: 1, feature_schema_version: 'fs-1', row_count: 400, checksum: 'd1', validation_status: 'valid', created_at: T0 });
const mlModel = (status: 'draft' | 'published') =>
  fx('aegis_nexus__routers__ml__ModelRead', { id: ML, dataset_id: DS, name: 'Local Risk Model', version_no: 1, status, algorithm: 'ridge-regression-local-1.0', feature_schema_version: 'fs-1', metrics: { mae: 1.2, rmse: 1.8, r2: 0.91 }, checksum: 'm1', created_at: T0 });

const json = (route: Route, body: unknown, status = 200, headers: Record<string, string> = {}) =>
  route.fulfill({ status, contentType: status >= 400 ? 'application/problem+json' : 'application/json', body: JSON.stringify(body), headers });

export async function mockApi(pg: Page, opts: { loggedIn?: boolean } = {}) {
  let loggedIn = !!opts.loggedIn;
  let mlStatus: 'draft' | 'published' = 'draft';
  let importState: 'uploaded' | 'validated' | 'committed' = 'uploaded';
  const importReport = {
    status: 'valid',
    schema_version: '1.0',
    summary: { business_services: 2, components: 8, dependencies: 8, service_components: 0, redundancy_groups: 0, provenance: 0, errors: 0, warnings: 1 },
    issues: [{ code: 'component.capacity_missing', severity: 'warning', message: 'Capacity is not set', entity_type: 'component', entity_key: 'erp', field_name: 'capacity' }],
  };
  const violations: string[] = [];
  const seen: string[] = [];
  if (loggedIn) await pg.context().addCookies([{ name: 'aegis_csrf', value: 'csrf-1', url: 'http://localhost:4173' }]);

  await pg.route('**/api/v1/**', async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const m = req.method();
    const p = url.pathname.replace('/api/v1', '');
    const raw = req.postData();
    const ctype = req.headers()['content-type'] ?? '';
    const body = raw && ctype.includes('json') ? JSON.parse(raw) : undefined;
    let form: Record<string, number> | undefined;
    if (ctype.includes('multipart/form-data')) {
      form = {};
      const text = req.postDataBuffer()?.toString('latin1') ?? '';
      for (const mm of text.matchAll(/Content-Disposition: form-data; name="([^"]+)"/g)) form[mm[1]] = (form[mm[1]] ?? 0) + 1;
    }
    const check = validateRequest(spec, { method: m, url: url.pathname + url.search, headers: new Headers(req.headers()), body, form });
    violations.push(...check.errors.map((e) => `${m} ${url.pathname}: ${e}`));
    if (check.match) seen.push(`${check.match.method} ${check.match.template}`);
    if (m !== 'GET' && p !== '/auth/login' && req.headers()['x-csrf-token'] !== 'csrf-1') violations.push(`${m} ${p}: нет X-CSRF-Token`);

    if (p === '/auth/me') return loggedIn ? json(route, user) : json(route, { status: 401, title: 'Unauthorized' }, 401);
    if (p === '/auth/login') {
      if (body.password !== 'secret') return json(route, { status: 401, title: 'Unauthorized', code: 'auth.invalid' }, 401);
      loggedIn = true;
      await pg.context().addCookies([{ name: 'aegis_csrf', value: 'csrf-1', url: url.origin }]);
      return route.fulfill({ status: 204 });
    }
    if (p === '/auth/logout') { loggedIn = false; return route.fulfill({ status: 204 }); }
    if (p === '/health/ready') return json(route, fx('ReadyResponse', { status: 'ready', database: 'ok' }));
    if (p === '/health/live') return json(route, fx('LiveResponse', { status: 'alive' }));
    if (p === '/api-contract') return json(route, fx('ApiContractResponse', { version: spec.info.version, status: 'working', openapi_url: '/api/openapi.json' }));
    if (p === '/simulation-capabilities') return json(route, { modes: ['deterministic', 'monte_carlo'], max_iterations: 5000, max_steps: 100 });
    if (p === '/version') return json(route, fx('VersionResponse', { name: 'aegis', version: '0.13.0-working', document_status: 'working', environment: 'test', checked_at: T0 }));
    if (p === '/models') return json(route, page('aegis_nexus__routers__infrastructure__ModelPage', [model, model2]));
    if (p === `/models/${M}`) return json(route, model, 200, { ETag: '"m-v3"' });
    if (p === `/models/${M2}`) return json(route, model2, 200, { ETag: '"m2-v1"' });
    if (p === `/models/${M}/archive`) return json(route, { status: 409, title: 'Conflict', code: 'model.etag_mismatch', detail: 'Model was modified', correlation_id: 'corr-409' }, 409);
    if (p === `/models/${M}/components`) return json(route, page('ComponentPage', components));
    if (p === `/models/${M}/dependencies`) return json(route, page('DependencyPage', dependencies));
    if (p.startsWith(`/models/${M2}/`)) return json(route, page(p.endsWith('components') ? 'ComponentPage' : 'DependencyPage', []));
    // --- scenario / parameter set editors ---
    if (p === '/scenarios' && m === 'POST') {
      return json(route, fx('ScenarioVersionRead', { scenario_id: svid(90), version_id: svid(91), organization_id: ORG, model_id: body.model_id, name: body.name, description: body.description ?? null, version_no: 1, status: 'draft', validation_status: 'pending', checksum: null, created_at: T0, published_at: null }), 201, { ETag: '"sc-draft"' });
    }
    if (p === `/scenarios/${svid(90)}/versions/${svid(91)}/publish`) {
      if (req.headers()['if-match'] !== '"sc-draft"') return json(route, { status: 428, title: 'If-Match required', code: 'resource.precondition_required' }, 428);
      return json(route, fx('ScenarioVersionRead', { scenario_id: svid(90), version_id: svid(91), organization_id: ORG, model_id: M, name: 'Новый сценарий', description: null, version_no: 1, status: 'published', validation_status: 'synthetic_only', checksum: 'sc1', created_at: T0, published_at: T0 }), 200, { ETag: '"sc-pub"' });
    }
    if (p === '/parameter-sets' && m === 'POST') {
      return json(route, fx('ParameterSetRead', { id: '66666666-6666-4666-8666-666666666699', organization_id: ORG, model_id: body.model_id, name: body.name, version_no: 1, mode: body.mode, max_steps: body.max_steps, step_duration_minutes: String(body.step_duration_minutes ?? 60), monte_carlo_iterations: body.monte_carlo_iterations, parameters: body.parameters, checksum: null, status: 'draft', created_at: T0, published_at: null }), 201, { ETag: '"ps-draft"' });
    }
    if (p === '/parameter-sets/66666666-6666-4666-8666-666666666699/publish') {
      if (req.headers()['if-match'] !== '"ps-draft"') return json(route, { status: 428, title: 'If-Match required' }, 428);
      return json(route, fx('ParameterSetRead', { ...pset, id: '66666666-6666-4666-8666-666666666699', name: 'MC 500' }), 200, { ETag: '"ps-pub"' });
    }
    if (p === '/scenarios') return json(route, page('ScenarioVersionPage', scenarios));
    if (p === '/parameter-sets') return json(route, page('ParameterSetPage', [pset]));
    // --- protective controls / control sets ---
    if (p === '/protective-controls' && m === 'POST') {
      return json(route, fx('ProtectiveControlRead', { id: PCID, organization_id: ORG, name: body.name, control_type: body.control_type, version_no: 1, status: 'draft', description: body.description ?? null, checksum: null, created_at: T0, published_at: null }), 201, { ETag: '"pc-draft"' });
    }
    if (p === `/protective-controls/${PCID}/publish`) {
      if (req.headers()['if-match'] !== '"pc-draft"') return json(route, { status: 428, title: 'If-Match required' }, 428);
      return json(route, fx('ProtectiveControlRead', { id: PCID, organization_id: ORG, name: 'EDR', control_type: 'endpoint', version_no: 1, status: 'published', description: null, checksum: 'pc1', created_at: T0, published_at: T0 }), 200, { ETag: '"pc-pub"' });
    }
    if (p === '/control-sets' && m === 'POST') {
      return json(route, fx('ControlSetRead', { id: CS_NEW, organization_id: ORG, model_id: body.model_id, name: body.name, version_no: 1, status: 'draft', checksum: null, effect_count: body.effects.length, created_at: T0, published_at: null }), 201, { ETag: '"cs-draft"' });
    }
    if (p === `/control-sets/${CS_NEW}/publish`) {
      if (req.headers()['if-match'] !== '"cs-draft"') return json(route, { status: 428, title: 'If-Match required' }, 428);
      return json(route, fx('ControlSetRead', { id: CS_NEW, organization_id: ORG, model_id: M, name: 'EDR set', version_no: 1, status: 'published', checksum: 'cs1', effect_count: 1, created_at: T0, published_at: T0 }), 200, { ETag: '"cs-pub"' });
    }
    if (p === '/control-sets') return json(route, page('ControlSetPage', [cset]));
    if (p === '/simulation-runs' && m === 'POST') return json(route, fx('RunAccepted', { run_id: NEW_RUN, status: 'queued', status_url: `/api/v1/simulation-runs/${NEW_RUN}`, result_url: `/api/v1/simulation-runs/${NEW_RUN}/result`, correlation_id: 'c-run' }), 202);
    if (p === '/simulation-runs') return json(route, page('RunPage', runs));
    if (p === `/simulation-runs/${NEW_RUN}`) return json(route, { ...run(NEW_RUN, CS, 'running'), phase: 'simulating' });
    for (const r of runs) if (p === `/simulation-runs/${r.id}`) return json(route, r);
    if (p === `/simulation-runs/${B}/result`) return json(route, result(80));
    if (p === `/simulation-runs/${T}/result`) return json(route, result(60));
    if (p.endsWith('/cascade-trace')) return json(route, trace);
    if (p === `/simulation-runs/${B}/export`) return route.fulfill({ status: 200, contentType: 'text/csv', body: 'a,b\r\n1,2\r\n', headers: { 'Content-Disposition': `attachment; filename="run-${B}.csv"` } });
    if (p === '/simulation-comparisons') return json(route, { baseline_impact_score: 80, treated_impact_score: 60, absolute_reduction: 20, relative_reduction_percent: 25, paired: true });
    if (p === '/simulation-comparisons/export') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}', headers: { 'Content-Disposition': 'attachment; filename="comparison.json"' } });
    if (p === '/ml-capabilities') return json(route, { algorithm: 'ridge-regression-local-1.0', synthetic_only: true, local_execution: true });
    if (p === '/ml/datasets' && m === 'POST') return json(route, dataset, 201);
    if (p === '/ml/datasets') return json(route, fx('DatasetPage', { items: [dataset], total: 1 }));
    if (p === '/ml/models/train') return json(route, mlModel('draft'), 201);
    if (p === `/ml/models/${ML}/publish`) { mlStatus = 'published'; return json(route, mlModel('published')); }
    if (p === '/ml/models') return json(route, fx('aegis_nexus__routers__ml__ModelPage', { items: [mlModel(mlStatus)], total: 1 }));
    if (p === `/ml/models/${ML}/predictions`) {
      return json(route, fx('PredictionRead', { id: '12121212-1212-4212-8212-121212121212', model_id: ML, run_id: body.run_id, predicted_impact_score: 71.3, risk_band: 'high', validation_status: 'valid', feature_checksum: 'f1', prediction_checksum: 'p1', created_at: T0 }), 201);
    }
    // --- imports ---
    if (p === '/imports' && m === 'POST') {
      importState = 'uploaded';
      return json(route, fx('ImportUploaded', { import_id: IMP, format: 'json', status: 'uploaded', size_bytes: 2048, content_sha256: 'e'.repeat(64), validate_url: `/api/v1/imports/${IMP}/validate`, preview_url: `/api/v1/imports/${IMP}/preview` }), 201);
    }
    if (p === `/imports/${IMP}/validate`) {
      importState = 'validated';
      return json(route, fx('ImportValidationAccepted', { import_id: IMP, status: 'validated', validation_status: 'valid', preview_url: `/api/v1/imports/${IMP}/preview`, issue_count: 1 }), 202);
    }
    if (p === `/imports/${IMP}/preview`) {
      return json(route, fx('ImportPreview', {
        import_id: IMP, status: importState, format: 'json', original_filename: 'infra.json', size_bytes: 2048, content_sha256: 'e'.repeat(64),
        validation_report: importState === 'uploaded' ? null : importReport, committed_model_id: importState === 'committed' ? IMPORTED_MODEL : null,
      }));
    }
    if (p === `/imports/${IMP}/commit`) {
      importState = 'committed';
      return json(route, fx('ImportCommitted', { import_id: IMP, model_id: IMPORTED_MODEL, model_status: 'draft', model_url: `/api/v1/models/${IMPORTED_MODEL}` }), 201);
    }
    return json(route, { status: 404, title: 'Not Found' }, 404);
  });
  return { violations, seen };
}
