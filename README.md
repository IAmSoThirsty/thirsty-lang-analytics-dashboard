# Thirsty-Lang Analytics Dashboard

Run a local dashboard over approved synthetic sales fixtures. Thirsty-Lang
0.9.25 validates bounded rows, derives exact integer-cent KPIs, and decides
whether snapshots, view changes, alerts, and exports are allowed. The host
writes approved aggregates to SQLite and serves a read-only browser view on
127.0.0.1.

## Start a local dashboard

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
mkdir -m 700 analytics
tl-dashboard --workspace analytics ingest --approve-ingest < fixtures/sales.csv
tl-dashboard --workspace analytics serve
```

Open the printed loopback URL. The browser shows orders, units, and revenue;
choose a line, bar, pie, or scatter view using the chart selector. Replace
the fixture from another terminal with a second approved `ingest` and the
dashboard updates automatically. The display retains the last good values
and marks them stale during a transient read failure.

## Configure, export, and alert

```sh
tl-dashboard --workspace analytics view --title "Book sales" --category books --metric units --approve-view
tl-dashboard --workspace analytics report
tl-dashboard --workspace analytics export pdf --approve-output > book-sales.pdf
tl-dashboard --workspace analytics export xlsx --approve-output > book-sales.xlsx
tl-dashboard --workspace analytics alert --threshold 2000 --approve-alert
tl-dashboard --workspace analytics alerts
```

The export routes emit actual PDF and XLSX documents reflecting the same
filtered aggregates shown by the browser. Alerts write only to a local
SQLite sink, never to a third party. An alert is deduplicated by snapshot,
category and threshold and is evaluated only when explicitly requested.

The accepted ingestion source is exactly the fixture CSV on standard input.
SQLite is the local persisted read model, not a claim of arbitrary SQL,
HTTP, or WebSocket ingestion. This is not a production service. Custom
formulas, multiple saved views, real external alert delivery, independent
service deployments and cascade/await streaming are not claimed. See the
[contract](contracts/dashboard.md), feature ledger, and evidence.

MIT license. The published Thirsty-Lang runtime remains a separate dependency.
