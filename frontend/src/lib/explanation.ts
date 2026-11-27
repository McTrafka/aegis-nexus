// Тексты для AI-объяснения результата (issue #84). Факты и предложения приходят с сервера;
// здесь только подписи. Названия (label) — недоверенные данные: выводятся как обычный текст.

import type { ExplanationFact } from '../api/types';
import { isApiError } from '../api/problem';

const STATE: Record<string, string> = {
  failed: 'отказ', degraded: 'работает с ограничениями', recovering: 'восстанавливается', recovered: 'восстановлен', operational: 'работает',
};

/** Включено ли объяснение на сервере: true/false из /simulation-capabilities, null — неизвестно. */
export function explanationEnabled(caps: unknown): boolean | null {
  const block = (caps as { llm_explanation?: { enabled?: unknown } } | undefined)?.llm_explanation;
  return typeof block?.enabled === 'boolean' ? block.enabled : null;
}

const ERROR_TEXT: Record<string, string> = {
  'llm_explain.unknown_fact': 'Модель сослалась на факт, которого нет в результате. Объяснение отклонено целиком.',
  'llm_explain.invalid_statement': 'Ответ модели не прошёл проверку (неподходящие факты или повтор). Объяснение отклонено целиком.',
  'llm_explain.invalid_output': 'Ответ модели не соответствует формату. Объяснение отклонено целиком.',
  'llm_explain.unavailable': 'Локальная модель недоступна. Попробуйте позже.',
  'llm_explain.model_missing': 'На сервере модели нет нужной модели.',
  'llm_explain.busy': 'Очередь объяснений заполнена. Попробуйте через несколько минут.',
  'llm_explain.disabled': 'AI-объяснение выключено на сервере.',
  'llm_explain.audit_unavailable': 'Объяснение не выдано: не удалось записать аудит.',
  'result.not_ready': 'Результат ещё не готов.',
};

export function explanationErrorText(error: unknown): string {
  const code = isApiError(error) ? error.code : (error as { code?: string } | null | undefined)?.code;
  return (code && ERROR_TEXT[code]) || 'Не удалось получить объяснение.';
}

const num = (v: unknown) => (v === null || v === undefined || v === '' ? 'нет данных' : String(v));

/** Краткое описание факта для списка «Факты, на которые ссылается объяснение». */
export function factSummary(f: ExplanationFact): string {
  switch (f.kind) {
    case 'execution_mode':
      return `режим расчёта: ${f.value === 'deterministic' ? 'детерминированный' : f.value === 'monte_carlo' ? 'Monte Carlo' : num(f.value)}`;
    case 'impact_score':
      return `impact score: ${num(f.value)}`;
    case 'quantile':
      return `квантиль ${f.quantile ?? ''}: ${num(f.value)}`;
    case 'zero_impact_share':
      return `доля итераций без влияния: ${num(f.value)}`;
    case 'iterations':
      return `итераций: ${num(f.value)}`;
    case 'asset_impact':
      return `актив «${f.label ?? 'название недоступно'}»: ${STATE[f.final_state ?? ''] ?? num(f.final_state)}, критичность ${num(f.criticality)}, первый шаг ${num(f.first_impact_step)}, вклад ${num(f.contribution)}`;
    case 'service_impact':
      return `сервис «${f.label ?? 'название недоступно'}»: влияние ${num(f.service_impact)}, доступность ${num(f.availability)}`;
    default:
      return num(f.value);
  }
}
