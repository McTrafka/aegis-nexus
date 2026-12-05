// Допущения расчёта формирует движок (simulation_engine.py, monte_carlo.py, simulation_service.py)
// и хранит в документе результата на английском: строки менять нельзя — от них зависит контрольная
// сумма сохранённых результатов. Здесь — только перевод для показа; неизвестные строки не меняются.

import { getLang, lazyRecord, t } from '../i18n/core';

const EXACT: Record<string, string> = lazyRecord<string>({
  'synthetic deterministic execution': () => t('common.asmDeterministic'),
  'synthetic Monte Carlo execution': () => t('common.asmMonteCarlo'),
  'IMPACT-1.0 is a criticality-weighted time-severity score': () => t('common.asmImpact'),
  'redundancy affects mapped business-service availability': () => t('common.asmRedundancy'),
  'data loss (RPO) is not modelled: simulated_data_loss_minutes is null': () => t('common.asmRpo'),
  'service recovery time is outage duration from first service impairment; a service is restored only when all mandatory links are up':
    () => t('common.asmRecoveryTime'),
  'seed and dependency occurrence sampled independently': () => t('common.asmSeedDeps'),
  'common-cause occurrence and target shock sampled independently': () => t('common.asmCommonCause'),
  'representative trace is closest to the P50 impact score': () => t('common.asmTrace'),
  'zero impact: an iteration whose impact_score (the value of the quantiles) is 0.000000': () => t('common.asmZeroImpact'),
  'published control-set multipliers applied': () => t('common.asmControlMultipliers'),
  'baseline and treated runs use identical immutable inputs and master seed': () => t('common.asmIdenticalInputs'),
  'positive reduction means the treated result has lower simulated impact': () => t('common.asmPositiveReduction'),
  'comparison is synthetic-only': () => t('common.asmSyntheticCompare'),
});

const PATTERNS: Array<[RegExp, (m: RegExpExecArray) => string]> = [
  [
    /^propagation threshold=(.+)$/,
    (m) => {
      const v = m[1] ?? '';
      // десятичный разделитель: запятая в русском и казахском, точка в английском
      return t('common.asmThreshold', { value: getLang() === 'en' ? v : v.replace('.', ',') });
    },
  ],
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
