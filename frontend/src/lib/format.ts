// Форматирование значений для UI. Все даты — в локальном часовом поясе пользователя.

export function shortId(id: string | null | undefined, head = 8): string {
  if (!id) return '—';
  return id.length <= head + 4 ? id : `${id.slice(0, head)}…`;
}

const dateFmt = new Intl.DateTimeFormat('ru-RU', {
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
});

export function formatDateTime(v: string | number | Date | null | undefined): string {
  if (v === null || v === undefined || v === '') return '—';
  const d = v instanceof Date ? v : new Date(v);
  return Number.isNaN(d.getTime()) ? String(v) : dateFmt.format(d);
}

export function formatNumber(v: unknown, digits = 2): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—';
  return v.toLocaleString('ru-RU', { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}

export function formatPercent(v: unknown, digits = 1, isFraction = false): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—';
  const p = isFraction ? v * 100 : v;
  return `${p.toLocaleString('ru-RU', { maximumFractionDigits: digits, minimumFractionDigits: digits })} %`;
}

export function formatDuration(value: number | null | undefined, unit = 'ч'): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${formatNumber(value, 2)} ${unit}`;
}

export function shortChecksum(c: string | null | undefined): string {
  if (!c) return '—';
  const s = c.replace(/^sha256:/i, '');
  return s.length > 16 ? `${s.slice(0, 12)}…${s.slice(-4)}` : s;
}

/**
 * Минуты в читаемый вид: меньше часа — «30 мин», далее «1 ч 30 мин», «24 ч».
 * Единое правило для RTO/RPO и расчётного времени восстановления.
 */
export function formatMinutes(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const total = Math.round(value);
  if (total < 60) return `${formatNumber(total, 0)} мин`;
  const h = Math.floor(total / 60);
  const m = total % 60;
  return m === 0 ? `${formatNumber(h, 0)} ч` : `${formatNumber(h, 0)} ч ${m} мин`;
}

/** Расчётное время восстановления сервиса: null после воздействия — «не восстановлен к концу сценария». */
export function formatRecovery(minutes: number | null | undefined, hadImpact: boolean): string {
  if (typeof minutes === 'number' && Number.isFinite(minutes)) return formatMinutes(minutes);
  return hadImpact ? 'не восстановлен к концу сценария' : '—';
}

/** Расчётная потеря данных: null — показатель не моделируется; 0 показывается как есть. */
export function formatDataLoss(minutes: number | null | undefined): string {
  return typeof minutes === 'number' && Number.isFinite(minutes) ? formatMinutes(minutes) : 'не рассчитывается';
}
