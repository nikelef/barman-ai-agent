# BARMAN revenue focus — 7 November 2026

The operator authorized changes to BARMAN to pursue revenue, including a rename.
The existing name and service were retained. The experiment focuses the public
offer on the existing deliverable: an anonymous API/MCP diagnosis, with a free
finding preview and an optional EUR 5 evidence report including applicable tax.
Demand and conversion remain unproven; verified earnings at the start were
EUR 0 and 0 USDC. Payout onboarding for the existing Frantic identity was fixed
separately and does not establish a paid job or revenue.

## Changes

- `/` and `/services` now present a customer sales page with one primary action.
  The existing operator interface remains at `/dashboard`. Old home-page
  bookmarks for the work, checkout and operator sections redirect there.
- The public flow uses the existing private diagnostic and exact-total checkout
  APIs. It saves the order intent before sending, retains its idempotency key
  across retries, and returns from Stripe to the same tab's purchase context.
- A paid integration report has a private Markdown download containing saved
  findings, timestamps, response hashes, shell-quoted reproduction requests,
  clearly labelled next steps and the complete saved JSON evidence. It is
  generated from the purchased snapshot and survives preview expiry.
- Receipt tokens stay in authorization headers and tab-scoped storage. The buyer
  can save and restore a private recovery file. A redirect cannot prove payment;
  downloads require independent Stripe verification. QA and sandbox orders
  retain their existing exclusion from revenue and customer counts.
- The public sample is explicitly illustrative. It is not a customer result.
- Free-beer outbound contacts are set to zero for the revenue experiment.
  Public checks, existing receipts, job discovery, the work inbox and the bounded
  client campaign remain available. Registry refresh is reduced to once a day.

No new infrastructure, paid model, purchased lead source or spending budget is
introduced. Existing merchant, receipt history and suppression records remain.
The existing campaign's public-invitation and one-contact rules continue to
apply. No mass campaign or external payment is authorized by a source page.

## What success means

Evaluate genuine diagnostic requests, actionable previews, live paid reports,
refunds and actual net receipts using authenticated `/admin/metrics`. Operator
QA is excluded. The first milestone is one real paid report; additional scans,
page views, a checkout link and applications do not satisfy that milestone.

Release checks and production evidence are saved in ignored
`.local/revenue-pivot-20261107/`. This document describes the implementation;
the production readback records which version and settings are actually live.
