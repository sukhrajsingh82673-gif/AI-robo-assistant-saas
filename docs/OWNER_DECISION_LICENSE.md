# Owner Decision Required — Repository Licence

**Status:** `NOT_DECIDED` (this file is not a licence and chooses nothing)
**Owner:** repository owner
**Counsel:** required before any choice is published

The repository currently has **no `LICENSE` file** and is **public**. Without a
licence, default copyright applies: others may view the code but have no right to
copy, modify, distribute or use it. That is a legal and adoption risk, not a
technical one.

## Options

| Option | What it allows | What it requires / risks | Good fit when |
|---|---|---|---|
| **Proprietary / all rights reserved** | Nothing beyond viewing the public repo | Keep the repo public only if you accept exposure; add a explicit "no licence granted" notice | You want to sell the product and keep the source closed |
| **MIT** | Anyone may use, copy, modify, merge, publish, distribute, sublicense | Must keep the copyright + permission notice; no patent grant; no warranty | Maximum adoption; you do not need to protect a moat |
| **Apache-2.0** | Like MIT plus an express patent grant and trademark rules | Must keep notices, state changes, include NOTICE; no warranty | Open adoption with a patent-comfort zone |
| **AGPL-3.0** | Use/modify/distribute, but network users must get the source | Strong copyleft; many companies forbid it; legal review needed | You want a hosted product to stay open |
| **Source-available (e.g. BSL / Elastic-2.0)** | View/use under stated limits, often converts to open later | Not OSI-open; custom terms; legal review needed | You want limited sharing without free commercial competition |
| **Dual licence** | Open licence + paid commercial terms | Requires clean copyright ownership / CLA for contributions | You want open core plus paid enterprise terms |

## What the owner must decide

1. Whether the repository stays **public** or becomes **private**.
2. Which licence (or "all rights reserved") applies.
3. Whether contributors must sign a CLA/DCO (needed for dual licensing).
4. Whether any bundled third-party code is compatible; see `THIRD_PARTY_LICENSES.md`
   and re-check before publishing.

## Guardrails

- Do **not** add a `LICENSE` file until the owner and counsel decide.
- Do **not** describe the project as "open source" until an OSI-approved licence
  is present.
- After a decision, record the licence name, version, date and decision owner here.
