import React from "react";
import type { ChartSpec } from "../../types";

export const CHART_COLOURS = ["#4f46e5", "#0d9488", "#d97706", "#be185d"];
const WIDTH = 560;
const HEIGHT = 250;
const PAD = { top: 18, right: 16, bottom: 46, left: 54 };
const MAX_DIRECT_LABELS = 16;
const MAX_LABEL_CHARS = 14;
const MIN_LABELLED_BAR = 24;

export function formatValue(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1e9) return `${trim(value / 1e9)}B`;
  if (abs >= 1e6) return `${trim(value / 1e6)}M`;
  if (abs >= 1e4) return `${trim(value / 1e3)}k`;
  return Number.isInteger(value) ? value.toLocaleString("en-US") : trim(value);
}

export function formatTick(value: number, max: number): string {
  if (value === 0) return "0";
  if (max >= 1e9) return `${trim(value / 1e9)}B`;
  if (max >= 1e6) return `${trim(value / 1e6)}M`;
  if (max >= 1e4) return `${trim(value / 1e3)}k`;
  return formatValue(value);
}

function trim(value: number): string {
  return value.toFixed(Math.abs(value) >= 100 ? 0 : Math.abs(value) >= 10 ? 1 : 2).replace(/\.0+$|(\.\d*?)0+$/, "$1");
}

export function niceTicks(min: number, max: number, count = 4): number[] {
  if (max === min) return [min];
  const raw = (max - min) / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((factor) => factor * magnitude).find((candidate) => candidate >= raw) ?? raw;
  const ticks: number[] = [];
  for (let tick = Math.ceil(min / step) * step; tick <= max + step / 1000; tick += step) ticks.push(Number(tick.toFixed(10)));
  return ticks;
}

function shorten(label: string): string {
  return label.length > MAX_LABEL_CHARS ? `${label.slice(0, MAX_LABEL_CHARS - 1)}…` : label;
}

function barPath(x: number, y: number, width: number, base: number): string {
  const radius = Math.min(4, width / 2, Math.abs(base - y));
  if (y <= base) {
    return `M ${x} ${base} L ${x} ${y + radius} Q ${x} ${y} ${x + radius} ${y} L ${x + width - radius} ${y} Q ${x + width} ${y} ${x + width} ${y + radius} L ${x + width} ${base} Z`;
  }
  return `M ${x} ${base} L ${x} ${y - radius} Q ${x} ${y} ${x + radius} ${y} L ${x + width - radius} ${y} Q ${x + width} ${y} ${x + width} ${y - radius} L ${x + width} ${base} Z`;
}

export function ChartCard({ chart }: { chart: ChartSpec }) {
  const [showData, setShowData] = React.useState(false);
  const points = chart.x.values.length;
  const values = chart.series.flatMap((series) => series.values).filter((value): value is number => value !== null);
  const max = Math.max(0, ...values);
  const min = Math.min(0, ...values);
  const span = max - min || 1;
  const plotWidth = WIDTH - PAD.left - PAD.right;
  const plotHeight = HEIGHT - PAD.top - PAD.bottom;
  const y = (value: number) => PAD.top + ((max - value) / span) * plotHeight;
  const slot = plotWidth / Math.max(1, points);
  const ticks = niceTicks(min, max);
  const barWidth = Math.max(2, (slot * 0.68) / Math.max(1, chart.series.length) - 2);
  const direct = points * chart.series.length <= MAX_DIRECT_LABELS && barWidth >= MIN_LABELLED_BAR;
  const source = chart.source;
  const caption = `${source.filename} · Table ${source.table_index + 1}${source.table_title ? `: ${source.table_title}` : ""} · ${source.rows} row${source.rows === 1 ? "" : "s"}`;

  const dataTable = showData && (
    <div className="chart-data">
      <table>
        <thead>
          <tr>
            {source.header.map((name) => (
              <th key={name} scope="col">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {source.table.map((row, index) => (
            <tr key={index}>
              {row.map((cell, column) => (
                <td key={column}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );

  if (chart.form === "stat") {
    const value = chart.series[0]?.values[0] ?? null;
    return (
      <figure className="chart-card stat">
        <figcaption>
          <strong>{chart.title}</strong>
        </figcaption>
        <div className="chart-stat" role="img" aria-label={`${chart.title}: ${value === null ? "no value" : formatValue(value)}`}>
          <b>{value === null ? "—" : formatValue(value)}</b>
          <span>
            {chart.series[0]?.name}
            {chart.x.values[0] ? ` · ${chart.x.values[0]}` : ""}
          </span>
        </div>
        {chart.note && <p className="chart-note">{chart.note}</p>}
        <div className="chart-source">
          <span>{caption}</span>
          <button type="button" onClick={() => setShowData((current) => !current)}>
            {showData ? "Hide data" : "Show data"}
          </button>
        </div>
        {dataTable}
      </figure>
    );
  }

  return (
    <figure className={`chart-card ${chart.form}`}>
      <figcaption>
        <strong>{chart.title}</strong>
        {chart.series.length > 1 && (
          <ul className="chart-legend" aria-label="Series">
            {chart.series.map((series, index) => (
              <li key={series.name}>
                <i style={{ background: CHART_COLOURS[index % CHART_COLOURS.length] }} aria-hidden="true" />
                {series.name}
              </li>
            ))}
          </ul>
        )}
      </figcaption>
      <svg className="chart-svg" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={chart.title}>
        {ticks.map((tick) => (
          <g key={tick} className="chart-grid">
            <line x1={PAD.left} x2={WIDTH - PAD.right} y1={y(tick)} y2={y(tick)} />
            <text x={PAD.left - 8} y={y(tick)}>
              {formatTick(tick, Math.max(Math.abs(max), Math.abs(min)))}
            </text>
          </g>
        ))}
        <line className="chart-axis" x1={PAD.left} x2={WIDTH - PAD.right} y1={y(0)} y2={y(0)} />
        {chart.form === "line"
          ? chart.series.map((series, index) => {
              const colour = CHART_COLOURS[index % CHART_COLOURS.length];
              const coords = series.values.map((value, position) => (value === null ? null : [PAD.left + slot * (position + 0.5), y(value)] as const));
              const path = coords
                .map((point, position) => (point ? `${position === 0 || !coords[position - 1] ? "M" : "L"} ${point[0]} ${point[1]}` : ""))
                .filter(Boolean)
                .join(" ");
              const last = [...coords].reverse().find(Boolean);
              return (
                <g key={series.name} className="chart-series">
                  <path className="chart-line" d={path} style={{ stroke: colour }} />
                  {coords.map((point, position) =>
                    point ? (
                      <circle key={position} className="chart-point" cx={point[0]} cy={point[1]} r={4} style={{ fill: colour }}>
                        <title>{`${series.name} · ${chart.x.values[position]}: ${formatValue(series.values[position] as number)}`}</title>
                      </circle>
                    ) : null
                  )}
                  {chart.series.length > 1 && last && (
                    <text className="chart-series-label" x={Math.min(last[0] + 8, WIDTH - PAD.right)} y={last[1] + 4} style={{ fill: colour }}>
                      {series.name}
                    </text>
                  )}
                </g>
              );
            })
          : chart.series.map((series, index) => {
              const colour = CHART_COLOURS[index % CHART_COLOURS.length];
              const inner = slot * 0.68;
              const width = barWidth;
              return (
                <g key={series.name} className="chart-series">
                  {series.values.map((value, position) => {
                    if (value === null) return null;
                    const x = PAD.left + slot * position + (slot - inner) / 2 + index * (width + 2);
                    return (
                      <g key={position}>
                        <path className="chart-bar" d={barPath(x, y(value), width, y(0))} style={{ fill: colour }}>
                          <title>{`${series.name} · ${chart.x.values[position]}: ${formatValue(value)}`}</title>
                        </path>
                        {direct && (
                          <text className="chart-value" x={x + width / 2} y={value >= 0 ? y(value) - 5 : y(value) + 12}>
                            {formatValue(value)}
                          </text>
                        )}
                      </g>
                    );
                  })}
                </g>
              );
            })}
        {chart.x.values.map((label, position) => (
          <text key={position} className="chart-x-label" x={PAD.left + slot * (position + 0.5)} y={HEIGHT - PAD.bottom + 18}>
            <title>{label}</title>
            {shorten(label)}
          </text>
        ))}
        <text className="chart-x-name" x={PAD.left + plotWidth / 2} y={HEIGHT - 8}>
          {chart.x.name}
        </text>
      </svg>
      {chart.note && <p className="chart-note">{chart.note}</p>}
      <div className="chart-source">
        <span>{caption}</span>
        <button type="button" onClick={() => setShowData((current) => !current)}>
          {showData ? "Hide data" : "Show data"}
        </button>
      </div>
      {dataTable}
    </figure>
  );
}
