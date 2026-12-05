// Настройки (ТЗ v2.0, раздел 8). Первый экран — состояние конфигурации.
// В API 0.13.0 нет операций настроек, поэтому доступна только сводка сеанса и системы.

import type { ReactNode } from 'react';
import { OPENAPI_VERSION } from '../api/contractVersion';
import { USED_OPERATIONS } from '../api/client';
import { useApiContract, useLive, useMlCapabilities, useReady, useSimulationCapabilities, useVersion } from '../api/queries';
import { ErrorPanel } from '../components/ErrorPanel';
import { flatten } from '../lib/csv';
import { useAuth } from '../auth/AuthProvider';
import { NotInApi } from '../components/blocks';
import { Icon, type IconName } from '../components/Icon';
import { Card, KeyValue, PageHeader, Spinner, StatusBadge, statusText } from '../components/ui';
import { readyState, type ReadyTone } from '../lib/health';
import { ENVIRONMENT_LABEL, roleLabel } from '../lib/labels';
import { t } from '../i18n/core';

const sections = (): Array<{ icon: IconName; title: string; needs: string[] }> => [
  { icon: 'building', title: t('common.setCompany'), needs: [t('common.setCompanyNeeds1'), t('common.setCompanyNeeds2')] },
  { icon: 'user', title: t('common.setUsers'), needs: [t('common.setUsersNeeds1'), t('common.setUsersNeeds2')] },
  { icon: 'plug', title: t('common.setIntegrations'), needs: [t('common.setIntegrationsNeeds1'), t('common.setIntegrationsNeeds2')] },
  { icon: 'target', title: t('common.navSimulation'), needs: [t('common.setSimNeeds1'), t('common.setSimNeeds2')] },
  { icon: 'scale', title: t('common.setMethod'), needs: [t('common.setMethodNeeds1'), t('common.setMethodNeeds2')] },
  { icon: 'bell', title: t('common.setNotify'), needs: [t('common.setNotifyNeeds1'), t('common.setNotifyNeeds2')] },
];

/**
 * Карточка «Система». Версии показываются информационно:
 * - «Контракт API backend» — /api/v1/api-contract (версия замороженного API-контракта, сейчас 1.0 · frozen);
 * - «OpenAPI сборки frontend» — версия OpenAPI-документа, по которому сгенерированы типы frontend.
 * Это разные сущности, их прямое неравенство не означает несовместимость. Текущий API не отдаёт
 * проверяемого сигнала несовместимости frontend и backend, поэтому предупреждение не показывается.
 */
export function SystemCard(p: {
  ready: { tone: ReadyTone; text: string };
  live: string;
  database?: string;
  backendVersion?: string;
  backendContract?: { version: string; status: string };
  frontendOpenapi: string;
  usedOperations: number;
}) {
  return (
    <Card title={t('common.navSystem')}>
      <KeyValue
        items={[
          [t('common.setApiReady'), <span className={`health-value--${p.ready.tone}`}>{p.ready.text}</span>],
          [t('common.setApiLive'), p.live === 'loading' ? <Spinner inline label="" /> : <StatusBadge status={p.live} />],
          [t('common.setDb'), p.database ? <StatusBadge status={p.database} /> : '—'],
          [t('common.setBackendVer'), p.backendVersion ?? '—'],
          [t('common.setBackendContract'), p.backendContract ? `${p.backendContract.version} · ${statusText(p.backendContract.status)}` : '—'],
          [t('common.setFrontendOpenapi'), p.frontendOpenapi],
          [t('common.setUsedOps'), p.usedOperations],
        ]}
      />
    </Card>
  );
}

const techValue = (v: unknown): string => String(v).split('; ').map(statusText).join('; ');
const yesNo = (v: unknown) => (v === true ? t('common.stTrue') : v === false ? t('common.stFalse') : '—');
const at = (o: unknown, path: string): unknown => path.split('.').reduce<unknown>((x, k) => (x && typeof x === 'object' ? (x as Record<string, unknown>)[k] : undefined), o);
const modeLabel = (m: string): string => (m === 'deterministic' ? t('common.runModeStep') : m === 'monte_carlo' ? t('common.setModeMc') : m);

/** Возможности моделирования понятными словами; исходные значения — в «Технических значениях». */
function simulationSummary(caps: unknown): Array<[string, string]> {
  const modes = at(caps, 'active_modes');
  return [
    [t('common.setModes'), Array.isArray(modes) ? modes.map((m) => modeLabel(String(m))).join(', ') : '—'],
    [t('common.setMaxIter'), String(at(caps, 'foundations.monte_carlo.max_iterations') ?? '—')],
    [t('common.setControlsInCalc'), yesNo(at(caps, 'foundations.controls.executable'))],
    [t('common.setCompare'), yesNo(at(caps, 'foundations.comparison.executable'))],
    [t('common.setAiExplain'), at(caps, 'llm_explanation.enabled') === true ? t('common.setAiOn') : t('common.setAiOff')],
  ];
}

function mlSummary(caps: unknown): Array<[string, ReactNode]> {
  return [
    [t('common.mlSyntheticOnly'), yesNo(at(caps, 'synthetic_only'))],
    [t('common.setLocalOnServer'), yesNo(at(caps, 'local_execution') === true && at(caps, 'cloud_services') === false)],
    [t('common.setAlgorithm'), <code key="alg">{String(at(caps, 'algorithm') ?? '—')}</code>],
    [t('common.setMinRows'), String(at(caps, 'minimum_training_rows') ?? '—')],
  ];
}

export function SettingsPage() {
  const { user, roles } = useAuth();
  const ready = useReady();
  const version = useVersion();
  const live = useLive();
  const contract = useApiContract();
  const simCaps = useSimulationCapabilities();
  const mlCaps = useMlCapabilities();
  const st = readyState(ready);

  return (
    <>
      <PageHeader title={t('common.setTitle')} subtitle={t('common.setSub')} />

      <div className="grid-2">
        <Card title={t('common.setSession')}>
          <KeyValue
            items={[
              [t('common.setUser'), user?.username ?? '—'],
              [t('common.setRoles'), roles.length ? roles.map(roleLabel).join(', ') : t('common.stFalse')],
              [t('common.setAuth'), t('common.setAuthValue')],
            ]}
          />
        </Card>
        <SystemCard
          ready={st}
          live={live.isLoading ? 'loading' : live.error ? 'down' : (live.data?.status ?? 'unknown')}
          database={ready.data?.database}
          backendVersion={version.data ? `${version.data.version} · ${ENVIRONMENT_LABEL[version.data.environment] ?? version.data.environment}` : undefined}
          backendContract={contract.data}
          frontendOpenapi={OPENAPI_VERSION}
          usedOperations={USED_OPERATIONS.length}
        />
      </div>

      <div className="grid-2">
        <Card title={t('common.setSimCaps')}>
          {simCaps.isLoading ? <Spinner /> : simCaps.error ? <ErrorPanel error={simCaps.error} compact onRetry={() => simCaps.refetch()} /> : (
            <>
              <KeyValue items={simulationSummary(simCaps.data)} />
              <details className="tech-details">
                <summary>{t('common.setTechValues')}</summary>
                <KeyValue items={flatten(simCaps.data ?? {}).slice(0, 30).map(([k, v]) => [<code key={k}>{k}</code>, v === null || v === undefined ? '—' : techValue(v)])} />
              </details>
            </>
          )}
        </Card>
        <Card title={t('common.setMl')}>
          {mlCaps.isLoading ? <Spinner /> : mlCaps.error ? <ErrorPanel error={mlCaps.error} compact onRetry={() => mlCaps.refetch()} /> : (
            <>
              <KeyValue items={mlSummary(mlCaps.data)} />
              <details className="tech-details">
                <summary>{t('common.setTechValues')}</summary>
                <KeyValue items={flatten(mlCaps.data ?? {}).slice(0, 30).map(([k, v]) => [<code key={k}>{k}</code>, v === null || v === undefined ? '—' : techValue(v)])} />
              </details>
            </>
          )}
        </Card>
      </div>

      <h2 className="section-title">{t('common.setSubsections')}</h2>
      <div className="settings-grid">
        {sections().map((s) => (
          <section key={s.title} className="settings-tile" aria-label={s.title}>
            <div className="settings-tile__head"><Icon name={s.icon} size={22} /> {s.title}</div>
            <NotInApi title={t('common.setNoOps')} needs={s.needs} />
          </section>
        ))}
      </div>
    </>
  );
}
