import { describe, expect, it } from 'vitest';
import type { ActionRead, AssessmentRead, ComponentRead, RiskRead } from '../api/types';
import {
  actionGroup,
  actionsSummary,
  assessmentTrend,
  assetsHeadline,
  assetsState,
  attentionReasons,
  attentionText,
  coverageNote,
  evidenceText,
  factorsText,
  filterRisks,
  formatDueDate,
  isOverdue,
  localToday,
  needsAttention,
  nextStep,
  ownerText,
  parseView,
  priorityGroup,
  resolveAssets,
  sortActions,
  sortAssessments,
  sortRisks,
  unknownAssetsText,
  viewCounts,
} from './riskCard';
import { canReadAnyModel, canReadModel, canReadModelContent } from '../auth/rbac';

const T0 = '2026-11-01T00:00:00Z';
const ID = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const TODAY = '2026-11-19';

const risk = (n: number, p: Partial<RiskRead> = {}): RiskRead => ({
  id: ID(n), organization_id: ID(0), code: `R-${String(n).padStart(3, '0')}`, title: `Риск ${n}`, description: null, category: 'cyber', status: 'assessed',
  owner_user_id: null, model_id: null, source_run_id: null, version_no: 1, asset_ids: [],
  latest_inherent_score: 6, latest_inherent_band: 'medium', latest_residual_score: null, latest_residual_band: null,
  assessment_count: 1, action_count: 0, open_action_count: 0, created_by: ID(0), created_at: T0, updated_at: T0, ...p,
});

const action = (n: number, p: Partial<ActionRead> = {}): ActionRead => ({
  id: ID(500 + n), risk_id: ID(1), action_type: 'mitigate', title: `Мера ${n}`, description: null, owner_user_id: null,
  due_date: null, status: 'planned', evidence: null, version_no: 1, created_by: ID(0), created_at: T0, updated_at: T0, completed_at: null, ...p,
});

const assessment = (n: number, at: string, p: Partial<AssessmentRead> = {}): AssessmentRead => ({
  id: ID(700 + n), risk_id: ID(1), likelihood: 4, impact: 4, inherent_score: 16, inherent_band: 'high',
  residual_likelihood: null, residual_impact: null, residual_score: null, residual_band: null, rationale: null,
  method_version: 'risk-5x5-1.0', checksum: 'c', assessed_by: ID(0), assessed_at: at, ...p,
});

const component = (n: number, name: string): ComponentRead => ({
  id: ID(900 + n), model_id: ID(300), external_key: `k${n}`, name, component_type: 'server', criticality: 'high', capacity: null, created_at: T0, updated_at: T0,
});

describe('список рисков: приоритет и сортировка', () => {
  it('активные критические → высокие → без оценки → без открытых мер → остальные → принятые/закрытые', () => {
    const items = [
      risk(1, { status: 'closed', latest_inherent_score: 25, latest_inherent_band: 'critical' }),
      risk(2, { open_action_count: 2, action_count: 2 }),
      risk(3, { latest_inherent_score: 12, latest_inherent_band: 'high', open_action_count: 1, action_count: 1 }),
      risk(4, { status: 'identified', assessment_count: 0, latest_inherent_score: null, latest_inherent_band: null }),
      risk(5, { latest_inherent_score: 20, latest_inherent_band: 'critical', open_action_count: 1, action_count: 1 }),
      risk(6, { open_action_count: 0 }),
      risk(7, { status: 'accepted', latest_inherent_score: 16, latest_inherent_band: 'high' }),
    ];
    expect(sortRisks(items).map((r) => r.code)).toEqual(['R-005', 'R-003', 'R-004', 'R-006', 'R-002', 'R-001', 'R-007']);
    expect(items.map(priorityGroup)).toEqual([5, 4, 1, 2, 0, 3, 5]);
  });

  it('уровень — после мер, если остаточный риск оценён: критический до мер, низкий после — не в группе критических', () => {
    const r = risk(1, { latest_inherent_score: 20, latest_inherent_band: 'critical', latest_residual_score: 4, latest_residual_band: 'low', open_action_count: 1 });
    expect(priorityGroup(r)).toBe(4);
  });

  it('внутри группы — по баллу, затем по времени изменения', () => {
    const a = risk(1, { latest_inherent_score: 16, latest_inherent_band: 'high', open_action_count: 1, updated_at: '2026-11-02T00:00:00Z' });
    const b = risk(2, { latest_inherent_score: 20, latest_inherent_band: 'high', open_action_count: 1 });
    const c = risk(3, { latest_inherent_score: 16, latest_inherent_band: 'high', open_action_count: 1, updated_at: '2026-11-05T00:00:00Z' });
    expect(sortRisks([a, b, c]).map((r) => r.code)).toEqual(['R-002', 'R-003', 'R-001']);
  });
});

describe('активные против принятых и закрытых', () => {
  const items = [
    risk(1, { status: 'identified', assessment_count: 0, latest_inherent_score: null, latest_inherent_band: null }),
    risk(2, { status: 'treatment_planned', latest_inherent_score: 16, latest_inherent_band: 'high', open_action_count: 0, action_count: 2 }),
    risk(3, { status: 'accepted', latest_inherent_score: 20, latest_inherent_band: 'critical', open_action_count: 0 }),
    risk(4, { status: 'closed', assessment_count: 0, latest_inherent_score: null, latest_inherent_band: null }),
    risk(5, { status: 'assessed', open_action_count: 1, action_count: 1 }),
  ];

  it('accepted и closed не требуют внимания, даже высокие без мер и без оценки', () => {
    expect(needsAttention(items[2])).toBe(false);
    expect(needsAttention(items[3])).toBe(false);
    expect(attentionReasons(items[2])).toEqual([]);
  });

  it('пояснение признака «требует внимания»', () => {
    expect(attentionText(items[0])).toBe('Риск не оценён');
    expect(attentionText(items[1])).toBe('Открытых мер нет — нужна переоценка или новые меры');
    expect(attentionText(risk(9, { latest_inherent_score: 20, latest_inherent_band: 'critical' }))).toBe('Уровень критический, открытых мер реагирования нет');
    expect(attentionText(items[2])).toBeNull();
    expect(attentionText(items[4])).toBeNull();
  });

  it('фильтры по статусам и признаку внимания', () => {
    expect(filterRisks(items, 'active').map((r) => r.code)).toEqual(['R-001', 'R-002', 'R-005']);
    expect(filterRisks(items, 'attention').map((r) => r.code)).toEqual(['R-001', 'R-002']);
    expect(filterRisks(items, 'settled').map((r) => r.code)).toEqual(['R-003', 'R-004']);
    expect(filterRisks(items, 'all')).toHaveLength(5);
    expect(viewCounts(items)).toEqual({ active: 3, attention: 2, settled: 2, all: 5 });
  });

  it('неизвестный фильтр в адресе — активные', () => {
    expect(parseView('attention')).toBe('attention');
    expect(parseView('nonsense')).toBe('active');
    expect(parseView(null)).toBe('active');
  });
});

describe('риск без оценки', () => {
  const r = risk(1, { status: 'identified', assessment_count: 0, latest_inherent_score: null, latest_inherent_band: null });
  it('требует внимания, следующее действие — оценить', () => {
    expect(attentionReasons(r)).toEqual(['unassessed']);
    expect(nextStep(r, [], TODAY)).toBe('Оценить риск: вероятность и влияние по шкале 1–5.');
  });
  it('«Риск пока не оценён»', () => {
    expect(assessmentTrend(r)).toEqual({ trend: 'none', text: 'Риск пока не оценён', tone: 'muted' });
  });
});

describe('оценка до и после мер', () => {
  it('остаточная оценка отсутствует', () => {
    expect(assessmentTrend({ latest_inherent_score: 16, latest_residual_score: null }).text).toBe('После мер ещё не оценено');
  });
  it('ниже исходной', () => {
    const t = assessmentTrend({ latest_inherent_score: 16, latest_residual_score: 6 });
    expect(t.trend).toBe('lower');
    expect(t.text).toBe('После мер оценка снизилась: 16 → 6');
    expect(t.tone).toBe('ok');
  });
  it('равна исходной', () => {
    expect(assessmentTrend({ latest_inherent_score: 12, latest_residual_score: 12 })).toEqual({ trend: 'same', text: 'После мер оценка не снизилась', tone: 'warn' });
  });
  it('выше исходной — рост без положительной окраски', () => {
    const t = assessmentTrend({ latest_inherent_score: 9, latest_residual_score: 12 });
    expect(t.trend).toBe('higher');
    expect(t.text).toBe('После мер оценка выросла: 9 → 12');
    expect(t.tone).toBe('warn');
  });
  it('вероятность × влияние', () => {
    expect(factorsText(4, 5)).toBe('Вероятность 4 × влияние 5 = 20');
    expect(factorsText(null, 5)).toBeNull();
  });
  it('история — последняя первой', () => {
    const items = [assessment(1, '2026-10-01T00:00:00Z'), assessment(2, '2026-11-10T00:00:00Z'), assessment(3, '2026-10-20T00:00:00Z')];
    expect(sortAssessments(items).map((a) => a.id)).toEqual([ID(702), ID(703), ID(701)]);
  });
});

describe('меры реагирования', () => {
  it('просрочена только открытая мера со сроком раньше текущей даты', () => {
    expect(isOverdue(action(1, { status: 'planned', due_date: '2026-11-18' }), TODAY)).toBe(true);
    expect(isOverdue(action(2, { status: 'in_progress', due_date: '2026-01-01' }), TODAY)).toBe(true);
    expect(isOverdue(action(3, { status: 'planned', due_date: TODAY }), TODAY)).toBe(false);
    expect(isOverdue(action(4, { status: 'planned', due_date: null }), TODAY)).toBe(false);
  });

  it('завершённая и отменённая меры не считаются просроченными', () => {
    expect(isOverdue(action(1, { status: 'completed', due_date: '2026-01-01' }), TODAY)).toBe(false);
    expect(isOverdue(action(2, { status: 'cancelled', due_date: '2026-01-01' }), TODAY)).toBe(false);
    expect(actionGroup(action(1, { status: 'completed', due_date: '2026-01-01' }), TODAY)).toBe('completed');
  });

  it('порядок: просроченные открытые → запланированные и выполняемые → завершённые → отменённые', () => {
    const items = [
      action(1, { status: 'cancelled' }),
      action(2, { status: 'completed', completed_at: '2026-11-01T00:00:00Z' }),
      action(3, { status: 'in_progress', due_date: '2026-12-31' }),
      action(4, { status: 'planned', due_date: '2026-11-01' }),
      action(5, { status: 'planned', due_date: '2026-12-01' }),
      action(6, { status: 'completed', completed_at: '2026-11-10T00:00:00Z' }),
      action(7, { status: 'in_progress', due_date: '2026-10-01' }),
    ];
    expect(sortActions(items, TODAY).map((a) => a.title)).toEqual(['Мера 7', 'Мера 4', 'Мера 5', 'Мера 3', 'Мера 6', 'Мера 2', 'Мера 1']);
  });

  it('мер нет', () => {
    expect(actionsSummary(risk(1), [], TODAY).message).toBe('Меры реагирования ещё не назначены');
  });

  it('высокий активный риск без открытых мер: нужна переоценка или новый план', () => {
    const r = risk(1, { status: 'treatment_planned', latest_inherent_score: 16, latest_inherent_band: 'high', action_count: 2, open_action_count: 0 });
    const items = [action(1, { status: 'completed' }), action(2, { status: 'cancelled' })];
    const s = actionsSummary(r, items, TODAY);
    expect(s.message).toBe('Открытых мер нет. Нужна переоценка риска или новый план реагирования');
    expect(s.tone).toBe('warn');
    expect(nextStep(r, items, TODAY)).toBe('Переоценить риск после мер или назначить новые меры реагирования.');
    expect(attentionReasons(r)).toEqual(['no-open-actions']);
  });

  it('принятый высокий риск без открытых мер не получает такого предупреждения', () => {
    const r = risk(1, { status: 'accepted', latest_inherent_score: 16, latest_inherent_band: 'high' });
    expect(actionsSummary(r, [action(1, { status: 'completed' })], TODAY).message).toBe('Открытых мер нет');
  });

  it('есть просроченные — отдельное предупреждение и следующее действие', () => {
    const r = risk(1, { open_action_count: 2, action_count: 2 });
    const items = [action(1, { due_date: '2026-11-01' }), action(2, { due_date: '2026-12-01' })];
    const s = actionsSummary(r, items, TODAY);
    expect(s.overdue).toBe(1);
    expect(s.open).toBe(2);
    expect(s.message).toBe('Просрочена 1 мера: срок выполнения прошёл, а мера не завершена.');
    expect(nextStep(r, items, TODAY)).toBe('Завершить просроченные меры реагирования или пересмотреть их сроки.');
  });

  it('следующее действие называет фактический уровень: высокий и критический различаются', () => {
    const high = risk(1, { latest_inherent_score: 16, latest_inherent_band: 'high' });
    const critical = risk(2, { latest_inherent_score: 20, latest_inherent_band: 'critical' });
    expect(nextStep(high, [], TODAY)).toBe('Назначить меры реагирования: уровень риска высокий.');
    expect(nextStep(critical, [], TODAY)).toBe('Назначить меры реагирования: уровень риска критический.');
  });

  it('без данных мер просрочка не утверждается', () => {
    const r = risk(1, { open_action_count: 2, action_count: 2, latest_residual_score: 4, latest_residual_band: 'low' });
    expect(nextStep(r, undefined, TODAY)).toBe('Выполнить открытые меры реагирования (2).');
  });

  it('без evidence выполнение не называется подтверждённым', () => {
    expect(evidenceText(action(1, { status: 'completed', evidence: null }))).toBe('Доказательство выполнения не приложено');
    expect(evidenceText(action(2, { status: 'completed', evidence: '  ' }))).toBe('Доказательство выполнения не приложено');
    expect(evidenceText(action(3, { status: 'completed', evidence: 'CHG-42' }))).toBe('CHG-42');
    expect(evidenceText(action(4, { status: 'planned' }))).toBeNull();
  });

  it('срок без сдвига часового пояса и текущая дата пользователя', () => {
    expect(formatDueDate('2026-12-01')).toBe('01.12.2026');
    expect(formatDueDate(null)).toBe('Срок не указан');
    expect(localToday(new Date(2026, 0, 5, 23, 59))).toBe('2026-01-05');
  });
});

describe('владелец', () => {
  it('«Вы», другой и не назначен — без UUID и без придуманных имён', () => {
    expect(ownerText(ID(1), ID(1))).toBe('Вы');
    expect(ownerText(ID(2), ID(1))).toBe('Назначен другой пользователь');
    expect(ownerText(null, ID(1))).toBe('Владелец не назначен');
    expect(ownerText(ID(2), undefined)).toBe('Назначен другой пользователь');
    for (const t of [ownerText(ID(1), ID(1)), ownerText(ID(2), ID(1))]) expect(t.includes('0000')).toBe(false);
  });
});

describe('затронутые активы', () => {
  const comps = [component(1, 'Межсетевой экран'), component(2, 'ERP')];

  it('сопоставление asset_ids с компонентами, повторы — один раз', () => {
    const r = resolveAssets([ID(902), ID(901), ID(902)], comps);
    expect(r.known.map((c) => c.name)).toEqual(['ERP', 'Межсетевой экран']);
    expect(r.unknown).toEqual([]);
  });

  it('частично неизвестные активы — честный fallback', () => {
    const s = assetsState({ assetIds: [ID(901), ID(999)], modelId: ID(300), access: 'yes', components: { items: comps, total: 2 } });
    expect(s.kind).toBe('resolved');
    if (s.kind !== 'resolved') return;
    expect(s.known.map((c) => c.name)).toEqual(['Межсетевой экран']);
    expect(s.unknown).toEqual([ID(999)]);
    expect(s.truncated).toBe(false);
    expect(unknownAssetsText(1)).toBe('Название одного актива недоступно');
    expect(unknownAssetsText(3)).toBe('Названия 3 активов недоступны');
    expect(assetsHeadline(s)).toBe('Риск связан с 2 активами');
  });

  it('отсутствие доступа к составу модели', () => {
    const s = assetsState({ assetIds: [ID(901), ID(902), ID(903)], modelId: ID(300), access: 'no' });
    expect(s).toEqual({ kind: 'no-access', count: 3 });
    expect(assetsHeadline(s)).toBe('Риск связан с 3 активами. Названия недоступны вашей роли');
    expect(assetsHeadline({ kind: 'no-access', count: 1 })).toBe('Риск связан с 1 активом. Названия недоступны вашей роли');
  });

  it('asset_ids пуст', () => {
    expect(assetsHeadline(assetsState({ assetIds: [], modelId: ID(300), access: 'yes' }))).toBe('Связанные активы не указаны');
  });

  it('нет модели, загрузка и ошибка', () => {
    expect(assetsState({ assetIds: [ID(1)], modelId: null, access: 'yes' }).kind).toBe('no-model');
    expect(assetsState({ assetIds: [ID(1)], modelId: ID(300), access: 'unknown', loading: true }).kind).toBe('loading');
    expect(assetsState({ assetIds: [ID(1)], modelId: ID(300), access: 'yes', error: true }).kind).toBe('error');
  });

  it('частично загруженный состав модели помечается', () => {
    const s = assetsState({ assetIds: [ID(999)], modelId: ID(300), access: 'yes', components: { items: comps, total: 1500 } });
    expect(s.kind === 'resolved' && s.truncated).toBe(true);
  });
});

describe('частично загруженные коллекции', () => {
  it('total больше загруженного — явная пометка, иначе ничего', () => {
    expect(coverageNote(200, 340)).toBe('Показаны последние 200 из 340 рисков (по времени изменения). Счётчики и фильтры относятся только к показанным.');
    expect(coverageNote(12, 12)).toBeNull();
    expect(coverageNote(0, undefined)).toBeNull();
  });
});

describe('доступ к модели и её составу — зеркало объектных правил backend', () => {
  const u = (roles: Array<'Admin' | 'Modeler' | 'Analyst' | 'Viewer'>) => ({ id: ID(1), username: 'u', roles });
  it('опубликованная модель: состав читают все роли с infrastructure_published:read', () => {
    for (const r of ['Admin', 'Modeler', 'Analyst', 'Viewer'] as const) {
      expect(canReadModel(u([r]), 'published'), r).toBe(true);
      expect(canReadModelContent(u([r]), 'published'), r).toBe(true);
    }
  });
  it('черновик: состав — только при infrastructure_draft:manage; архив — только при model:publish', () => {
    expect(canReadModelContent(u(['Modeler']), 'draft')).toBe(true);
    expect(canReadModelContent(u(['Viewer']), 'draft')).toBe(false);
    expect(canReadModelContent(u(['Analyst']), 'validating')).toBe(false);
    expect(canReadModelContent(u(['Admin']), 'archived')).toBe(true);
    expect(canReadModelContent(u(['Viewer']), 'archived')).toBe(false);
  });
  it('без ролей — ни модели, ни состава; неизвестный статус — запрещено', () => {
    expect(canReadAnyModel(u([]))).toBe(false);
    expect(canReadAnyModel(u(['Viewer']))).toBe(true);
    expect(canReadModelContent(u(['Admin']), 'unknown')).toBe(false);
  });
});
