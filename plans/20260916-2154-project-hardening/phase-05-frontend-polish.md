# Phase 05: Frontend Polish (MEDIUM)

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 5
- **Research:** [researcher-02-frontend-nlp-scripts-deploy.md](../research/researcher-02-frontend-nlp-scripts-deploy.md) — Frontend section
- **Depends on:** Phase 1 (auth bypass fix must be in first)

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-16 |
| **Description** | Fix React render side-effect, ChatBot inline styles, WS backoff, npm audit, AbortController |
| **Priority** | 🟡 MEDIUM |
| **Implementation Status** | NOT STARTED |
| **Review Status** | NOT REVIEWED |

---

## Key Insights

1. `App.tsx:209-215` — `setAlerts` side-effect called directly in render body (React violation) → should be `useEffect`.
2. `ChatBot.tsx:172-336` — 165-line inline `<style>` block re-created every render → performance + maintainability.
3. `useWebSocket.ts` — fixed 2s reconnect, no exponential backoff → connection flooding on extended outages.
4. `package-lock.json` — npm audit: vite ≤6.4.2 path traversal (high), nanoid <3.3.18 (high), 2 moderate.
5. App.tsx — no AbortController → setState on unmounted warnings.
6. `useWebSocket.ts:10` — `WS_URL` hardcoded `ws://hostname:8008` → `wss://` in prod, configurable port.

---

## Requirements

- [x] No setState in render body
- [x] ChatBot styles extracted
- [x] WS exponential backoff
- [x] npm audit clean (or documented remaining)
- [x] AbortController on fetches
- [x] WS URL protocol-aware

---

## Architecture

### setAlerts fix
```typescript
// Current (render body side-effect)
if (data?.anomaly) {
  const key = `${data.anomaly.timestamp}-${data.anomaly.type}`;
  if (key !== prevAnomalyRef.current) {
    prevAnomalyRef.current = key;
    setAlerts((prev) => [data.anomaly!, ...prev].slice(0, 50));
  }
}

// Target (useEffect)
useEffect(() => {
  if (!data?.anomaly) return;
  const key = `${data.anomaly.timestamp}-${data.anomaly.type}`;
  if (key === prevAnomalyRef.current) return;
  prevAnomalyRef.current = key;
  setAlerts((prev) => [data.anomaly!, ...prev].slice(0, 50));
}, [data?.anomaly]);
```

### WS backoff
```typescript
// Current
reconnectTimer.current = setTimeout(connect, RECONNECT_DELAY); // fixed 2s

// Target
const backoff = useRef(2_000);
const scheduleReconnect = () => {
  const delay = backoff.current;
  backoff.current = Math.min(backoff.current * 2, 30_000); // 2s → 4s → 8s → ... → 30s
  reconnectTimer.current = setTimeout(connect, delay);
};
// reset backoff.current = 2_000 on successful open
```

---

## Related Code Files

| File | Change |
|------|--------|
| `src/dashboard/frontend/src/App.tsx:209` | Move setAlerts to useEffect |
| `src/dashboard/frontend/src/components/ChatBot.tsx:172` | Extract styles |
| `src/dashboard/frontend/src/hooks/useWebSocket.ts` | Add backoff, protocol-aware URL |
| `src/dashboard/frontend/package.json` + `package-lock.json` | npm update vite nanoid |
| `src/dashboard/frontend/src/App.tsx` | Add AbortController to fetches |

---

## Implementation Steps

1. **setAlerts:** Move block to `useEffect` with dep `[data?.anomaly]`.
2. **ChatBot styles:** Extract 165-line `<style>` to `ChatBot.css` (import once).
3. **WS backoff:** Add `backoff` ref, exponential 2s→30s, reset on open.
4. **WS URL:** 
   ```typescript
   const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
   const port = import.meta.env.VITE_WS_PORT || (proto === 'wss' ? 443 : 8008);
   const WS_URL = `${proto}://${window.location.hostname}:${port}`;
   ```
5. **AbortController:** Wrap 4 fetch calls with AbortController, abort in cleanup.
6. **npm update:**
   ```bash
   cd src/dashboard/frontend && npm update vite nanoid
   ```
   Verify build still passes.
7. **Verify:** `npm run build` + `tsc -b` clean.

---

## Todo List

- [ ] setAlerts → useEffect
- [ ] ChatBot styles extracted
- [ ] WS exponential backoff
- [ ] WS URL protocol-aware
- [ ] AbortController added
- [ ] npm update vite nanoid
- [ ] Build passes

---

## Success Criteria

- No React "setState during render" warning in console
- WS reconnect: 2s → 4s → 8s → 30s max (verifiable by code read)
- `wss://` used when page is `https://`
- `npm audit` shows 0 high (or remaining documented)
- `tsc -b` + `vite build` clean

---

## Risk Assessment

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Backoff slows recovery on blip | Low | Low | Only grows after repeated failures; reset on success |
| npm update breaks build | Low | Medium | Patch-level only; build verified after |
| AbortController aborts too early | Low | Low | Abort in effect cleanup, standard pattern |

---

## Next Steps

1. User approves phase
2. Implement per Todo
3. Build + verify
4. Proceed to Phase 6 (Script hardening) or stop