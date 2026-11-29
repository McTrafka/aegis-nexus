// V14.6a: допуск версии внешнего датасета к обучению и feature mapping.
// Операции /api/v1/ml/external-training (OpenAPI 0.17.0-working): eligibility, список версий
// mapping, создание и правка черновика (PUT с If-Match), отправка (If-Match), approve/reject.
// Обучение на внешних данных в V14.6a отключено: здесь нет запуска обучения, моделей,
// inference и публикации. Значения ячеек датасета не запрашиваются и не показываются.

import { useMemo, useState } from 'react';
import { isApiError } from '../api/problem';
import {
  useCreateExperimentalMapping, useCreateFeatureMapping, useDecideFeatureMapping, useFeatureMapping, useFeatureMappings,
  useSubmitFeatureMapping, useTrainingEligibility, useUpdateFeatureMapping,
} from '../api/queries';
import type { ExternalDatasetVersionRead, FeatureMappingRead, FeatureMappingSummary } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { useToast } from '../components/Toast';
import { Card, Checksum, ConfirmDialog, DateTime, Field, Id, KeyValue, Modal, Notice, Spinner, StatusBadge } from '../components/ui';
import { checkReviewRationale } from '../lib/datasetReview';
import { formatPercent } from '../lib/format';
import {
  ALLOWED_ROLES, checkDraft, codeLabel, columnClass, draftFromMapping, mappingDecisionGate, mappingErrorHint, REQUIRED_MAPPING_APPROVALS,
  ROLE_LABEL, roleCounts, setFeatureType, setRole, setTransform, STATUS_LABEL, suggestMapping, toPayload, violationIndex,
  type FeatureType, type MappingDraft, type Role, type Transform,
} from '../lib/featureMapping';

type Version = ExternalDatasetVersionRead;

const OP_EDIT = 'POST /api/v1/ml/external-training/dataset-versions/{version_id}/mappings' as const;
const OP_DECIDE = 'POST /api/v1/ml/external-training/mappings/{mapping_id}/decisions' as const;
const OP_READ = 'GET /api/v1/ml/external-training/dataset-versions/{version_id}/training-eligibility' as const;

const ROLES: Role[] = ['feature', 'target', 'identifier', 'group', 'time', 'ignore'];

function Person({ id }: { id: string | null | undefined }) {
  const { user } = useAuth();
  if (!id) return <span className="muted">—</span>;
  return user?.id === id ? <strong>вы ({user.username})</strong> : <Id value={id} />;
}

/** Ошибка действия: стандартная панель, пояснение и нарушения mapping (только коды и указатели). */
function ActionError({ error, rows }: { error: unknown; rows?: string[] }) {
  if (!error) return null;
  const hint = isApiError(error) ? mappingErrorHint(error.status, error.code) : null;
  const problem = isApiError(error) ? (error.problem as unknown as { violations?: { pointer: string; code: string }[]; blockers?: { code: string }[] }) : null;
  return (
    <>
      <ErrorPanel error={error} compact />
      {hint && <Notice tone="warn">{hint}</Notice>}
      {problem?.violations && problem.violations.length > 0 && (
        <ul className="na__list">
          {problem.violations.map((v) => {
            const i = violationIndex(v.pointer);
            return <li key={`${v.pointer}-${v.code}`}><Icon name="alert" size={14} /> {i !== null && rows?.[i] ? <code>{rows[i]}</code> : <code>{v.pointer}</code>}: {codeLabel(v.code)}</li>;
          })}
        </ul>
      )}
      {problem?.blockers && problem.blockers.length > 0 && (
        <ul className="na__list">{problem.blockers.map((b) => <li key={b.code}><Icon name="alert" size={14} /> {codeLabel(b.code)}</li>)}</ul>
      )}
    </>
  );
}

// ---------- допуск к обучению ----------
function EligibilityPanel({ versionId }: { versionId: string }) {
  const q = useTrainingEligibility(versionId);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorPanel error={q.error} onRetry={() => q.refetch()} compact />;
  const e = q.data;
  if (!e) return null;
  return (
    <>
      <KeyValue items={[
        ['Допуск к внешнему обучению', e.eligible ? <strong key="e">да — блокеров нет</strong> : <span key="e">нет — блокеров: {e.blockers.length}</span>],
        ['Утверждённый mapping', e.approved_mapping ? <span key="m">v{e.approved_mapping.version_no} · <Checksum value={e.approved_mapping.mapping_checksum} />{e.approved_mapping.snapshot_valid ? '' : ' · состояние датасета изменилось'}</span> : '—'],
        ['Правила допуска', <code key="r">{e.rule_version}</code>],
        ['Проверено', <DateTime key="t" value={e.evaluated_at} />],
      ]} />
      {e.blockers.length > 0 && <ul className="na__list">{e.blockers.map((b) => <li key={b.code}><Icon name="alert" size={14} /> {codeLabel(b.code)} <span className="muted small">({b.code})</span></li>)}</ul>}
      <Notice tone="info">Обучение на внешних данных в V14.6a отключено (training_enabled: false). Утверждённый mapping фиксирует, как датасет будет использоваться, но ничего не обучает.</Notice>
    </>
  );
}

// ---------- редактор черновика ----------
function TransformEditor({ value, onChange, id }: { value: Transform; onChange: (t: Transform) => void; id: string }) {
  if (value.kind === 'numeric') {
    return (
      <span className="inline-controls">
        <select aria-label="Пропуски" id={`${id}-m`} value={value.missing} onChange={(e) => onChange({ ...value, missing: e.target.value as typeof value.missing })}>
          <option value="median">пропуски: медиана</option><option value="mean">пропуски: среднее</option><option value="zero">пропуски: 0</option>
        </select>
        <select aria-label="Масштаб" value={value.scale} onChange={(e) => onChange({ ...value, scale: e.target.value as typeof value.scale })}>
          <option value="zscore">z-score</option><option value="minmax">min-max</option><option value="none">без масштаба</option>
        </select>
        <select aria-label="Выбросы" value={value.outliers} onChange={(e) => onChange({ ...value, outliers: e.target.value as typeof value.outliers })}>
          <option value="none">выбросы: нет</option><option value="clip">clip</option><option value="winsorize">winsorize</option>
        </select>
      </span>
    );
  }
  if (value.kind === 'categorical') {
    return (
      <span className="inline-controls">
        <select aria-label="Пропуски" id={`${id}-m`} value={value.missing} onChange={(e) => onChange({ ...value, missing: e.target.value as typeof value.missing })}>
          <option value="category">пропуск — категория</option><option value="mode">пропуск — мода</option>
        </select>
        <input aria-label="Максимум категорий" type="number" min={2} max={100} value={value.max_categories} onChange={(e) => onChange({ ...value, max_categories: Number(e.target.value) })} />
        <input aria-label="Минимальная частота" type="number" min={1} max={100000} value={value.min_frequency} onChange={(e) => onChange({ ...value, min_frequency: Number(e.target.value) })} />
      </span>
    );
  }
  return (
    <select aria-label="Пропуски" id={`${id}-m`} value={value.missing} onChange={(e) => onChange({ ...value, missing: e.target.value as typeof value.missing })}>
      <option value="category">пропуск — категория</option><option value="false">пропуск — false</option><option value="true">пропуск — true</option>
    </select>
  );
}

/** ``holder``: mapping держателя права experimental_ml (issue #93) — создаётся и утверждается им одним. */
export function MappingEditor({ v, initial, mapping, etag, onDone, holder = false }: {
  v: Version; initial: MappingDraft; mapping: FeatureMappingRead | null; etag: string | null; onDone: (id: string) => void;
  holder?: boolean;
}) {
  const toast = useToast();
  const createTwoPerson = useCreateFeatureMapping(v.id);
  const createHolder = useCreateExperimentalMapping(v.id);
  const create = holder ? createHolder : createTwoPerson;
  const update = useUpdateFeatureMapping(v.id);
  const [draft, setDraft] = useState<MappingDraft>(initial);
  const issues = useMemo(() => checkDraft(draft, v), [draft, v]);
  const busy = create.isPending || update.isPending;
  const error = create.error ?? update.error;
  const byName = new Map(v.columns.map((c) => [c.normalized_name, c]));
  const split = draft.split;
  const setSplit = (patch: Partial<typeof split>) => setDraft({ ...draft, split: { ...split, ...patch } });

  const save = () => {
    const body = toPayload(draft);
    if (mapping) {
      update.mutate({ id: mapping.id, body, etag }, { onSuccess: (r) => { toast(`Черновик v${r.data.version_no} сохранён`); onDone(r.data.id); } });
    } else {
      create.mutate(body, { onSuccess: (r) => {
        toast(holder ? `Mapping v${r.data.version_no} утверждён держателем права` : `Создан черновик mapping v${r.data.version_no}`);
        onDone(r.data.id);
      } });
    }
  };

  return (
    <div className="form">
      <p className="muted small">
        Каждая колонка профиля сопоставляется ровно один раз. Предложение построено по профилю: target — профилированная колонка,
        group и identifier — по именам, переводы (*_ru), технические поля и seed прогона — ignored, подтверждённые исходы симуляции
        (post-simulation) — ignored до вашего решения. Классы чувствительности оценены по находкам;
        окончательно правила проверяет Backend и база данных.
      </p>
      {draft.notices && draft.notices.length > 0 && (
        <ul className="na__list" aria-label="Предупреждения предложения">
          {draft.notices.map((n) => <li key={n}><Icon name="alert" size={14} /> {n}</li>)}
        </ul>
      )}
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th>Колонка</th><th>Тип в профиле</th><th>Пропуски</th><th>Класс</th><th>Роль</th><th>Тип признака и обработка</th></tr></thead>
          <tbody>
            {draft.columns.map((c, i) => {
              const p = byName.get(c.column);
              const cls = p ? columnClass(p, v.findings) : 'none';
              const issue = issues.find((x) => x.column === c.column);
              return (
                <tr key={c.column} className={issue ? 'row--warn' : undefined}>
                  <td><code>{c.column}</code>{c.reason && <div className="muted small">{c.reason}</div>}{issue && <div className="field__error">{issue.message}</div>}</td>
                  <td>{p?.inferred_type ?? '—'}</td>
                  <td>{p ? formatPercent(p.missing_ratio, 1, true) : '—'}</td>
                  <td>{cls === 'none' ? <span className="muted">—</span> : <StatusBadge status={cls === 'secret' ? 'critical' : 'warn'} label={cls} />}</td>
                  <td>
                    <select aria-label={`Роль ${c.column}`} value={c.role} onChange={(e) => setDraft(setRole(draft, c.column, e.target.value as Role, v.columns))}>
                      {ROLES.map((r) => <option key={r} value={r} disabled={!ALLOWED_ROLES[cls].includes(r) || (r === 'target' && cls !== 'none')}>{ROLE_LABEL[r]}</option>)}
                    </select>
                  </td>
                  <td>
                    {c.role === 'feature' && (
                      <span className="inline-controls">
                        <select aria-label={`Тип признака ${c.column}`} value={c.feature_type ?? 'categorical'} onChange={(e) => setDraft(setFeatureType(draft, c.column, e.target.value as FeatureType, v.columns))}>
                          <option value="numeric">numeric</option><option value="categorical">categorical</option><option value="boolean">boolean</option>
                        </select>
                        {c.transform && <TransformEditor id={`tr-${i}`} value={c.transform} onChange={(t) => setDraft(setTransform(draft, c.column, t))} />}
                      </span>
                    )}
                    {c.role === 'time' && <span className="muted small">datetime</span>}
                    {c.role === 'target' && (
                      <span className="inline-controls">
                        <select aria-label="Вид target" value={draft.target.kind} onChange={(e) => {
                          const kind = e.target.value as MappingDraft['target']['kind'];
                          setDraft({ ...draft, target: { ...draft.target, kind, positive_label: kind === 'binary' ? (draft.target.positive_label ?? '1') : null }, split: { ...split, min_positive: kind === 'binary' ? (split.min_positive ?? { train: 5, validation: 2, test: 2 }) : null } });
                        }}>
                          <option value="continuous">continuous — числовая оценка</option><option value="binary">binary — два класса</option>
                        </select>
                        {draft.target.kind === 'binary' && (
                          <select aria-label="Положительный класс" value={draft.target.positive_label ?? '1'} onChange={(e) => setDraft({ ...draft, target: { ...draft.target, positive_label: e.target.value as '1' | 'true' } })}>
                            <option value="1">положительный: 1</option><option value="true">положительный: true</option>
                          </select>
                        )}
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <h3 className="card__subtitle">Разбиение (split)</h3>
      <div className="inline-form">
        <Field label="Стратегия" htmlFor="sp-strategy">
          <select id="sp-strategy" value={split.strategy} onChange={(e) => setSplit({ strategy: e.target.value as typeof split.strategy, embargo_seconds: 0 })}>
            <option value="group">group — по группам</option><option value="group_time">group_time</option><option value="time">time</option><option value="random_stratified">random_stratified (исключение)</option>
          </select>
        </Field>
        {(['train', 'validation', 'test'] as const).map((k) => (
          <Field key={k} label={`Доля ${k}, %`} htmlFor={`sp-${k}`}>
            <input id={`sp-${k}`} type="number" min={5} max={90} value={split.fractions_percent[k]} onChange={(e) => setSplit({ fractions_percent: { ...split.fractions_percent, [k]: Number(e.target.value) } })} />
          </Field>
        ))}
        {(['train', 'validation', 'test'] as const).map((k) => (
          <Field key={`r-${k}`} label={`Мин. строк ${k}`} htmlFor={`sp-r-${k}`}>
            <input id={`sp-r-${k}`} type="number" min={1} value={split.min_rows[k]} onChange={(e) => setSplit({ min_rows: { ...split.min_rows, [k]: Number(e.target.value) } })} />
          </Field>
        ))}
        {split.min_positive && (['train', 'validation', 'test'] as const).map((k) => (
          <Field key={`p-${k}`} label={`Мин. положительных ${k}`} htmlFor={`sp-p-${k}`}>
            <input id={`sp-p-${k}`} type="number" min={1} value={split.min_positive![k]} onChange={(e) => setSplit({ min_positive: { ...split.min_positive!, [k]: Number(e.target.value) } })} />
          </Field>
        ))}
        <Field label="Дедупликация" htmlFor="sp-dedup">
          <select id="sp-dedup" value={split.dedup} onChange={(e) => setSplit({ dedup: e.target.value as typeof split.dedup })}>
            <option value="none">нет</option><option value="exact">точные дубликаты</option>
          </select>
        </Field>
        {(split.strategy === 'time' || split.strategy === 'group_time') && (
          <Field label="Embargo, секунд" htmlFor="sp-embargo">
            <input id="sp-embargo" type="number" min={0} max={31536000} value={split.embargo_seconds} onChange={(e) => setSplit({ embargo_seconds: Number(e.target.value) })} />
          </Field>
        )}
      </div>
      {split.strategy === 'random_stratified' && (
        <Field label="Обоснование random_stratified" htmlFor="sp-just" hint="20–2000 символов: почему нет подходящих group/time и почему нет утечки. Без значений из датасета.">
          <textarea id="sp-just" rows={3} maxLength={2000} value={split.justification ?? ''} onChange={(e) => setSplit({ justification: e.target.value })} />
        </Field>
      )}

      {issues.filter((x) => !x.column).length > 0 && (
        <ul className="na__list">{issues.filter((x) => !x.column).map((x) => <li key={x.message}><Icon name="alert" size={14} /> {x.message}</li>)}</ul>
      )}
      <ActionError error={error} rows={draft.columns.map((c) => c.column)} />
      <div className="form__actions">
        <button type="button" className="btn btn--primary" disabled={busy || issues.length > 0} onClick={save}>
          {mapping ? 'Сохранить черновик' : holder ? 'Утвердить mapping держателя' : 'Создать черновик'}
        </button>
      </div>
    </div>
  );
}

// ---------- карточка mapping ----------
const decisionCols: Column<FeatureMappingRead['decisions'][number]>[] = [
  { key: 'at', header: 'Когда', render: (d) => <DateTime value={d.decided_at} /> },
  { key: 'd', header: 'Решение', render: (d) => <StatusBadge status={d.decision === 'approve' ? 'approved' : 'rejected'} label={d.decision === 'approve' ? 'Одобрение' : 'Отклонение'} /> },
  { key: 'by', header: 'Кто', render: (d) => <Person id={d.voter_id} /> },
];

function MappingDetail({ v, mappingId, onEdit, onNewVersion }: { v: Version; mappingId: string; onEdit: (m: FeatureMappingRead, etag: string | null) => void; onNewVersion: (m: FeatureMappingRead) => void }) {
  const { can, user } = useAuth();
  const toast = useToast();
  const q = useFeatureMapping(mappingId);
  const submit = useSubmitFeatureMapping(v.id);
  const decide = useDecideFeatureMapping(v.id);
  const [dialog, setDialog] = useState<null | 'submit' | 'approve' | 'reject'>(null);
  const [rationale, setRationale] = useState('');
  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorPanel error={q.error} onRetry={() => q.refetch()} />;
  const m = q.data?.data;
  const etag = q.data?.etag ?? null;
  if (!m) return null;
  const isAuthor = user?.id === m.created_by;
  const canEdit = can(OP_EDIT);
  const gate = mappingDecisionGate(m, user?.id, can(OP_DECIDE));
  const counts = roleCounts((m.mapping_document as { columns: { role: Role }[] }).columns ?? []);
  const rationaleError = rationale ? checkReviewRationale(rationale) : null;
  const close = () => { setDialog(null); setRationale(''); submit.reset(); decide.reset(); };

  return (
    <>
      <KeyValue items={[
        ['Статус', <StatusBadge key="s" status={m.status} label={STATUS_LABEL[m.status]} />],
        ['Версия mapping', `v${m.version_no}${m.based_on_mapping_id ? ' (на основе предыдущей)' : ''}`],
        ['Target', <span key="t"><code>{m.target_column}</code> · {m.target_kind}{m.positive_label ? ` · положительный класс ${m.positive_label}` : ''}</span>],
        ['Роли', `feature ${counts.feature} · group ${counts.group} · identifier ${counts.identifier} · time ${counts.time} · ignored ${counts.ignore}`],
        ['Split', m.split_strategy],
        ['Одобрений', `${m.approvals_count} из ${REQUIRED_MAPPING_APPROVALS}`],
        ['Автор', <Person key="a" id={m.created_by} />],
        ['Mapping checksum', <Checksum key="mc" value={m.mapping_checksum} />],
        ['Checksum профиля', <Checksum key="pc" value={m.profile_checksum} />],
        ['Policy snapshot', <Checksum key="ps" value={m.policy_snapshot_checksum} />],
        ['Отправлен', <DateTime key="sa" value={m.submitted_at} />],
        ['Решение', <DateTime key="da" value={m.decided_at} />],
      ]} />
      {m.status === 'submitted' && m.approvals_count === 1 && <Notice tone="info">Получено первое одобрение. Mapping будет утверждён после второго решения другого администратора.</Notice>}
      {m.status === 'approved' && <Notice tone="ok">Mapping утверждён двумя независимыми администраторами и неизменяем. Изменения — только новой версией.</Notice>}
      {m.status === 'superseded' && <Notice tone="info">Заменён более новой утверждённой версией mapping.</Notice>}
      {m.status === 'revoked' && <Notice tone="error">Отозван административной процедурой.</Notice>}
      <h3 className="card__subtitle">Решения</h3>
      <DataTable caption="Решения по mapping" columns={decisionCols} rows={m.decisions} rowKey={(d) => d.id} empty="Решений пока нет" />

      <div className="form__actions form__actions--start">
        {m.status === 'draft' && isAuthor && canEdit && <button type="button" className="btn" onClick={() => onEdit(m, etag)}>Изменить черновик</button>}
        {m.status === 'draft' && isAuthor && canEdit && <button type="button" className="btn btn--primary" onClick={() => setDialog('submit')}>Отправить на рассмотрение</button>}
        {m.status !== 'draft' && canEdit && <button type="button" className="btn" onClick={() => onNewVersion(m)}>Новая версия на основе этой</button>}
        {m.status === 'submitted' && can(OP_DECIDE) && (
          <>
            <button type="button" className="btn btn--primary" disabled={!gate.allowed} onClick={() => setDialog('approve')}>Одобрить</button>
            <button type="button" className="btn btn--danger" disabled={!gate.allowed} onClick={() => setDialog('reject')}>Отклонить</button>
          </>
        )}
      </div>
      {m.status === 'submitted' && can(OP_DECIDE) && !gate.allowed && <ul className="na__list">{gate.reasons.map((r) => <li key={r}><Icon name="alert" size={14} /> {r}</li>)}</ul>}
      {m.status === 'draft' && !isAuthor && <p className="muted small">Изменять и отправлять черновик может только его автор.</p>}

      <ConfirmDialog open={dialog === 'submit'} title={`Отправить mapping v${m.version_no} на рассмотрение?`} confirmLabel="Отправить" busy={submit.isPending} onCancel={close}
        onConfirm={() => submit.mutate({ id: m.id, etag }, { onSuccess: () => { toast('Mapping отправлен на рассмотрение'); close(); } })}>
        <p>После отправки mapping неизменяем. Решение принимают два администратора — не вы и не создатель версии датасета. Фиксируется checksum <Checksum value={m.mapping_checksum} /> и снимок политики датасета.</p>
        <ActionError error={submit.error} rows={(m.mapping_document as { columns: { column: string }[] }).columns?.map((c) => c.column)} />
      </ConfirmDialog>

      <ConfirmDialog open={dialog === 'approve' || dialog === 'reject'} title={dialog === 'reject' ? `Отклонить mapping v${m.version_no}?` : `Одобрить mapping v${m.version_no}?`}
        confirmLabel={dialog === 'reject' ? 'Отклонить окончательно' : 'Одобрить'} danger={dialog === 'reject'} busy={decide.isPending} confirmDisabled={!rationale || !!rationaleError}
        onCancel={close}
        onConfirm={() => dialog && dialog !== 'submit' && decide.mutate({
          id: m.id,
          body: { decision: dialog, rationale: rationale.trim(), mapping_checksum: m.mapping_checksum, policy_snapshot_checksum: m.policy_snapshot_checksum ?? '' },
        }, { onSuccess: (r) => { toast(r.data.status === 'approved' ? 'Mapping утверждён' : r.data.status === 'rejected' ? 'Mapping отклонён' : 'Одобрение записано — ожидается второе решение'); close(); } })}>
        {dialog === 'reject' ? <p>Отклонение окончательно: mapping перейдёт в rejected сразу.</p>
          : <p>{m.approvals_count === 0 ? 'Это первое одобрение: mapping останется на рассмотрении до второго независимого решения.' : 'Это второе одобрение: mapping будет утверждён и станет неизменяемым; прежний утверждённый mapping этой версии будет заменён.'}</p>}
        <p className="small">Решение привязано к checksum mapping <Checksum value={m.mapping_checksum} /> и снимку политики <Checksum value={m.policy_snapshot_checksum} />.</p>
        <Field label="Обоснование" htmlFor="fm-rationale" error={rationaleError ?? undefined} hint="10–2000 символов. Не вставляйте значения из датасета. Обоснование не попадает в аудит.">
          <textarea id="fm-rationale" rows={4} maxLength={2000} value={rationale} onChange={(e) => setRationale(e.target.value)} />
        </Field>
        <ActionError error={decide.error} />
      </ConfirmDialog>
    </>
  );
}

const listCols: Column<FeatureMappingSummary>[] = [
  { key: 'v', header: 'Версия', render: (m) => `v${m.version_no}` },
  { key: 's', header: 'Статус', render: (m) => <StatusBadge status={m.status} label={STATUS_LABEL[m.status]} /> },
  { key: 'sp', header: 'Split', render: (m) => m.split_strategy },
  { key: 'c', header: 'Checksum', render: (m) => <Checksum value={m.mapping_checksum} /> },
  { key: 'by', header: 'Автор', render: (m) => <Person id={m.created_by} /> },
  { key: 'at', header: 'Создан', render: (m) => <DateTime value={m.created_at} /> },
];

export function FeatureMappingCard({ v }: { v: Version }) {
  const { can } = useAuth();
  const list = useFeatureMappings(v.id);
  const eligibility = useTrainingEligibility(v.id);
  const [selected, setSelected] = useState<string | null>(null);
  const [editor, setEditor] = useState<null | { draft: MappingDraft; mapping: FeatureMappingRead | null; etag: string | null; title: string }>(null);
  if (!can(OP_READ)) return null;
  const canEdit = can(OP_EDIT);
  const eligible = eligibility.data?.eligible ?? false;
  const current = selected ?? list.data?.items[0]?.id ?? null;

  return (
    <Card title="Feature mapping и допуск к обучению" actions={canEdit && eligible ? (
      <button type="button" className="btn btn--sm" onClick={() => setEditor({ draft: suggestMapping(v), mapping: null, etag: null, title: 'Новый feature mapping' })}>Создать mapping</button>
    ) : undefined}>
      <EligibilityPanel versionId={v.id} />
      <h3 className="card__subtitle">Версии mapping</h3>
      <DataTable caption="Версии feature mapping" columns={listCols} rows={list.data?.items} rowKey={(m) => m.id} loading={list.isLoading} error={list.error}
        onRetry={() => list.refetch()} onRowClick={(m) => setSelected(m.id)}
        empty={eligible ? 'Mapping ещё не создан' : 'Mapping можно создать только для версии, допущенной к внешнему обучению'} />
      {current && (
        <MappingDetail key={current} v={v} mappingId={current}
          onEdit={(m, etag) => setEditor({ draft: draftFromMapping(m, false), mapping: m, etag, title: `Черновик mapping v${m.version_no}` })}
          onNewVersion={(m) => setEditor({ draft: draftFromMapping(m, true), mapping: null, etag: null, title: `Новая версия на основе v${m.version_no}` })} />
      )}
      <Modal open={!!editor} title={editor?.title ?? ''} onClose={() => setEditor(null)}>
        {editor && <MappingEditor v={v} initial={editor.draft} mapping={editor.mapping} etag={editor.etag} onDone={(id) => { setSelected(id); setEditor(null); }} />}
      </Modal>
    </Card>
  );
}
