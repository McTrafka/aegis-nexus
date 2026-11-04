import { useList } from '../api/queries';
import { DataTable, type Column } from '../components/DataTable';
import { Card, Checksum, DateTime, Id, Notice, PageHeader, StatusBadge } from '../components/ui';

interface CatalogItem {
  id: string;
  name?: string;
  status?: string;
  version?: string | number;
  checksum?: string;
  mode?: string;
  created_at?: string;
  updated_at?: string;
}

/** Просмотр справочников (сценарии, parameter sets, control sets). Редакторы — спринт 2. */
export function CatalogPage({ title, path, note }: { title: string; path: string; note: string }) {
  const q = useList<CatalogItem>(path);
  const cols: Column<CatalogItem>[] = [
    { key: 'name', header: 'Название', render: (x) => x.name ?? '—' },
    { key: 'status', header: 'Статус', render: (x) => (x.status ? <StatusBadge status={x.status} /> : '—') },
    { key: 'version', header: 'Версия', align: 'right', render: (x) => x.version ?? '—' },
    { key: 'mode', header: 'Режим', render: (x) => x.mode ?? '—' },
    { key: 'checksum', header: 'Checksum', render: (x) => <Checksum value={x.checksum} /> },
    { key: 'id', header: 'ID', render: (x) => <Id value={x.id} /> },
    { key: 'upd', header: 'Изменён', render: (x) => <DateTime value={x.updated_at ?? x.created_at} /> },
  ];
  return (
    <>
      <PageHeader title={title} />
      <Notice tone="info">{note} Сейчас доступен просмотр.</Notice>
      <Card>
        <DataTable columns={cols} rows={q.data?.items} rowKey={(x) => x.id} loading={q.isFetching} error={q.error} onRetry={() => q.refetch()} empty="Записей нет" />
      </Card>
    </>
  );
}
