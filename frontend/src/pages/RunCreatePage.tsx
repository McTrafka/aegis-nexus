import { useMemo, useRef } from 'react';
import { Link, useNavigate } from 'react-router';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { newIdempotencyKey } from '../api/http';
import { useControlSets, useCreateRun, useModels, useParameterSets, useScenarios } from '../api/queries';
import type { RunCreate } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, Field, KeyValue, Notice, PageHeader, Spinner } from '../components/ui';
import { useToast } from '../components/Toast';

// RunCreate: master_seed 0..2^64-1 (в UI — до Number.MAX_SAFE_INTEGER, чтобы не терять точность JSON-числа),
// iterations 1..5000.
const MAX_SEED = Number.MAX_SAFE_INTEGER;
const MAX_ITERATIONS = 5000;

const schema = z
  .object({
    scenario_version_id: z.string().min(1, 'Выберите опубликованную версию сценария'),
    // Поля не отключаются через disabled: RHF передал бы для них undefined
    parameter_set_version_id: z.string().min(1, 'Выберите опубликованный parameter set'),
    control_set_id: z.string(), // '' = Baseline
    master_seed: z.string().trim(),
    iterations: z.string().trim(),
    include_trace: z.boolean(),
  })
  .superRefine((v, ctx) => {
    const n = Number(v.master_seed);
    if (v.master_seed === '' || !Number.isInteger(n) || n < 0 || n > MAX_SEED) {
      ctx.addIssue({ code: 'custom', path: ['master_seed'], message: `Целое число от 0 до ${MAX_SEED}` });
    }
    if (v.iterations !== '') {
      const it = Number(v.iterations);
      if (!Number.isInteger(it) || it < 1 || it > MAX_ITERATIONS) ctx.addIssue({ code: 'custom', path: ['iterations'], message: `Целое число от 1 до ${MAX_ITERATIONS}` });
    }
  });
type Form = z.infer<typeof schema>;

export function RunCreatePage() {
  const { can } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const scenarios = useScenarios();
  const params = useParameterSets();
  const controls = useControlSets();
  const models = useModels();
  const create = useCreateRun();
  // Один ключ на попытку: повтор после сетевой ошибки не создаст дубликат.
  const idemKey = useRef(newIdempotencyKey());

  const { register, handleSubmit, watch, formState, setValue } = useForm<Form>({
    resolver: zodResolver(schema),
    defaultValues: { scenario_version_id: '', parameter_set_version_id: '', control_set_id: '', master_seed: '9090', iterations: '', include_trace: true },
  });

  const scenarioId = watch('scenario_version_id');
  const psId = watch('parameter_set_version_id');

  const publishedScenarios = useMemo(() => (scenarios.data?.items ?? []).filter((s) => s.status === 'published'), [scenarios.data]);
  const scenario = publishedScenarios.find((s) => s.version_id === scenarioId);
  const modelId = scenario?.model_id;
  const paramOptions = useMemo(
    () => (params.data?.items ?? []).filter((p) => p.status === 'published' && (!modelId || p.model_id === modelId)),
    [params.data, modelId],
  );
  const controlOptions = useMemo(
    () => (controls.data?.items ?? []).filter((c) => c.status === 'published' && (!modelId || c.model_id === modelId)),
    [controls.data, modelId],
  );
  const ps = paramOptions.find((p) => p.id === psId);
  const model = models.data?.items.find((m) => m.id === modelId);

  if (!can('run.create')) return <Notice tone="warn">У вашей роли нет разрешения на создание запусков.</Notice>;

  const loadErr = scenarios.error || params.error || controls.error;

  const onSubmit = handleSubmit(async (v) => {
    const body: RunCreate = {
      scenario_version_id: v.scenario_version_id,
      parameter_set_version_id: v.parameter_set_version_id,
      master_seed: Number(v.master_seed),
      include_trace: v.include_trace,
    };
    if (v.control_set_id) body.control_set_id = v.control_set_id; // baseline — без control_set_id
    if (v.iterations !== '') body.iterations = Number(v.iterations);
    const accepted = await create.mutateAsync({ body, idempotencyKey: idemKey.current }).catch(() => null);
    if (accepted) {
      idemKey.current = newIdempotencyKey();
      toast(`Запуск принят: ${accepted.status}`);
      navigate(`/runs/${accepted.run_id}`);
    }
  });

  return (
    <>
      <PageHeader title="Новый запуск симуляции" subtitle={<Link to="/runs">Запуски</Link>} />
      {loadErr && <ErrorPanel error={loadErr} />}
      <Card>
        <form className="form form--grid" onSubmit={onSubmit} noValidate>
          <Field label="Версия сценария (published)" htmlFor="scenario_version_id" error={formState.errors.scenario_version_id?.message} hint={!scenarios.isLoading && !publishedScenarios.length ? 'Нет опубликованных сценариев' : undefined}>
            <select
              id="scenario_version_id"
              {...register('scenario_version_id', {
                onChange: () => {
                  setValue('parameter_set_version_id', '');
                  setValue('control_set_id', '');
                },
              })}
            >
              <option value="">{scenarios.isLoading ? 'Загрузка…' : '— выберите —'}</option>
              {publishedScenarios.map((s) => <option key={s.version_id} value={s.version_id}>{s.name} · v{s.version_no}</option>)}
            </select>
          </Field>
          <Field label="Parameter set (published, той же модели)" htmlFor="parameter_set_version_id" error={formState.errors.parameter_set_version_id?.message} hint={scenarioId && !paramOptions.length ? 'Для модели сценария нет опубликованных parameter sets' : undefined}>
            <select id="parameter_set_version_id" {...register('parameter_set_version_id')}>
              <option value="">— выберите —</option>
              {paramOptions.map((p) => <option key={p.id} value={p.id}>{p.name} · v{p.version_no} · {p.mode}</option>)}
            </select>
          </Field>
          <Field label="Защитные контроли" htmlFor="control_set_id" hint="Baseline — без control_set_id; Treated — только опубликованный Control Set той же модели">
            <select id="control_set_id" {...register('control_set_id')}>
              <option value="">Baseline (без Control Set)</option>
              {controlOptions.map((c) => <option key={c.id} value={c.id}>Treated · {c.name} · v{c.version_no} · {c.effect_count} эфф.</option>)}
            </select>
          </Field>
          <Field label="Master seed" htmlFor="master_seed" error={formState.errors.master_seed?.message} hint="Для paired-сравнения Baseline и Treated используйте один seed">
            <input id="master_seed" inputMode="numeric" {...register('master_seed')} />
          </Field>
          <Field
            label="Итерации (необязательно, 1…5000)"
            htmlFor="iterations"
            error={formState.errors.iterations?.message}
            hint={ps ? (ps.mode === 'monte_carlo' ? `Пусто — из parameter set: ${ps.monte_carlo_iterations ?? 'по умолчанию backend'}` : 'Parameter set в режиме deterministic — обычно оставьте пустым') : undefined}
          >
            <input id="iterations" inputMode="numeric" {...register('iterations')} />
          </Field>
          <fieldset className="field">
            <legend>Трассировка</legend>
            <label className="check"><input type="checkbox" {...register('include_trace')} /> include_trace — сохранить каскад событий</label>
          </fieldset>

          {scenario && (
            <div className="form__full">
              <KeyValue
                items={[
                  ['Модель', model ? `${model.name} · v${model.version_no}` : scenario.model_id],
                  ['Сценарий', `${scenario.name} · v${scenario.version_no} · ${scenario.validation_status}`],
                  ['Parameter set', ps ? `${ps.name} · ${ps.mode} · max_steps ${ps.max_steps}` : '—'],
                ]}
              />
            </div>
          )}

          <div className="form__full">
            <ErrorPanel error={create.error} />
            <div className="form__actions">
              <Link to="/runs" className="btn">Отмена</Link>
              <button type="submit" className="btn btn--primary" disabled={create.isPending}>
                {create.isPending ? <Spinner inline label="Создание…" /> : 'Запустить'}
              </button>
            </div>
          </div>
        </form>
      </Card>
    </>
  );
}
