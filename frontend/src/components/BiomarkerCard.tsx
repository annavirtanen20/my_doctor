import React from "react";
import { TrendSeries } from "@/lib/api";

interface Props {
  series: TrendSeries;
}

// После пересчёта единиц (нмоль/л → нг/мл) получаются хвосты вроде 14.984 и 30.048: округляем для показа
function fmt(n: number, converted: boolean): string {
  if (!converted) return String(n);
  return String(Number(n.toFixed(Math.abs(n) >= 10 ? 1 : 2)));
}

export function BiomarkerCard({ series }: Props) {
  const latest = series.points[series.points.length - 1];
  const isLow = latest.status === "low";
  const isHigh = latest.status === "high";
  const isAbnormal = isLow || isHigh;
  // Норма не распознана ни в одном бланке: не утверждаем «В норме»
  const isUnknown = latest.status === "unknown";
  const converted = latest.raw_unit.toLowerCase() !== series.unit.toLowerCase();

  // Calculate visual position of value on a 0..100% range bar where 25%..75% is the reference interval
  let dotPercent = 50;
  if (series.ref_low !== null && series.ref_high !== null && series.ref_high > series.ref_low) {
    const span = series.ref_high - series.ref_low;
    const ratio = (latest.value - series.ref_low) / span; // 0 at ref_low, 1 at ref_high
    const mapped = 25 + ratio * 50;
    dotPercent = Math.max(5, Math.min(95, mapped));
  }

  // Build simple SVG sparkline if multiple observations exist
  let sparkPoints = "";
  if (series.points.length > 1) {
    const vals = series.points.map((p) => p.value);
    const minV = Math.min(...vals);
    const maxV = Math.max(...vals);
    const range = maxV - minV || 1;
    sparkPoints = series.points
      .map((p, idx) => {
        const x = (idx / (series.points.length - 1)) * 100;
        const y = 26 - ((p.value - minV) / range) * 20;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  }

  return (
    <div
      className={`group rounded-2xl border p-4 transition-all duration-200 hover:shadow-md ${
        isAbnormal
          ? "bg-gradient-to-br from-amber-50/80 to-white border-amber-200/90"
          : "bg-white border-slate-200/90"
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-xs font-semibold text-slate-600 leading-tight">
            {series.name}
          </div>
          <div className="text-[11px] text-slate-400 mt-0.5">{latest.date}</div>
        </div>
        <span
          className={`shrink-0 text-[11px] px-2.5 py-0.5 rounded-full font-semibold ${
            isLow
              ? "bg-amber-100 text-amber-900"
              : isHigh
              ? "bg-rose-100 text-rose-900"
              : isUnknown
              ? "bg-slate-100 text-slate-700"
              : "bg-emerald-100 text-emerald-800"
          }`}
        >
          {isLow ? "↓ Ниже нормы" : isHigh ? "↑ Выше нормы" : isUnknown ? "Норма не указана" : "В норме"}
        </span>
      </div>

      <div className="mt-3 flex items-baseline justify-between gap-2">
        <div className="text-2xl font-bold tracking-tight text-slate-900">
          {fmt(latest.value, converted)}{" "}
          <span className="text-xs font-medium text-slate-500">{series.unit}</span>
        </div>
        {series.points.length > 1 && (
          <svg viewBox="0 0 100 30" className="w-20 h-7 overflow-visible">
            <polyline
              fill="none"
              stroke={isAbnormal ? "#d97706" : "#0f766e"}
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              points={sparkPoints}
            />
          </svg>
        )}
      </div>

      {converted && (
        <div className="mt-1 inline-flex items-center text-[11px] font-medium text-teal-800 bg-teal-50 px-2 py-0.5 rounded-md">
          Пересчитано из {latest.raw_value} {latest.raw_unit}
        </div>
      )}

      {/* Visual Reference Range Bar */}
      {series.ref_low !== null && series.ref_high !== null && (
        <div className="mt-3.5">
          <div className="relative h-2 w-full rounded-full bg-slate-100 overflow-visible">
            {/* Green normal zone (25% to 75%) */}
            <div
              className="absolute top-0 bottom-0 rounded-full bg-emerald-200/90"
              style={{ left: "25%", width: "50%" }}
            />
            {/* Value marker dot */}
            <div
              className={`absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-3.5 h-3.5 rounded-full border-2 border-white shadow ${
                isHigh
                  ? "bg-rose-600"
                  : isLow
                  ? "bg-amber-500"
                  : "bg-emerald-600"
              }`}
              style={{ left: `${dotPercent}%` }}
            />
          </div>
          <div className="flex items-center justify-between text-[10px] text-slate-400 mt-1.5 px-1">
            <span>Реф. {fmt(series.ref_low, converted)}</span>
            <span>{fmt(series.ref_high, converted)} {series.unit}</span>
          </div>
        </div>
      )}
    </div>
  );
}
