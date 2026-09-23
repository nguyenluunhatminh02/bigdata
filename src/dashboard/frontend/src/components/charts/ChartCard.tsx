import type { CSSProperties, ReactNode } from 'react';
import { tokens } from '../../theme/tokens';

interface ChartCardProps {
  title: string;
  subtitle?: string;
  children: ReactNode;
  style?: CSSProperties;
}

/**
 * Flat panel shell for every chart. Visual chrome (surface, border, radius,
 * header) comes from the `.chart-card` CSS class — one system, no inline
 * overrides. `style` only adjusts layout extras (height, min-height…).
 */
export default function ChartCard({ title, subtitle, children, style }: ChartCardProps) {
  return (
    <div className="chart-card" style={style}>
      <h3>{title}</h3>
      {subtitle && <div className="chart-subtitle">{subtitle}</div>}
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
