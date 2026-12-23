# Fixture scope and observable results

The approved input source is the local stdin CSV named `fixture-csv`, with
exactly the ordered header `day,category,units,unit_cents`. The encoding is
UTF-8, calendar days are canonical ISO dates, categories are the fixed
non-personal values books/coffee/tools, quantities are 1–1000 and unit price
is 0–10000000 integer cents. The maximum request is 32 KiB, 100 events and
31 distinct days. No customer ID, address, arbitrary label, credential, or
free-text column is accepted. The host validates CSV shape and dates;
Thirsty-Lang validates the event contract, enforces bounds, and derives
order counts, units, and integer-cent revenue. Only aggregates persist or
appear on HTTP/exports, not the source rows. Small-group aggregates are
not claimed as an anonymization mechanism for private real data.

A successful ingestion atomically replaces the aggregate and advances its
revision. The audit row commits with the snapshot. Inputs that fail
validation do not create a new revision; rejected source decisions are
issued before stdin is read. The app uses one private, existing local
workspace with SQLite. It validates basic file safety and ownership, but
does not claim OS isolation against the same operating-system account.

The persisted view is one title, category, and selected metric. Supported
metrics are orders, units, and revenue cents. The local HTTP view polls the
aggregate approximately every 750 ms. It uses the same filtered
projection as exports, uses text nodes for displayed values, and serves
no POST action. Serving binds only to 127.0.0.1 and validates Host and
Origin against its own address. The page requires a browser with SVG and
standard fetch support. A stale indicator means the displayed values are
the last successful local response, not a newly verified revision.

The workbook contains Summary, Daily and Categories sheets. The PDF
includes the selected view and daily totals. No spreadsheet cells contain
user-controlled formulas. Titles accept a fixed printable display
alphabet and must begin with an alphanumeric character. Export approval
covers bytes on stdout only; the shell, not the app, handles a user
chosen output file or redirection. Denied exports produce no stdout bytes.

An explicitly approved threshold is tested by Thirsty-Lang against the
current view's cents. A satisfied result is appended only to the local
sink, once per revision/category/threshold. The transaction rechecks the
revision and view before writing. External destinations are refused. There
is no background dispatcher. HAP-1 receipts identify decisions, effects,
and durable audit IDs when applicable. They do not contain raw source rows.
The bundled TARL policy gives its guest only stdin, stdout and named local
standard-library imports; it grants no file, process or network effect.
