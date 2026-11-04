import { useMemo, useRef } from 'react';
import { Link, useNavigate } from 'react-router';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { newIdempotencyKey } from '../api/http';
import { useControlSets, useCreateRun, useModels, useParameterSets, useScenarios, type CreateRunInput } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, Field, Notice, PageHeader, Spinner } from '../components/ui';
import { useToast } from '../components/Toast';

const MAX_SEED = 2 ** 32 - 1;

// ASSUMED: верхняя граница итераций; фактическое ограничение нагрузки проверяет backend (422).
const MAX_ITERATIONS = 5_000;

const schema = z
  .object({
    model_id: z.string().min(1, 'Выберите опубликованную модель'),
    scenario_id: z.string().min(1, 'Выберите сценарий'),
    parameter_set_id: z.string().min(1, 'Выберите parameter set'),
    control_set_id: z.string(), // '' = Baseline
    mode: z.enum(['deterministic', 'monte_carlo']),
    master_seed: z.string().trim(),
    iterations: z.string().trim(),
  })
  .superRefine((v, ctx) => {
    if (v.master_seed !== '') {
      const n = Number(v.master_seed);
      if (!Number.isInteger(n) || n < 0 || n > MAX_SEED) ctx.addIssue({ code: 'custom', path: ['master_seed'], message: `Целое число от 0 до ${MAX_SEED}` });
    } else if (v.mode === 'monte_carlo') {
      ctx.addIssue({ code: 'custom', path: ['master_seed'], message: 'Для Monte Carlo master seed обязателен (воспроизводимость и paired-сравнение)' });
    }
    if (v.mode === 'monte_carlo') {
      const n = Number(v.iterations);
      if (!Number.isInteger(n) || n < 1 || n > MAX_ITERATIONS) ctx.addIssue({ code: 'custom', path: ['iterations'], message: `Целое число от 1 до ${MAX_ITERATIONS.toLocaleString('ru-RU')}` });
    }
  });
type Form = z.infer<typeof schema>;

export function RunCreatePage() {
  const { can } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const models = useModels('published');
  const scenarios = useScenarios();
  const params = useParameterSets();
  const controls = useControlSets();
  const create = useCreateRun();
  // Один ключ на попытку создания: повторная отправка той же формы после сетевой
  // ошибки не создаст дубликат. После успеха ключ обновляется.
  const idemKey = useRef(newIdempotencyKey());

  const { register, handleSubmit, watch, formState, setValue } = useForm<Form>({
    resolver: zodResolver(schema),
    defaultValues: { model_id: '', scenario_id: '', parameter_set_id: '', control_set_id: '', mode: 'monte_carlo', master_seed: '42', iterations: '10000' },
  });

  const modelId = watch('model_id');
  const mode = watch('mode');

  const scenarioOptions = useMemo(
    () => (scenarios.data?.items ?? []).filter((s) => !modelId || !s.model_id || s.model_id === modelId).filter((s) => !s.status || s.status === 'published'),
    [scenarios.data, modelId],
  );
  const paramOptions = useMemo(() => (params.data?.items ?? []).filter((p) => !p.status || p.status === 'published'), [params.data]);
  const controlOptions = useMemo(() => (controls.data?.items ?? []).filter((c) => !c.status || c.status === 'published'), [controls.data]);

  if (!can('run.create')) {
    return <Notice tone="warn">У вашей роли нет разрешения на создание запусков.</Notice>;
  }

  const loadErr = models.error || scenarios.error || params.error || controls.error;

  const onSubmit = handleSubmit(async (v) => {
    const body: CreateRunInput = {
      model_id: v.model_id,
      scenario_id: v.scenario_id,
      parameter_set_id: v.parameter_set_id,
      control_set_id: v.control_set_id || null,
      mode: v.mode,
      master_seed: v.master_seed === '' ? undefined : Number(v.master_seed),
      iterations: v.mode === 'monte_carlo' ? Number(v.iterations) : undefined,
    };
    const run = await create.mutateAsync({ body, idempotencyKey: idemKey.current }).catch(() => null);
    if (run) {
      idemKey.current = newIdempotencyKey();
      toast('Запуск поставлен в очередь');
      navigate(`/runs/${run.id}`);
    }
  });

  return (
    <>
      <PageHeader title="Новый запуск симуляции" subtitle={<Link to="/runs">Запуски</Link>} />
      {loadErr && <ErrorPanel error={loadErr} />}
      <Card>
        <form className="form form--grid" onSubmit={onSubmit} noValidate>
          <Field label="Инфраструктурная модель (published)" htmlFor="model_id" error={formState.errors.model_id?.message}>
            <select id="model_id" {...register('model_id', { onChange: () => setValue('scenario_id', '') })}>
              <option value="">{models.isLoading ? 'Загрузка…' : '— выберите —'}</option>
              {models.data?.items.map((m) => <option key={m.id} value={m.id}>{m.name} · v{String(m.version ?? '?')}</option>)}
            </select>
          </Field>
          <Field label="Сценарий" htmlFor="scenario_id" error={formState.errors.scenario_id?.message} hint={modelId && !scenarioOptions.length ? 'Для модели нет опубликованных сценариев' : undefined}>
            <select id="scenario_id" {...register('scenario_id')} disabled={!modelId}>
              <option value="">— выберите —</option>
              {scenarioOptions.map((s) => <option key={s.id} value={s.id}>{s.name}{s.version ? ` · v${String(s.version)}` : ''}</option>)}
            </select>
          </Field>
          <Field label="Parameter set" htmlFor="parameter_set_id" error={formState.errors.parameter_set_id?.message}>
            <select id="parameter_set_id" {...register('parameter_set_id')}>
              <option value="">— выберите —</option>
              {paramOptions.map((p) => <option key={p.id} value={p.id}>{p.name}{p.mode ? ` · ${p.mode}` : ''}</option>)}
            </select>
          </Field>
          <Field label="Защитные контроли" htmlFor="control_set_id" hint="Baseline — без контролей; Treated — с выбранным Control Set">
            <select id="control_set_id" {...register('control_set_id')}>
              <option value="">Baseline (без Control Set)</option>
              {controlOptions.map((c) => <option key={c.id} value={c.id}>Treated · {c.name}{c.version ? ` · v${String(c.version)}` : ''}</option>)}
            </select>
          </Field>
          <fieldset className="field">
            <legend>Режим</legend>
            <div className="radio-row">
              <label><input type="radio" value="deterministic" {...register('mode')} /> deterministic</label>
              <label><input type="radio" value="monte_carlo" {...register('mode')} /> monte_carlo</label>
            </div>
          </fieldset>
          <Field label="Master seed" htmlFor="master_seed" error={formState.errors.master_seed?.message} hint="Для paired-сравнения Baseline и Treated используйте один seed">
            <input id="master_seed" inputMode="numeric" {...register('master_seed')} />
          </Field>
          {mode === 'monte_carlo' && (
            <Field label="Количество итераций" htmlFor="iterations" error={formState.errors.iterations?.message}>
              <input id="iterations" inputMode="numeric" {...register('iterations')} />
            </Field>
          )}
          <div className="form__full">
            <ErrorPanel error={create.error} />
            <div className="form__actions">
              <Link to="/runs" className="btn">Отмена</Link>
              <button type="submit" className="btn btn--primary" disabled={create.isPending}>
                {create.isPending ? <Spinner inline label="Создание…" /> : mode === 'monte_carlo' ? 'Запустить Monte Carlo' : 'Запустить'}
              </button>
            </div>
          </div>
        </form>
      </Card>
    </>
  );
}
