# OrderLens

Order reconciliation with Python and SQLite

[Try the interactive sales report](https://lfgcg27.github.io/en/#proyecto/orderlens) · [Portfolio](https://lfgcg27.github.io/en/) · [Informe en español](https://lfgcg27.github.io/#proyecto/orderlens)

A fictional stationery shop needs reliable order totals before reporting sales. This project reproduces two ways those totals can go wrong.

| Scenario | What the program finds | Run |
|---|---|---|
| A page of orders is temporarily unavailable | The first page suggests €55. After retrying the missing page, a conflicting price leaves only €20 confirmed. | `python demo.py` |
| A SQL join matches an order to multiple channel records | The direct join reports €100. Grouping by order first restores the €60 total. Of that amount, €35 needs a channel assignment or review. | `python analisis.py` |

Both examples use synthetic data. They run locally with Python 3.12 and the standard library, including SQLite. The HTTP demo and its integration tests use a temporary port on `127.0.0.1`.

## Run the examples and tests

```console
python demo.py
python demo.py --fallo-persistente
python pedidos.py ejemplos/pedidos.json --json
python analisis.py
python -m unittest -q
```

The persistent failure exits with status 1 and omits the total. The file command accepts a complete batch of orders and returns a JSON report. Demo output and error messages are in Spanish.

## How it works

- [Order reconciliation](pedidos.py) groups observations by order ID. It counts matching observations once and sets aside any order with a conflicting or invalid amount. Amounts use integer cents, including zero.
- [HTTP demo](demo.py) retries the failed page once for selected HTTP responses and transport errors. A malformed response stops the batch. The demo expects two pages from a fixed dataset. A successful response with missing rows cannot be detected from page count alone. A live integration would need an independent record count or a snapshot identifier.
- [SQL analysis](analisis.py) compares confirmed amounts by order ID with the Python result. The [SQL views](conciliacion.sql) reduce channel assignments to one row per order before a left join, preserving sales with unknown channels. The report checks both order count and total. Tests also verify the channel of each order in the example.

## Input rules

Orders are a JSON list. Each record uses a text `id` and an integer `importe_centimos` greater than or equal to zero. Rows without a usable ID are reported separately. An invalid amount puts its order under review. Duplicate JSON keys and invalid constants such as `NaN` stop the batch.

The channel CSV uses the exact header `id,canal` and two fields per row. A row with an empty field is skipped. A row with a missing or extra column stops the report with a line number. An invalid header stops the report on the first line. The example uses Web and Tienda as channel names. The CSV reader rejects the reserved labels “Sin asignar” and “En conflicto” as channel names and identifies the offending line.

## Scope

I defined when an order should count as a sale and when a discrepancy should go to review. I used AI assistance to implement and test the rules in Python and SQL.

The demos read sample files and simulate HTTP locally. A retry preserves progress in memory during the same run. Starting a new run reloads the full batch. SQLite is rebuilt in memory on every run. Amounts and SQL totals must fit within SQLite's signed integer range. The project generates reports for review and makes no changes to any order or billing system.
