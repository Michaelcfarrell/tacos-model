# TACoS Scaling Model

Pure Python computation module that projects total revenue, revenue decomposition,
and advertising efficiency as TACoS scales from a known baseline to one or more
target levels. Zero framework dependencies — safe to call from a FastAPI endpoint,
Next.js API route, AIVA/Slack command, CLI, or slide generator.

See [MODEL_SPEC.md](MODEL_SPEC.md) for the full math specification.

---

## Files

| File | Purpose |
|---|---|
| `core.py` | The model. Import this. |
| `test_core.py` | 27 golden-value and edge-case tests. Run before any change. |
| `MODEL_SPEC.md` | Authoritative math spec. Tests enforce it. |
| `api_stub.py` | Minimal FastAPI endpoint showing how to call the core. |

---

## Quick start

```bash
pip install pytest          # only dependency for tests
pytest test_core.py -v     # 27/27 should pass
```

---

## Usage

```python
from core import TacosInput, run_model

inp = TacosInput(
    base_revenue=861_313,
    base_tacos=0.30,
    nb_roas=0.9,
    branded_roas=4.5,
    nb_share=0.8,
    # optional — these are the tunable sliders exposed in the UI:
    km_multiple=2.0,   # diminishing-returns severity (default 2.0)
    halo_rate=0.03,    # organic lift per 100% NB spend increase (default 0.03)
)

results = run_model(inp, target_tacos_levels=[0.30, 0.35, 0.40])

for r in results:
    print(f"TACoS {r.target_tacos:.0%}  →  revenue ${r.total_revenue:,.0f}  "
          f"| incr. ROAS {r.incremental_roas:.2f}" if r.incremental_roas else
          f"TACoS {r.target_tacos:.0%}  →  baseline")
```

---

## Errors

| Exception | When |
|---|---|
| `InvalidInputError` | Bad inputs (out-of-range, negative organic). Raised at construction. |
| `InfeasibleTargetError` | Target TACoS is too low — branded spend alone exceeds the budget. |

---

## Integration notes (for the Polaris team)

The Advertising page that wraps this module should:

1. **Inputs** — expose all `TacosInput` fields as form controls. `km_multiple` and
   `halo_rate` work best as sliders (km_multiple range 0.5–5.0; halo_rate 0–0.10).
   Optionally pre-fill from the brand + date range selected in the page header.

2. **Targets** — let the user add 1–5 target TACoS levels (e.g. 35%, 40%, 45%).

3. **Output rendering** (per target card):
   - Metric chips: total revenue, total spend, NB spend, organic, incremental ROAS
   - Revenue decomposition bar: organic | NB ad rev | branded ad rev
   - NB ROAS decay curve: plot `nb_roas_actual` across a sweep of TACoS values
     from baseline to max target (call `run_model` with ~20 evenly spaced levels)

4. **Error surfaces** — show `InfeasibleTargetError` inline on the offending target
   card rather than a page-level crash.

5. See `api_stub.py` for a minimal endpoint wrapper.
