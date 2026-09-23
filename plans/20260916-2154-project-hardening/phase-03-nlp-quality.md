# Phase 03: NLP Code Quality (MEDIUM)

## Context Links
- **Parent plan:** [plan.md](../plan.md) — Phase 3
- **Research:** [researcher-01-review-synthesis.md](../research/researcher-01-review-synthesis.md) — HIGH-4, HIGH-5, HIGH-6; [researcher-02-frontend-nlp-scripts-deploy.md](../research/researcher-02-frontend-nlp-scripts-deploy.md) — NLP module
- **Docs:** [ARCHITECTURE.md](../../docs/ARCHITECTURE.md) — NLP section

---

## Overview

| Field | Value |
|-------|-------|
| **Date** | 2026-09-16 |
| **Description** | Fix NLP module thread-safety, softmax instability, duplicate detect_language, sequential batch_predict mislabel |
| **Priority** | 🟡 MEDIUM |
| **Implementation Status** | NOT STARTED |
| **Review Status** | NOT REVIEWED |

---

## Key Insights

1. `nlp/model_loader.py:151` — softmax: `np.exp(row) / np.sum(np.exp(row))` without log-sum-exp → **overflow** for extreme logits.
2. `nlp/model_loader.py` — `VnSentimentModel` singleton lacks `threading.Lock` → concurrent requests create multiple instances (FastAPI async server context).
3. `nlp/language_router.py` — `_load_fasttext()` uses `global _ft` — not thread-safe for concurrent init.
4. `nlp/sentiment_service.py:125,166` — `detect_language()` runs TWICE per request (once in `_analyze()`, once in `_preprocess_response()`).
5. `nlp/sentiment_service.py` — `batch_predict` docstring claims "dynamic batching via asyncio" but loop is sequential Python for-loop.
6. `nlp/model_loader.py` — `id2label` hardcoded `{0:NEG,1:POS,2:NEU}` tied to wonrax/phobert — switching model silently produces wrong labels.

---

## Requirements

- [x] All singletons thread-safe
- [x] Softmax numerically stable
- [x] `detect_language()` called once per request
- [x] `batch_predict` honest about behavior (or truly async)
- [x] No regression in `pytest tests/test_nlp_*`

---

## Architecture

### Thread-safety
```
Current:
  class VnSentimentModel:
      _instance = None
      def __new__(cls):
          if cls._instance is None:
              cls._instance = super().__new__(cls)  # race!

Target:
  _lock = threading.Lock()
  def __new__(cls):
      with cls._lock:
          if cls._instance is None:
              cls._instance = super().__new__(cls)
      return cls._instance
```

### Softmax
```
Current:
  np.exp(row) / np.sum(np.exp(row))

Target:
  shifted = row - row.max()          # numerical stability
  e = np.exp(shifted)
  e / e.sum()
OR:
  from scipy.special import softmax
  softmax(row)
```

---

## Related Code Files

| File | Role |
|------|------|
| `nlp/model_loader.py` | Singleton class, softmax, id2label |
| `nlp/language_router.py` | fastText global, language detection |
| `nlp/sentiment_service.py` | `_analyze`, `_preprocess_response`, `batch_predict` |
| `tests/test_nlp_*.py` (9 files) | Verification |

---

## Implementation Steps

1. **model_loader.py:**
   - Add `_lock = threading.Lock()` to `VnSentimentModel`
   - Wrap `__new__` instantiation in `with self._lock:`
   - Fix softmax: subtract max before exp (or import scipy.special.softmax)
   - Make `id2label` overridable via env (e.g. `VN_LABEL_MAP` JSON env)
2. **language_router.py:**
   - Replace `global _ft` pattern with `@lru_cache(maxsize=1)` for thread-safe lazy load
   - OR wrap load in `threading.Lock`
3. **sentiment_service.py:**
   - Thread detection result from `_analyze()` → `_preprocess_response()` (no second call)
   - Update `batch_predict` docstring to honestly state sequential processing, OR implement real asyncio batching
4. **Run tests:**
   - `pytest tests/test_nlp_client.py tests/test_nlp_multilang.py tests/test_nlp_service.py tests/test_preprocessing_consistency.py` — all pass
5. **Concurrency test (add if missing):**
   - `concurrent.futures.ThreadPoolExecutor(max_workers=8)` calling analyze concurrently → assert single instance, no exceptions

---

## Todo List

- [ ] model_loader: thread-safe singleton
- [ ] model_loader: stable softmax
- [ ] model_loader: configurable id2label
- [ ] language_router: thread-safe fastText load
- [ ] sentiment_service: single detect_language per request
- [ ] sentiment_service: honest batch_predict
- [ ] NLP tests pass
- [ ] Concurrency test added

---

## Success Criteria

- `pytest tests/test_nlp_*` → all pass
- Concurrency test: 8 threads → single VnSentimentModel instance, no race errors
- `detect_language` called once per request (verified by counter or code read)

---

## Risk Assessment

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Lock adds overhead | Low | Negligible | Singleton lock is only at creation time (once) |
| lru_cache changes fastText reload behavior | Low | Low | Same semantics, better safety |
| Sequential vs async batch_predict | Low | Medium | Docstring fix is honest; real async = optional |
| id2label env var removes default | Low | Medium | Default preserved, env only overrides |

---

## Security Considerations

- No security impact (NLP module has no secrets)
- Numerical stability of softmax prevents NaN crash — robustness improvement

---

## Next Steps

1. User approves phase
2. Implement edits per Todo
3. Verify NLP tests + concurrency test
4. Proceed to Phase 4 (Repo hygiene) or user priority