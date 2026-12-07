# Changelog

Notable changes per release. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow the policy in [`.github/WORKFLOW.md`](.github/WORKFLOW.md#7-releases)
(Semantic Versioning, one version in `pyproject.toml`). Each entry links the
pull requests; the issues they close carry the detail.

## [Unreleased]

Merged on `main`, deployed continuously, not yet tagged.

### Fixed
- The stuck-order watcher writes its critical `stuck_order_alert` row once per
  order, and only for an order the broker never acknowledged. A limit resting
  at the broker is working, not stuck: two of them had written 270 critical
  rows in four days (#592).

### Removed
- `runtime_ib_session.n_disconnects_24h` (migration 079): the counter was never
  windowed or reset and nothing read it (#591).
- The shadow GMM regime classifier: the hourly fit in the analytics engine, the
  per-cycle inference in the vol engine, the `analytics:regime_model` Redis key,
  `GET /regime/gmm/shadow`, the `probabilities` field of `GET /regime/state`,
  the `p_*` fields of `GET /regime/history`, and the columns
  `regime_snapshot_history.p_calm / p_stressed / p_pre_event` (migration 080, #599).
  It was never promoted and nothing read its output. The regime label is the
  threshold rule, as before.
- `scikit-learn` from the `quant` extra (only the GMM imported it);
  `threadpoolctl`, which it brought in, is now a direct dependency so the
  analytics thread cap keeps working.
- `capacity.training_window_days` from the config: only the GMM fit read it. A
  stored version that still carries it loads as before.

## [1.0.0] - 2026-12-05

The release candidate promoted: the code of `1.0.0-rc.1` plus the fix and the
documentation below. Before the cut, on 2026-12-05 (FX closed): the health
routes, eight days of alerts, the reconciliation breaks, the db-writer dead
letters and the nightly gateway restarts were checked on prod, and a rollback
then a roll forward were run on the release pair (#588).

Paper account only, delayed market data: see Known limitations in the README.

### Fixed
- A click on an open Docs section folds it (#583).

### Changed
- Docs: one shape per kind of thing in every diagram, containers under their
  compose names, observability drawn as a zone of nine containers (#585).
- Docs: the notebook folder is removed; the README's links into `docs/`
  follow the eight sections (#587).

## [1.0.0-rc.1] - 2026-12-04

The first version tagged under the release procedure. It carries the
pre-release audit campaign (12 audits, 2026-08-01), its fixes, and the
trading, position and documentation work shipped to prod between
2026-11-06 and 2026-12-04. Deploys are continuous: this tag names a commit
already running. Earlier local tags (`v1.0`, `v1.1.0` to `v1.12.0`,
`oms-v1.0`) were never pushed and are archived as `archive/*`.

Paper account only, delayed market data: see Known limitations in the README.

### Added
- **Docs in the desk.** A Docs view (book icon in the left bar) renders the
  repo's `docs/` folder, read from GitHub: a Markdown file pushed to `main`
  appears without a build or a deploy. The docs are organised from the
  broadest to the most precise (start-here, components, flows, concepts,
  operations, decisions, reference, contributing), with a map of the system,
  a page per component and per flow, a symptom index, and block diagrams
  generated from `scripts/docs/gen_diagrams.py` (#577, #579).
- **Trading.** Hedged packages, limit levels on a ticket, one door to the
  broker for every order, idempotency keys, evidence-based order states, a
  preview that shows the whole order and what the submit will do; a trade can
  be split into its legs on the position panels (#500, #512, #513, #514, #546).
- **Positions.** One position line set for the Trade, Risk and Portfolio
  panels; a future is one line per contract, a trade is its options; each
  package keeps its own hedge line (#472, #507, #509).
- **Operations.** Read-only, paper-only analysis access to the prod database;
  order-path metrics and alerts with firing tests; an alert when the audit row
  of an order action cannot be written; a daily check of the certificate nginx
  serves; the first restore over the live database, run and logged
  (#456, #514, #558, #560, #562).
- **API.** A typed response model on every operation; the OpenAPI document
  names its servers and describes every tag (#446, #562).
- Book-vs-broker break alerting: warning log, counter, open-breaks gauge and a
  `ReconciliationBreakOpen` alert; stale-booking auto-close is a warning event (#323).
- Schema-aware rollback: the previous release's images stay on the host, a
  rollback past a migration needs `allow_schema_downgrade` (#345).
- Ops runbooks (reboot, rollback, restore, IB recovery) and one SSM inventory;
  `ec2.ps1 inventory` (#346).
- Per-package coverage floors in CI, view smoke tests, an unmocked e2e round
  trip in the compose job, a read-only IB paper smoke (#340, #341).
- API reference: every operation described, the trader cookie as a security
  scheme, documented error responses; WebSocket reference generated from the
  canonical payloads (#352).
- `.env.example` and a no-AWS local path; README prerequisites and Known
  limitations (#351).
- A tag-triggered release workflow, this changelog, one version source shown
  in `/health` and the desk footer (#353).
- Fail-closed pre-trade risk gate and a kill switch (`/admin/halt`); alerting
  through Alertmanager to SNS; host disk guard (#389).
- IB session resilience and a ready gate; position, account and spot-order
  pushes on the bus that the desk patches from (#390).
- Materialised daily rollups and P&L attribution; db-writer natural keys,
  dead letter and counters (#391).
- Desk latency measured end to end; one Black-Scholes kernel and tenor map in
  `core` (#392).
- Schema drift gate and migration round trip in CI; staleness contract on vol
  reads; NUMERIC money and aware datetimes (#393).
- Critical-path tests (risk cycle, reconciliation, writer on Postgres, WS
  bridge); one VaR helper; closed-market banner and card badges (#394).
- Convergent `VolConfig` hot reload with a capacity dial; one env-var schema;
  risk-history write hygiene and nightly retention (#401).
- `uv.lock` as the one resolved set; base images pinned by digest on Node 22;
  weekly dependency scan with license gates (#405).

### Changed
- **The app is not the trader.** No limit, reference level or suggested size
  is computed by the application, and no confirmation is asked: an order is
  refused on a fact or on a limit the trader typed. The automatic exit and the
  automatic hedges are removed (#502, #505, #512).
- The engines' health checks are cheap and their loops follow the market's
  hours (#533).
- An option order's limit crosses the live touch with room; buy legs go first
  (#535, #548).
- The repo layout: the eight Dockerfiles in one folder, the audit and planning
  folders removed (#566, #579).
- Dependencies: ib-insync replaced by ib-async; React 19, pandas 3, IB
  Gateway 10.53.1a; Alloy replaces promtail (#437, #447, #451, #543).
- Frontend: every endpoint typed from the schema, one error boundary per view,
  fetch failures shown as errors, hidden source maps, keyboard focus, dialog
  semantics, contrast (#348, #349).
- Docs: counts, diagram and screenshots match the 12-container stack (#350).
- Static-arbitrage checks on SVI / SSVI with a cross-tenor calendar check;
  sanitised Yang-Zhang, HAR and GARCH; standardised GMM features; one signal
  threshold at Arm and Submit (#402).
- Deterministic, isolated `core`; one logging pipeline; supervised engine
  loops; mypy gated on shared, bus and persistence (#402).
- fastapi 0.162 / starlette 1.10; vite 8, vitest 5, eslint 10 (#405).

### Fixed
- The deploy reloaded nginx after replacing its config file, and the running
  container kept reading the old file: config changes were deployed and never
  applied. The deploy now restarts nginx when the file changed (#579).
- The position monitor runs again (it raised on every cycle with an open
  booked position); the audit findings left open after the re-verification are
  closed (#552, #556, #558, #562).
- A close shown as rejected was live at the broker; the reconciler settles
  orders on evidence; a late broker refusal ends the order with its reason
  (#477, #499, #548).
- The book nets and follows the contract lifecycle, and is corrected to the
  broker; spot FX is a priced instrument; an unpriced position is named
  (#470, #471, #475).
- Risk panels revalue around the surface forward when the broker marks
  nothing (#433, #434).

### Security
- Python images drop the unused base pip / setuptools / wheel, the only HIGH
  scanner findings on our images (#304).
- Shared secret on the execution engine's internal routes, typed and bounded
  write bodies, rate limit keyed on the real client, login lockout, WebSocket
  Origin allowlist, nginx hardening, non-root images, fail-closed deploy
  secrets, SHA-pinned actions (#395).
- Secrets redacted in every log line, opaque 500s (#382).

[Unreleased]: https://github.com/valerian-drmt/fx-volatility-trading-system/compare/v1.0.0...main
[1.0.0]: https://github.com/valerian-drmt/fx-volatility-trading-system/releases/tag/v1.0.0
[1.0.0-rc.1]: https://github.com/valerian-drmt/fx-volatility-trading-system/releases/tag/v1.0.0-rc.1
