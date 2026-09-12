// ── Design tokens (single source of truth for chart & dashboard chrome) ──────
// Generated from a web+GitHub research sweep (recharts/dataviz best practices).
// Dark theme only (this dashboard is dark by design). Change a token here and
// every chart re-reads it — no hex literals scattered through components.

export const tokens = {
  colors: {
    surface: {
      pageBackground: '#0f172a',
      panel: '#1e293b',
      cardBorder: '#334155',
      gridline: '#334155',
    },
    text: {
      ink: '#f1f5f9',
      secondary: '#cbd5e1',
      muted: '#94a3b8',
      axisTick: '#94a3b8',
      axisTitle: '#cbd5e1',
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
      brand: '#7c5cff',
      brandBright: '#818cf8',
      anomaly: '#fa4d56',
      warning: '#fbbf24',
      info: '#38bdf8',
    },
    areaGradients: {
      positive: ['rgba(45,212,160,0.22)', 'rgba(45,212,160,0.02)'],
      negative: ['rgba(248,113,113,0.22)', 'rgba(248,113,113,0.02)'],
      neutral: ['rgba(148,163,184,0.14)', 'rgba(148,163,184,0.02)'],
    },
    tooltip: {
      background: '#1e293b',
      border: '1px solid #334155',
      radius: 8,
      color: '#f1f5f9',
      shadow: '0 4px 12px rgba(0,0,0,0.35)',
    },
    focus: {
      glow: 'rgba(124,92,255,0.35)',
      ring: '#818cf8',
    },
  },

  font: {
    family: "'Inter', 'Roboto', ui-sans-serif, system-ui, sans-serif",
    // Numbers align in columns both in charts and KPI values.
    numbers: "'Inter', 'Roboto', ui-sans-serif, system-ui, 'SFMono-Regular', 'Menlo', 'Consolas', monospace",
    numericVariant: 'tabular-nums',
    size: {
      kpiValue: 28,
      title: 14,
      body: 13,
      axisTick: 11,
      legend: 12,
      tooltip: 12,
      caption: 11,
    },
    weight: {
      kpiValue: 700,
      title: 600,
    },
  },

  layout: {
    gap: 16,
    cardPadding: 16,
    cardRadius: 12,
    cardBorderPx: 1,
    chartHeight: 260,
    trendChartHeight: 280,
    kpiGrid: 'repeat(5, 1fr)',
    chartsGrid: 'repeat(3, 1fr)',
  },
} as const;

export type Tokens = typeof tokens;
