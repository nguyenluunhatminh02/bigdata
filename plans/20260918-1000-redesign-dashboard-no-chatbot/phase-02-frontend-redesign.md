# Phase 02: Frontend Redesign — Chart-First Dashboard

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 2
- **Code:** `src/dashboard/frontend/src/` — App.tsx, App.css, Header.tsx, KPICards.tsx, charts/*, AnomalyAlerts.tsx, CommentsFeed.tsx, CommentsTable.tsx, components/ChatBot.tsx (delete), hooks/useChat.ts (delete), theme/tokens.ts
- **Stack:** Vite + React 18 + Recharts 2.15.4

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-18 |
| **Description** | Remove chat UI; rebuild the dashboard as a polished, chart-first live data wall; add direct crawl bar and per-card design system |
| **Priority** | 🔴 HIGH |
| **Implementation Status** | ✅ DONE |
| **Review Status** | NOT REVIEWED |

---

## Key Insights

1. Current layout: header (search, sentiment filter, time range, status) → KPI row → 3-chart row (trend/donut/score) → subreddit bars → anomaly+comments → feed. Functional but flat; cards are uniform, no hierarchy.
2. `tokens.ts` is a solid design token base (dark theme, sentiment palette, score ramp, layout). Extend rather than replace.
3. Chat UI (`ChatBot.tsx`, `useChat.ts`, wiring in App.tsx) is fully separable — delete.
4. The crawler capability we keep wants a home: a **crawl bar** in the header area (keyword input + Crawl button + in-flight indicator + last-result toast).
5. Recharts is the only chart lib — fine; polish is about composition, spacing, accents, empty states, and live-update choreography.

## Requirements

- [ ] No ChatBot/useChat anywhere in frontend/src
- [ ] Chart-first visual hierarchy: hero KPI → charts → anomaly ticker → feed
- [ ] Crawl bar sends `{"type":"crawl","command":"crawl <kw> <n> bài"}` over WS; shows last result / error
- [ ] Responsive down to 1024px; polished dark theme from tokens
- [ ] `npm run build` (tsc -b && vite build) clean

## Architecture

```
App.tsx
├── <PageHeader/> (title, time-range pills, sentiment filter pills, status, crawl bar)
├── <KPIHero/>        — 5 KPI cards w/ accent icons + spark values
├── <ChartGrid row 1> — SentimentTrend (line) · SentimentDistribution (donut) · ScoreDistribution (histogram)
├── <ChartGrid row 2> — SubredditChart (stacked bars) · AnomalyTicker · (Latest comments mini)
├── <CommentsFeed/>   — full-width live wall
└── <CrawlToast/>     — last crawl result overlay (fades)

Design tokens added: card hover glow, accent gradients per metric,
empty-state illustration, KPI delta animation (CSS keyframe on value change).
```

New/changed files:

| File | Change |
|---|---|
| `App.tsx` | rebuild layout; drop chat wiring; add crawl WS send |
| `App.css` | new design system (gradients, glow, spacing, responsive) |
| `Header.tsx` | keep filters; absorb crawl bar (or new `CrawlBar.tsx`) |
| `KPICards.tsx` | icon + accent per card; animate value changes |
| `components/ChatBot.tsx` | **DELETE** |
| `components/ChatBot.css` | **DELETE** |
| `hooks/useChat.ts` | **DELETE** |
| `components/CrawlBar.tsx` (new) | keyword input + Crawl button + in-flight |
| `components/CrawlToast.tsx` (new) | last result / error banner |
| `theme/tokens.ts` | extend: accent gradients, glow, animation tokens |

## Implementation Steps

1. Delete ChatBot.tsx/ChatBot.css/useChat.ts; strip chat wiring from App.tsx.
2. Extend tokens: gradients per sentiment, glow, z-index for toast.
3. Build CrawlBar + CrawlToast; wire `wsSend({"type":"crawl",...})`, listen for `crawl_response`/`crawl_update` in wsHandler (throw away old chat listener).
4. Redesign App layout + App.css (hero, 2-row grid, responsive).
5. Polish KPI cards (icons, sparkline-ish accents), empty states.
6. `npm run build` until clean.

## Todo List

- [ ] Chat UI files deleted; wiring stripped
- [ ] tokens extended
- [ ] CrawlBar + CrawlToast built
- [ ] Layout + App.css redesigned
- [ ] KPI/charts polished
- [ ] tsc + vite build clean

## Success Criteria

- No references to chat in frontend/src
- Crawl bar works end-to-end (WS send described, response toast shown)
- Dashboard reads as a chart-first wall, not a chat app
- Build clean, no unused imports

## Risk Assessment

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Layout regressions on narrow screens | Medium | Low | Responsive grid fallback to single column |
| Recharts perf with 60-point trend | Low | Medium | isAnimationActive=false already; keep |
| Crawl toast spam | Low | Low | single toast slot, auto-fade |