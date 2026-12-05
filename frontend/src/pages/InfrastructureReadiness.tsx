// 0.20.0 (issue #83): внешний набор для модели инфраструктуры.
// Решение Project Lead (2026-11-29): импорт из набора выполняет только учётная запись с отдельным серверным
// правом (aegisadmin в первом пилоте). Карточка показывает проверки сервера
// (GET …/infrastructure-readiness) и кнопку «Создать модель из набора» — только этой учётной записи.
// Импорт дальше идёт обычным путём validate → preview → commit на странице импорта.

import { useState } from 'react';
import { useNavigate } from 'react-router';
import { isApiError } from '../api/problem';
import { useImportFromDataset, useInfrastructureReadiness } from '../api/queries';
import type { ExternalDatasetVersionRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { useToast } from '../components/Toast';
import { Card, Checksum, ConfirmDialog, Field, KeyValue, Notice, Spinner, StatusBadge } from '../components/ui';
import { CHECK_LABEL, infrastructureErrorHint, reasonLabel, summarizeReadiness } from '../lib/infrastructureDataset';
import { consoleUrl } from '../routes';
import { t } from '../i18n/core';

const OP_IMPORT = 'POST /api/v1/imports/from-dataset-version' as const;

export function InfrastructureReadinessCard({ v }: { v: ExternalDatasetVersionRead }) {
  const { can } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const readiness = useInfrastructureReadiness(v.id);
  const importer = useImportFromDataset();
  const [open, setOpen] = useState(false);
  const [modelName, setModelName] = useState('');
  const s = readiness.data;
  const summary = summarizeReadiness(s);
  const close = () => { setOpen(false); setModelName(''); importer.reset(); };
  const hint = isApiError(importer.error) ? infrastructureErrorHint(importer.error.status, importer.error.code) : null;

  return (
    <Card title={t('infra.irTitle')} actions={s && <StatusBadge status={s.ready ? 'valid' : 'failed'} label={s.ready ? t('infra.irChecksPassed') : t('infra.irHasIssues')} />}>
      <div data-testid="infra-readiness">
        <p className="muted small">
          {t('infra.irSchemaPre')} <code>infrastructure-records-1.0</code>. {t('infra.irIntro')}
        </p>
        {readiness.isLoading && <Spinner />}
        {readiness.error && <ErrorPanel error={readiness.error} onRetry={() => readiness.refetch()} />}
        {s && (
          <>
            <ul className="na__list" data-testid="infra-readiness-checks">
              {s.checks.map((c) => (
                <li key={c.code} data-testid={`infra-check-${c.code}`} data-passed={c.passed ? 'true' : 'false'}>
                  <Icon name={c.passed ? 'check' : 'alert'} size={14} /> {CHECK_LABEL[c.code]}
                  {!c.passed && c.reasons.length > 0 && <span className="muted small"> — {c.reasons.map(reasonLabel).join('; ')}</span>}
                </li>
              ))}
            </ul>
            <KeyValue items={[
              [t('infra.irChecksum'), <Checksum key="f" value={s.source_sha256} />],
              [t('infra.irRecords'), s.records ? t('infra.irRecordsValue', { c: s.records.component ?? 0, d: s.records.dependency ?? 0, s: s.records.business_service ?? 0 }) : '—'],
            ]} />
            {summary.blockedBy === 'right' && (
              <Notice tone="info"><span data-testid="infra-readiness-not-granted">{t('infra.irNotGranted')}</span></Notice>
            )}
            {can(OP_IMPORT) && s.can_import && (
              <div className="form__actions form__actions--start">
                <button type="button" className="btn btn--accent" data-testid="infra-import" onClick={() => setOpen(true)}>{t('infra.irCreateModel')}</button>
              </div>
            )}
          </>
        )}
      </div>

      <ConfirmDialog open={open} title={t('infra.irConfirmTitle')} confirmLabel={t('infra.irConfirmLabel')} busy={importer.isPending}
        onCancel={close}
        onConfirm={() => importer.mutate({ dataset_version_id: v.id, model_name: modelName.trim() || null }, {
          onSuccess: (r) => { toast(t('infra.irToast')); close(); navigate(consoleUrl.importJob(r.import_id)); },
        })}>
        <p>{t('infra.irConfirmBody')}</p>
        <Field label={t('infra.irModelName')} htmlFor="infra-model-name" hint={t('infra.irModelNameHint')}>
          <input id="infra-model-name" maxLength={200} value={modelName} onChange={(e) => setModelName(e.target.value)} />
        </Field>
        <ErrorPanel error={importer.error} compact />
        {hint && <Notice tone="warn">{hint}</Notice>}
      </ConfirmDialog>
    </Card>
  );
}
