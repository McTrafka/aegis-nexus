import type { UseMutationResult } from '@tanstack/react-query';
import type { DownloadedFile, ExportFormat } from '../api/client';
import { downloadBlob } from '../lib/download';
import { t } from '../i18n/core';
import { ErrorPanel } from './ErrorPanel';
import { Spinner } from './ui';

/** Кнопки экспорта JSON/CSV, файл формирует backend (канонический экспорт с provenance). */
export function ServerExport({
  mutation,
  fileBase,
}: {
  mutation: UseMutationResult<DownloadedFile, Error, ExportFormat>;
  fileBase: string;
}) {
  const run = (format: ExportFormat) =>
    mutation.mutate(format, {
      onSuccess: (f) => downloadBlob(f.blob, f.filename ?? `${fileBase}.${format}`),
    });
  const busy = mutation.isPending ? mutation.variables : null;
  return (
    <div className="export-actions">
      <button type="button" className="btn btn--sm" disabled={mutation.isPending} onClick={() => run('json')}>
        {busy === 'json' ? <Spinner inline label="JSON…" /> : t('common.exportJson')}
      </button>
      <button type="button" className="btn btn--sm" disabled={mutation.isPending} onClick={() => run('csv')}>
        {busy === 'csv' ? <Spinner inline label="CSV…" /> : t('common.exportCsv')}
      </button>
      {mutation.error && <ErrorPanel error={mutation.error} compact />}
    </div>
  );
}
