import { Link } from 'react-router';
import { EmptyState, PageHeader } from '../components/ui';

export function NotFoundPage() {
  return (
    <>
      <PageHeader title="Страница не найдена" />
      <EmptyState>
        Такого раздела нет. <Link to="/workspace">На обзор</Link>
      </EmptyState>
    </>
  );
}
