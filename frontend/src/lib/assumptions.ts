// Допущения расчёта формирует движок (simulation_engine.py, monte_carlo.py, simulation_service.py)
// и хранит в документе результата на английском: строки менять нельзя — от них зависит контрольная
// сумма сохранённых результатов. Здесь — только перевод для показа; неизвестные строки не меняются.

const EXACT: Record<string, string> = {
  'synthetic deterministic execution': 'Пошаговый расчёт на синтетических данных.',
  'synthetic Monte Carlo execution': 'Расчёт методом Монте-Карло на синтетических данных.',
  'IMPACT-1.0 is a criticality-weighted time-severity score':
    'Показатель последствий IMPACT-1.0 учитывает критичность активов, а также длительность и тяжесть нарушений.',
  'redundancy affects mapped business-service availability':
    'Резервирование влияет на доступность связанных бизнес-сервисов.',
  'data loss (RPO) is not modelled: simulated_data_loss_minutes is null':
    'Потеря данных (RPO) не моделируется: расчётная потеря данных не определена.',
  'service recovery time is outage duration from first service impairment; a service is restored only when all mandatory links are up':
    'Время восстановления сервиса — длительность простоя с первого нарушения; сервис считается восстановленным, только когда работают все обязательные связи.',
  'seed and dependency occurrence sampled independently':
    'Начальный отказ и срабатывание зависимостей разыгрываются независимо.',
  'common-cause occurrence and target shock sampled independently':
    'Отказ по общей причине и целевое воздействие разыгрываются независимо.',
  'representative trace is closest to the P50 impact score':
    'Показанный каскад событий — тот повтор, чей показатель ближе всего к медиане (p50).',
  'zero impact: an iteration whose impact_score (the value of the quantiles) is 0.000000':
    'Нулевые последствия: повтор, у которого показатель последствий равен 0.000000.',
  'published control-set multipliers applied': 'Применены множители опубликованного набора мер защиты.',
  'baseline and treated runs use identical immutable inputs and master seed':
    'Запуски без мер и с мерами используют одинаковые неизменяемые входные данные и одно и то же число для повтора расчёта (seed).',
  'positive reduction means the treated result has lower simulated impact':
    'Положительное снижение означает, что с мерами защиты расчётные последствия меньше.',
  'comparison is synthetic-only': 'Сравнение выполнено только на синтетических данных.',
};

const PATTERNS: Array<[RegExp, (m: RegExpExecArray) => string]> = [
  [/^propagation threshold=(.+)$/, (m) => `Порог распространения отказа по зависимостям: ${(m[1] ?? '').replace('.', ',')}.`],
];

export interface TranslatedAssumption {
  /** Текст для показа (перевод или исходная строка). */
  text: string;
  /** Исходная строка движка. */
  original: string;
  /** true — перевод найден в таблице. */
  known: boolean;
}

export function translateAssumption(raw: string): TranslatedAssumption {
  const key = raw.trim();
  const exact = EXACT[key];
  if (exact) return { text: exact, original: raw, known: true };
  for (const [re, fn] of PATTERNS) {
    const m = re.exec(key);
    if (m) return { text: fn(m), original: raw, known: true };
  }
  return { text: raw, original: raw, known: false };
}
