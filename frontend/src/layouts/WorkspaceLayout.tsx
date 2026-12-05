// Рабочая панель: понятные пользовательские сценарии. Навигация — WORKSPACE_NAV,
// только работающие страницы (на этом этапе — обзор).

import { Shell } from '../components/Shell';
import { t } from '../i18n/core';
import { WORKSPACE_NAV } from '../navigation';

export function WorkspaceLayout() {
  return <Shell contour="workspace" nav={WORKSPACE_NAV} navLabel={t('common.layoutWorkspaceNav')} />;
}
