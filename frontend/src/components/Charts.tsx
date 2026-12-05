// Визуализации результатов (Recharts). Цвета согласованы с темой в global.css.

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { ReactElement } from 'react';
import type { CascadeStep, ComponentState, HistogramBin, Quantiles, ServiceImpact } from '../lib/result';
import type { ItemDelta } from '../lib/compare';
import { formatNumber, formatPercent, shortId } from '../lib/format';
import { truncateLabel } from '../lib/names';
import { t } from '../i18n/core';
import { EmptyState } from './ui';

export const PALETTE = {
  teal: '#53e6c2',
  green: '#53e6c2',
  blue: '#8fc9e8',
  amber: '#d9a84e',
  red: '#f2766b',
  critical: '#f2766b',
  grid: 'rgba(143, 201, 232, 0.12)',
  axis: '#7f9eab',
  baseline: '#8fc9e8',
  treated: '#53e6c2',
};

const axisProps = { stroke: PALETTE.axis, tick: { fill: PALETTE.axis, fontSize: 12 }, tickLine: false };
// Recharts держит подсказку в DOM и скрытой, прижимая её к левому краю области построения.
// Ограничиваем ширину областью построения (ширина графика минус ось Y и поля) и переносим
// длинные подписи (UUID, имена компонентов): иначе nowrap выносил блок за край экрана.
const tooltipProps = (plotInset: number) => ({
  wrapperStyle: { maxWidth: `calc(100% - ${plotInset}px)` },
  contentStyle: { background: '#082936', border: '1px solid rgba(143,201,232,0.26)', borderRadius: 10, color: '#e8f4f7', whiteSpace: 'normal', overflowWrap: 'anywhere' } as const,
  labelStyle: { color: '#b6cfd9' },
  cursor: { fill: 'rgba(83,230,194,0.08)' },
});

function ChartFrame({ height = 260, children, label }: { height?: number; children: ReactElement; label: string }) {
  return (
    <figure className="chart" aria-label={label}>
      <ResponsiveContainer width="100%" height={height}>
        {children}
      </ResponsiveContainer>
    </figure>
  );
}

export function DistributionChart({ bins, quantiles }: { bins: HistogramBin[]; quantiles: Quantiles | null }) {
  if (!bins.length) return <EmptyState>{t('sim.chDistEmpty')}</EmptyState>;
  const data = bins.map((b) => ({ ...b, mid: (b.from + b.to) / 2 }));
  const nearest = (v: number | null | undefined) => {
    if (v === null || v === undefined) return null;
    const hit = data.find((d) => v >= d.from && v <= d.to);
    return hit?.label ?? null;
  };
  const marks: Array<[string, number | null | undefined, string]> = [
    ['p50', quantiles?.p50, PALETTE.green],
    ['p90', quantiles?.p90, PALETTE.amber],
    ['p95', quantiles?.p95, PALETTE.red],
  ];
  return (
    <ChartFrame label={t('sim.chDistLabel')}>
      <BarChart data={data} margin={{ top: 16, right: 12, left: 0, bottom: 4 }}>
        <CartesianGrid stroke={PALETTE.grid} vertical={false} />
        <XAxis dataKey="label" {...axisProps} interval="preserveStartEnd" minTickGap={24} />
        <YAxis {...axisProps} allowDecimals={false} width={44} />
        <Tooltip {...tooltipProps(56)} formatter={(v: number) => [v, t('sim.chIterations')]} labelFormatter={(l) => t('sim.chImpactLabel', { l: String(l) })} />
        <Bar dataKey="count" fill={PALETTE.teal} radius={[3, 3, 0, 0]} isAnimationActive={false} />
        {marks.map(([name, v, color]) => {
          const x = nearest(v);
          return x ? <ReferenceLine key={name} x={x} stroke={color} strokeDasharray="4 3" label={{ value: name, fill: color, fontSize: 11, position: 'top' }} /> : null;
        })}
      </BarChart>
    </ChartFrame>
  );
}

export function ContributionChart({ components }: { components: ComponentState[] }) {
  const data = components
    .filter((c) => c.contribution !== null)
    .sort((a, b) => (b.contribution ?? 0) - (a.contribution ?? 0))
    .slice(0, 15);
  if (!data.length) return <EmptyState>{t('sim.chContribEmpty')}</EmptyState>;
  return (
    <ChartFrame height={Math.max(180, data.length * 28 + 40)} label={t('sim.chContribLabel')}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 4 }}>
        <CartesianGrid stroke={PALETTE.grid} horizontal={false} />
        <XAxis type="number" {...axisProps} />
        <YAxis type="category" dataKey="name" {...axisProps} width={150} />
        <Tooltip {...tooltipProps(182)} formatter={(v: number) => [formatNumber(v, 3), t('sim.chContribTip')]} />
        <Bar dataKey="contribution" fill={PALETTE.blue} radius={[0, 3, 3, 0]} isAnimationActive={false} />
      </BarChart>
    </ChartFrame>
  );
}

function availabilityColor(a: number) {
  if (a >= 0.999) return PALETTE.green;
  if (a >= 0.99) return PALETTE.teal;
  if (a >= 0.95) return PALETTE.amber;
  if (a >= 0.9) return PALETTE.red;
  return PALETTE.critical;
}

/** Подпись оси X: длинное название сокращается и наклоняется, полное — в подсказке (title). */
function SlantedTick({ x = 0, y = 0, payload }: { x?: number; y?: number; payload?: { value: string } }) {
  const full = String(payload?.value ?? '');
  return (
    <g transform={`translate(${x},${y})`}>
      <text className="chart__tick" transform="rotate(-30)" textAnchor="end" dy={8} fill={PALETTE.axis} fontSize={12}>
        <title>{full}</title>
        {truncateLabel(full, 16)}
      </text>
    </g>
  );
}

/** Названия сервисов приходят уже разрешёнными (см. withServiceNames); id — только в подсказке. */
export function AvailabilityChart({ services }: { services: ServiceImpact[] }) {
  const data = services.filter((s) => s.availability !== null).map((s) => ({ id: s.id, name: s.name, pct: (s.availability ?? 0) * 100, raw: s.availability ?? 0 }));
  if (!data.length) return <EmptyState>{t('sim.chAvailEmpty')}</EmptyState>;
  const min = Math.max(0, Math.floor(Math.min(...data.map((d) => d.pct)) - 2));
  return (
    <ChartFrame height={300} label={t('sim.chAvailLabel')}>
      <BarChart data={data} margin={{ top: 12, right: 12, left: 0, bottom: 4 }}>
        <CartesianGrid stroke={PALETTE.grid} vertical={false} />
        <XAxis dataKey="name" {...axisProps} interval={0} height={84} tick={<SlantedTick />} />
        <YAxis {...axisProps} domain={[min, 100]} width={60} unit="%" />
        <Tooltip
          {...tooltipProps(60)}
          formatter={(v: number) => [formatPercent(v, 3), t('sim.chAvailTip')]}
          labelFormatter={(l, payload) => {
            const id = (payload?.[0]?.payload as { id?: string } | undefined)?.id;
            return id && id !== l ? `${String(l)} (${id})` : String(l);
          }}
        />
        <Bar dataKey="pct" radius={[3, 3, 0, 0]} isAnimationActive={false}>
          {data.map((d) => <Cell key={d.id} fill={availabilityColor(d.raw)} />)}
        </Bar>
      </BarChart>
    </ChartFrame>
  );
}

export function CascadeChart({ steps }: { steps: CascadeStep[] }) {
  if (!steps.length) return <EmptyState>{t('sim.chCascadeEmpty')}</EmptyState>;
  return (
    <ChartFrame label={t('sim.chCascadeLabel')}>
      <LineChart data={steps} margin={{ top: 12, right: 12, left: 0, bottom: 4 }}>
        <CartesianGrid stroke={PALETTE.grid} vertical={false} />
        <XAxis dataKey="step" {...axisProps} label={{ value: t('sim.chStepAxis'), fill: PALETTE.axis, fontSize: 11, position: 'insideBottomRight', offset: -2 }} />
        <YAxis {...axisProps} allowDecimals={false} width={40} />
        <Tooltip {...tooltipProps(52)} labelFormatter={(l) => t('sim.chStep', { l: String(l) })} />
        <Legend wrapperStyle={{ color: PALETTE.axis, fontSize: 12 }} />
        <Line type="monotone" dataKey="failed" name={t('sim.chFailures')} stroke={PALETTE.red} strokeWidth={2} dot={false} isAnimationActive={false} />
        <Line type="monotone" dataKey="events" name={t('sim.chEvents')} stroke={PALETTE.teal} strokeWidth={2} dot={false} isAnimationActive={false} />
      </LineChart>
    </ChartFrame>
  );
}

export function ReductionChart({ items, title }: { items: Array<Pick<ItemDelta, 'name' | 'baseline' | 'treated'> & { id?: string }>; title: string }) {
  const data = items.filter((i) => i.baseline !== null || i.treated !== null).slice(0, 20);
  if (!data.length) return <EmptyState>{t('sim.chNoCompare')}</EmptyState>;
  return (
    <ChartFrame height={Math.max(220, data.length * 34 + 60)} label={title}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 4 }}>
        <CartesianGrid stroke={PALETTE.grid} horizontal={false} />
        <XAxis type="number" {...axisProps} />
        <YAxis type="category" dataKey="name" {...axisProps} width={150} />
        <Tooltip
          {...tooltipProps(182)}
          formatter={(v: number) => formatNumber(v, 3)}
          labelFormatter={(l, payload) => {
            const id = (payload?.[0]?.payload as { id?: string } | undefined)?.id;
            return id && id !== l ? `${String(l)} · ${shortId(id)}` : String(l);
          }}
        />
        <Legend wrapperStyle={{ color: PALETTE.axis, fontSize: 12 }} />
        <Bar dataKey="baseline" name={t('sim.chNoControls')} fill={PALETTE.baseline} radius={[0, 3, 3, 0]} isAnimationActive={false} />
        <Bar dataKey="treated" name={t('sim.chWithControls')} fill={PALETTE.treated} radius={[0, 3, 3, 0]} isAnimationActive={false} />
      </BarChart>
    </ChartFrame>
  );
}
