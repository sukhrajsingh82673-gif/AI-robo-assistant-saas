# Final Phase 4 — AI CEO organisation

**Status:** IMPLEMENTED except live web research provider.

## Existing, verified here
The AI CEO layer from earlier steps is present and green:
- intake, strategy/budget, organisation graph, SOP/KRA/KPI, communication,
  performance reviews and department outputs live in `core/aic_*`, `core/ceo_*`,
  `core/organization*`.
- `tests/test_aic_organization_layer.py`, `test_aic_ceo_constitution.py`,
  `test_aic_ceo_economic_command.py`, `test_ai_ceo_workforce_trust.py`,
  `test_aic_organization_qualification.py` and
  `test_ai_ceo_operational_effectiveness_qualification.py`:
  **105 passed** locally (20-agent organisation included).

## Added
`core/ceo_research.py` — research briefs with mandatory citations:
- every finding needs at least one `{source_id, quote}` evidence item;
- unknown sources, missing quotes and uncited findings are refused;
- live sources must carry a `url`, a publisher and `checked_on`;
- confidence is HIGH with 2+ distinct cited sources, MEDIUM with one, LOW with
  none;
- `data_class` is `LIVE_WEB` only when every source is live, otherwise
  `SYNTHETIC_TEST` with an explicit disclosure.

## Verified
`tests/test_final_p4_research.py` — 5 passed. Before: import error (module did not
exist). Existing AI CEO regression: 25 passed before, 30 passed after.

## Open / not claimed
- No live search/fetch provider is configured, so briefs are built from supplied
  sources only; do not present synthetic sources as live research.
- Owner decisions D5/D8 still gate autonomous spending and irreversible acts.
