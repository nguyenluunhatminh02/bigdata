import type { CSSProperties, ReactNode } from 'react';
import { tokens } from '../../theme/tokens';

interface ChartCardProps {
  title: string;
  subtitle?: string;
  children: ReactNode;
  style?: CSSProperties;
}

/**
 * Shared card shell for every chart panel. Consistent surface, radius and
 * header so the dashboard reads as one system.
 */
export default function ChartCard({ title, subtitle, children, style }: ChartCardProps) {
  const t = tokens.colors;
  return (
    <div
      className="chart-card"
      style={{
        background: t.surface.panel,
        border: `1px solid ${t.surface.cardBorder}`,
        borderRadius: tokens.layout.cardRadius,
        padding: tokens.layout.cardPadding,
        display: 'flex',
        flexDirection: 'column',
        ...style,
      }}
    >
      <div style={{ marginBottom: 12 }}>
        <h3
          style={{
            fontSize: tokens.font.size.title,
            fontWeight: tokens.font.weight.title,
            color: t.text.ink,
            textTransform: 'uppercase',
            letterSpacing: 1,
            margin: 0,
          }}
        >
          {title}
        </h3>
        {subtitle && (
          <div style={{ fontSize: tokens.font.size.caption, color: t.text.muted, marginTop: 2 }}>
            {subtitle}
          </div>
        )}
      </div>
      {children}
    </div>
  );
}

/** Shared Tooltip contentStyle — paste into every <Tooltip contentStyle={} />. */
export const tooltipStyle: CSSProperties = {
  backgroundColor: tokens.colors.tooltip.background,
  border: tokens.colors.tooltip.border,
  borderRadius: tokens.colors.tooltip.radius,
  fontSize: tokens.font.size.tooltip,
  color: tokens.colors.tooltip.color,
  boxShadow: tokens.colors.tooltip.shadow,
  fontFamily: tokens.font.numbers,
  fontVariantNumeric: tokens.font.numericVariant,
};
