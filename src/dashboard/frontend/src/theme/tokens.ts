// ── Design tokens (single source of truth for chart & dashboard chrome) ──────
// Generated from a web+GitHub research sweep (recharts/dataviz best practices).
// Dark theme only (this dashboard is dark by design). Change a token here and
// every chart re-reads it — no hex literals scattered through components.

export const tokens = {
  colors: {
    surface: {
      panel: '#1e293b',
      cardBorder: '#334155',
      gridline: '#334155',
    },
    text: {
      ink: '#f1f5f9',
      secondary: '#cbd5e1',
      muted: '#94a3b8',
      axisTick: '#94a3b8',
    },
    // Sentiment palette — teal-leaning positive keeps the blue channel for
    // deuteranopes while staying conventional (green=good, red=bad).
    sentiment: {
      positive: '#2dd4a0',
      negative: '#f87171',
      neutral: '#94a3b8',
    },
    // Diverging score ramp, keyed by the range strings that /api/scores returns.
    scoreRamp: {
      '[-1.0, -0.5)': '#ef4444',
      '[-0.5, 0.0)': '#f87171',
      '[0.0, 0.5)': '#f59e0b',
      '[0.5, 1.0]': '#2dd4a0',
    },
    scoreFallback: '#64748b',
    accents: {
      anomaly: '#fa4d56',
      info: '#38bdf8',
    },
    // Tooltip chrome — ChartCard's shared tooltip style reads these directly.
    tooltip: {
      background: '#1e293b',
      border: '1px solid #334155',
      radius: 8,
      color: '#f1f5f9',
      shadow: '0 4px 12px rgba(0,0,0,0.35)',
    },
    // Live-chart interaction ring (chart cursor / active dot).
    focus: {
      ring: '#818cf8',
    },
  },

  font: {
    // Numbers align in columns both in charts and KPI values.
    numbers: "'Inter', 'Roboto', ui-sans-serif, system-ui, 'SFMono-Regular', 'Menlo', 'Consolas', monospace",
    numericVariant: 'tabular-nums',
    size: {
      kpiValue: 28,
      body: 13,
      axisTick: 11,
      legend: 12,
      tooltip: 12,
      caption: 11,
    },
    weight: {
      kpiValue: 700,
    },
  },

  // Chart canvas sizing — grid/card chrome lives in App.css (hairline system).
  layout: {
    chartHeight: 260,
    trendChartHeight: 280,
  },
} as const;

export type Tokens = typeof tokens;
