// Техническая консоль: настройка, моделирование, данные и администрирование.
// Навигация — CONSOLE_NAV, разделы фильтруются по правам роли (can(...)).

import { Shell } from '../components/Shell';
import { CONSOLE_NAV } from '../navigation';

export function ConsoleLayout() {
  return <Shell contour="console" nav={CONSOLE_NAV} navLabel="Разделы консоли" />;
}
