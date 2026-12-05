import { Link } from 'react-router';
import { EmptyState, PageHeader } from '../components/ui';
import { t } from '../i18n/core';

export function NotFoundPage() {
  return (
    <>
      <PageHeader title={t('common.nfTitle')} />
      <EmptyState>
        {t('common.nfText')} <Link to="/workspace">{t('common.nfLink')}</Link>
      </EmptyState>
    </>
  );
}
