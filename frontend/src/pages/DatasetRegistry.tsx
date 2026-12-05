// V14.5: реестр внешних датасетов организации — GET /ml/external-datasets/uploads
// (status, sort, limit, offset — ровно параметры контракта). Последняя версия, блокеры и состояние
// approval берутся из существующих операций profiles и review-history по строке. Поля uploader
// в ExternalDatasetAssetRead нет — колонки «Загрузил» нет.

import { useEffect, useMemo } from 'react';
import { useSearchParams } from 'react-router';
import { useExternalProfiles, useExternalUploads, useReviewHistory } from '../api/queries';
import type { ExternalDatasetAssetRead, ExternalDatasetAssetStatus, ExternalDatasetVersionRead } from '../api/types';
import { DataTable, type Column } from '../components/DataTable';
import { Card, DateTime, Pager, StatusBadge, statusText } from '../components/ui';
import { approvalLabel, ASSET_STATUSES, PAGE_SIZES, summarizeReview } from '../lib/datasetReview';
import { formatBytes } from '../lib/externalDatasets';
import { t } from '../i18n/core';

type Asset = ExternalDatasetAssetRead;
type Version = ExternalDatasetVersionRead;

/** Статусы, у которых уже может быть версия профиля. */
const HAS_VERSION: ExternalDatasetAssetStatus[] = ['profiled', 'review_required', 'approved', 'rejected', 'failed'];
const REVIEWED: Version['status'][] = ['review_required', 'approved', 'rejected'];

function useLatestVersion(asset: Asset): { latest: Version | null; loading: boolean } {
  const enabled = HAS_VERSION.includes(asset.status);
  const q = useExternalProfiles(enabled ? asset.id : '', 0);
  const latest = q.data?.reduce<Version | null>((a, v) => (!a || v.version_no > a.version_no ? v : a), null) ?? null;
  return { latest, loading: enabled && q.isLoading };
}

function LatestVersionCell({ asset }: { asset: Asset }) {
  const { latest, loading } = useLatestVersion(asset);
  if (loading) return <span className="muted">…</span>;
  return latest ? <><strong>v{latest.version_no}</strong> <StatusBadge status={latest.status} /></> : <span className="muted">—</span>;
}

function BlockersCell({ asset }: { asset: Asset }) {
  const { latest, loading } = useLatestVersion(asset);
  if (loading) return <span className="muted">…</span>;
  if (!latest) return <span className="muted">—</span>;
  const n = latest.policy.blockers.length;
  return n === 0 ? <span>0</span> : <span className="badge badge--warn">{n}</span>;
}

function ApprovalCell({ asset }: { asset: Asset }) {
  const { latest } = useLatestVersion(asset);
  const history = useReviewHistory(latest && REVIEWED.includes(latest.status) ? latest.id : null);
  const summary = history.data ? summarizeReview(history.data) : null;
  return <span>{approvalLabel(latest?.status ?? asset.status, summary)}</span>;
}

const buildColumns = (onOpen: (assetId: string) => void): Column<Asset>[] => [
  { key: 'file', header: t('ml.regFile'), render: (a) => <button type="button" className="linklike" data-asset-id={a.id} onClick={() => onOpen(a.id)} aria-label={t('ml.regOpenAria', { name: a.original_filename })}><strong>{a.original_filename}</strong></button> },
  { key: 'fmt', header: t('ml.extFormat'), render: (a) => a.asset_format.toUpperCase() },
  { key: 'size', header: t('ml.extSize'), align: 'right', render: (a) => formatBytes(a.byte_size) },
  { key: 'status', header: t('ml.status'), render: (a) => <StatusBadge status={a.status} /> },
  { key: 'at', header: t('ml.regDate'), render: (a) => <DateTime value={a.created_at} /> },
  { key: 'ver', header: t('ml.regLatestVersion'), render: (a) => <LatestVersionCell asset={a} /> },
  { key: 'blk', header: t('ml.regBlockers'), align: 'right', render: (a) => <BlockersCell asset={a} /> },
  { key: 'appr', header: t('ml.regApproval'), render: (a) => <ApprovalCell asset={a} /> },
];

export function DatasetRegistry({ onOpen, restoreFocusId = '', onFocusRestored }: { onOpen: (assetId: string) => void; restoreFocusId?: string; onFocusRestored?: () => void }) {
  const [params, setParams] = useSearchParams();
  const status = (ASSET_STATUSES as string[]).includes(params.get('status') ?? '') ? (params.get('status') as ExternalDatasetAssetStatus) : null;
  const sort = params.get('sort') === 'oldest' ? 'oldest' : 'newest';
  const limitRaw = Number(params.get('limit'));
  const limit = (PAGE_SIZES as readonly number[]).includes(limitRaw) ? limitRaw : PAGE_SIZES[0];
  const offset = Math.max(0, Number(params.get('offset')) || 0);
  const q = useExternalUploads({ status, sort, limit, offset });
  const columns = useMemo(() => buildColumns(onOpen), [onOpen]);
  const rows = q.data?.items;
  // возврат фокуса на кнопку строки после закрытия карточки (строки могут загрузиться позже)
  useEffect(() => {
    if (!restoreFocusId || !rows) return;
    const btn = Array.from(document.querySelectorAll<HTMLElement>('button[data-asset-id]')).find((b) => b.dataset.assetId === restoreFocusId);
    if (btn) {
      btn.focus();
      onFocusRestored?.();
    }
  }, [restoreFocusId, rows, onFocusRestored]);

  const set = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) (v ? next.set(k, v) : next.delete(k));
    if (!('offset' in patch)) next.delete('offset');
    setParams(next);
  };

  return (
    <Card title={t('ml.regTitle')} actions={q.data && <span className="muted small">{t('ml.regTotal', { n: q.data.total })}</span>}>
      <div className="toolbar">
        <label htmlFor="ds-status">{t('ml.status')}</label>
        <select id="ds-status" value={status ?? ''} onChange={(e) => set({ status: e.target.value })}>
          <option value="">{t('ml.regAll')}</option>
          {ASSET_STATUSES.map((s) => <option key={s} value={s}>{statusText(s)}</option>)}
        </select>
        <label htmlFor="ds-sort">{t('ml.regOrder')}</label>
        <select id="ds-sort" value={sort} onChange={(e) => set({ sort: e.target.value === 'oldest' ? 'oldest' : '' })}>
          <option value="newest">{t('ml.regNewest')}</option>
          <option value="oldest">{t('ml.regOldest')}</option>
        </select>
        <label htmlFor="ds-limit">{t('ml.regPerPage')}</label>
        <select id="ds-limit" value={limit} onChange={(e) => set({ limit: e.target.value === String(PAGE_SIZES[0]) ? '' : e.target.value })}>
          {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </div>
      <DataTable
        caption={t('ml.regCaption')}
        columns={columns} rows={q.data?.items} rowKey={(a) => a.id} loading={q.isLoading} error={q.error} onRetry={() => q.refetch()}
        empty={status ? t('ml.regEmptyStatus') : t('ml.regEmpty')} onRowClick={(a) => onOpen(a.id)}
      />
      {q.data && <Pager offset={offset} limit={limit} total={q.data.total} onChange={(o) => set({ offset: o ? String(o) : '' })} />}
    </Card>
  );
}
