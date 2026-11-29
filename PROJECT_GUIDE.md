# Pharma Sales & Demand Intelligence: the complete project guide

*Phase 1 of the Intelligent Data Architectures project (Fall 2026). Written so that one person can
read it start to finish and then explain, defend and demo every part of the system.*

**How to read this guide.** Part 1 explains what we are solving and why. Parts 2 to 4 follow the data from
the CSV files to the dashboards. Parts 5 to 9 go deep on each moving part. Part 10 onward is for the demo,
the viva and quick revision. If you only have an hour, read Parts 1, 3, 4 and 13 (the questions you will be asked).

---

## Part 1. The problem and the idea

### 1.1 The business problem
A pharmaceutical company sells medicines through three routes: **retail pharmacies**, **hospital
pharmacies** and **e-commerce**. Separately, **hospitals** report how much of each medicine they
forecast, requested, received, consumed and could not supply. These feeds are separate files, at
different levels of detail, so nobody can answer simple questions such as:

- Did hospitals use more medicine than we forecast, and where?
- Where did demand go unmet, and when?
- Which sales channel brings in the revenue, and is it growing?
- Which medicines sell the most and the least, and are the slow ones really low value?

The course calls this **Problem 1: Sales and Demand Intelligence**. (Problems 2 and 3 are inventory/expiry and
cold-chain traceability; they are later phases.)

### 1.2 What we built
An **automated data warehouse and business-intelligence pipeline**:

> CSV files → validated staging in Postgres → two star schemas in DuckDB → checked KPIs →
> a copy for dashboards → Grafana dashboards. Apache Airflow runs the whole chain.

"Automated" means nobody runs scripts by hand: when new data arrives (a "refresh"), one trigger moves it through
every stage, and the dashboards change on their own.

### 1.3 Plain-language glossary (read once, refer back)
| Term | Meaning |
|---|---|
| **Data warehouse (DWH)** | A database designed for analysis, not for running a business. Data is cleaned and organised so questions are fast and consistent. |
| **ETL / ELT** | Extract, transform, load: move data from sources into the warehouse while cleaning it. |
| **Staging** | A holding area where data lands first, before it is trusted. |
| **Fact table** | The measurements: sales amounts, packs consumed. One row per event or per snapshot. Mostly numbers. |
| **Dimension table** | The context: which medicine, which pharmacy, which date. Mostly descriptions. |
| **Star schema** | A fact table in the centre with dimensions around it, like a star. |
| **Grain** | What exactly one row of a table represents. Getting the grain right is the first rule of modelling. |
| **Surrogate key** | A meaningless number we generate to identify a dimension row (for example MedicineKey 17). |
| **SCD Type 2** | "Slowly changing dimension": when a medicine's price changes we keep the old row and add a new one, so history stays correct. |
| **Junk dimension** | One small table that holds many low-cardinality flags (channel, payment method…) instead of many tiny tables. |
| **KPI** | Key performance indicator: a headline number such as fill rate. |
| **Orchestration** | A scheduler (Airflow) that runs steps in order, retries failures and shows what happened. |
| **Idempotent** | Safe to run twice: the second run changes nothing. |
| **Oversampling** | Here: generating realistic *extra* data so the pipeline has new data to process at each refresh. |

---

## Part 2. The data

### 2.1 The seven files, and the three we use
The course supplies seven CSV files. **Phase 1 uses three**; the others belong to Problems 2 and 3.

| File | Rows | One row is… | Used in Phase 1 |
|---|---|---|---|
| `01_master_data.csv` | 63 | one medicine (SKU) | Yes: the medicine master |
| `02_manufacturing_data.csv` | 561 | one production batch | No |
| `03_manufacturer_delivery_data.csv` | 999 | one shipment line | No |
| `04_warehouse_data.csv` | 112,184 | one warehouse lot on one day | No |
| `05_pharmacy_sales_data.csv` | 500,000 | one sales transaction | **Yes** |
| `06_hospital_demand_data.csv` | 27,216 | one hospital × one medicine × one month | **Yes** |
| `07_iot_streaming_data.csv` | 293,425 | one sensor reading | No (cold chain, Phase 3) |

Sizes worth remembering: 63 medicines (7 disease categories × 9), 60 pharmacies, 12 hospitals, 3 years
(2023 to 2025), 36 months. The sales file is about 219 MB.

### 2.2 Facts about the data we discovered (and had to handle)
These came from reading and testing the real files. They are good "we really looked at the data" talking points.

1. **Identifiers are text, not numbers.** GTIN-14 and GLN-13 codes start with a zero (for example `09506000000015`).
   Reading them as integers silently drops the zero, so we store them as text everywhere.
2. **`TraumaLevel = "None"` is a real value**, meaning "no trauma designation" (6 of 12 hospitals). A naive reader
   treats the text "None" as missing. We keep it as text.
3. **`ServiceLevelPct` is not the fill rate.** On every row it equals
   `100 × (1 − Unfulfilled / (Dispensed + Unfulfilled))`: a *dispensing* service level. The *request fill rate* is
   `Received / Requested`. They are different, so we show both and label them (about 99.96% vs 92.7%).
4. **Net sales is not reduced for returns.** `NetSalesAmountUSD = Gross − Discount` on every row. Returns are reported
   separately in `ReturnedQuantityPacks`.
5. **Sales begin on 2023-01-30.** January 2023 has two days of sales and February is a ramp-up, so the first two months must
   not be read as a collapse or used for growth.
6. **Margin is nearly flat (about 23.4%)** in every channel and year: the source applies a fixed markup, so margin does not
   distinguish channels. Revenue share and growth do.
7. **Only 3 of 63 medicines are cold-chain** (Semaglutide, Insulin Glargine, Insulin Aspart): 2.3% of packs but about 16% of sales.
8. **Delivery quantities repeat** on every sales row of the same delivery, so they are never summed at transaction grain.

### 2.3 Why two facts, not one
Sales (one row per transaction) and hospital demand (one row per hospital-medicine-month) are *different
business processes at different grains*. Forcing them into one table would repeat each hospital row for every sale of
that medicine in that month, multiplying the numbers. We keep **two fact tables** and compare them only after
summarising each to the same grain (medicine × month). Part 5.5 shows how bad the naive join is: 12× and 226×.

---

## Part 3. The architecture in one picture

```
 CSV files / generator
        |
        v   (Airflow, or the watcher, or the API)
 +--------------------+   +--------------------+   +---------------------+
 | INGESTION          |-->| VALIDATION         |-->| WAREHOUSE (DuckDB)  |
 | raw text in        |   | typed rows in      |   | 2 stars, SCD2,      |
 | Postgres staging   |   | Postgres staging   |   | aggregates, views   |
 | (nothing lost)     |   | bad rows -> dq_issue|  +---------------------+
 +--------------------+   +--------------------+              |
                                                               v
                          +---------------------+   +----------------------+
                          | VERIFY (23+ checks) |<--| (reads both sides)   |
                          +---------------------+   +----------------------+
                                     | passes
                                     v
                          +---------------------+   +----------------------+
                          | PUBLISH to Postgres |-->| GRAFANA (7 dashboards)|
                          | 'mart' schema, all  |   | read-only login       |
                          | or nothing          |   +----------------------+
                          +---------------------+
 Everything runs in Docker: Postgres 16, Apache Airflow 2.10.5, Grafana 11.6.
```

### 3.1 Why each technology
| Choice | Why |
|---|---|
| **Postgres 16 for staging** | A reliable place for raw and typed copies. Version 16 is required: validation uses `pg_input_is_valid()` to test whether text is a valid date or timestamp without raising an error. |
| **DuckDB for the warehouse** | A fast analytical (column-oriented) engine in a single file. Perfect for star-schema queries over 500,000 rows with no server to run. Its limit: **one writer at a time**, which shapes the design. |
| **A second copy in Postgres (`mart` schema)** | Grafana reads Postgres, not the DuckDB file. This avoids file-lock clashes with the pipeline's single writer. |
| **Apache Airflow 2.10.5** | Orchestration: ordered tasks, retries, history, a UI, and a "pool" that enforces one warehouse writer. |
| **Grafana 11.6** | Dashboards defined as code and provisioned automatically, so anyone can rebuild them identically. |
| **Docker Compose** | One command starts everything; same behaviour on every machine. |
| **Python modules, one function per step** | The same code runs from Airflow, from tests or from a terminal. |

### 3.2 The four layers (and the discipline between them)
1. **Raw staging** keeps every value as text exactly as delivered. Nothing is lost before inspection.
2. **Typed staging** holds parsed, rule-checked rows. Rows that fail go to a quarantine table, not into the data.
3. **Warehouse (DuckDB)** holds the dimensional model for analysis.
4. **Serving (Postgres `mart`)** holds dashboard-sized copies that Grafana reads.

A bad file is stopped at the earliest layer that can detect it, and a refresh never reaches the dashboards unless the verification checks pass.

### 3.3 Where the code lives
Part 11 is a file-by-file map. The short version: `pipeline/` (the steps), `pipeline/sql/` (the DDL and queries),
`pipeline/generate/` (the data generator), `airflow/` (the DAGs), `grafana/` (dashboard builders and JSON),
`oversampled/` (generated data), `tests/` (five test suites).

---

## Part 4. One refresh, step by step

The refresh DAG `sdi_refresh` runs seven tasks in a chain:

> **generate → deliver → stage → validate → load → verify → publish**

You trigger it with `refresh_number` 1 (Q1 2026) or 2 (Q2 2026). Each task is a plain function in
`pipeline/tasks.py` that returns a small summary (it appears in Airflow as the task's result) and **raises an error
when the pipeline must stop**.

### 4.1 generate (about 3 to 10 s)
Makes sure the refresh's CSV files exist in `oversampled/refresh<N>/`, creating them if missing (and any earlier refresh
they depend on). If the files exist, it reuses them. See Part 8 for how the data is created.

### 4.2 deliver (about 3 s)
Copies the files into the **landing zone** (`landing/`) the way an upstream system would: copied to a hidden
`.incoming/*.part` name first, then renamed into place, so nothing ever sees a half-written file.

### 4.3 stage (about 20 to 26 s): ingestion
`pipeline/watcher.py` and `pipeline/ingest.py`. For each file in the landing zone:

1. **Classify** it by file name pattern (`05_pharmacy_sales_data*.csv` is sales, and so on). Unknown names are ignored.
2. **Wait until the file is stable** (size and modified time unchanged for two polls), so a file still being copied is not read.
3. **Hash it (SHA-256).** If the same content was already staged for that source, record a `skipped_duplicate` batch and stop.
4. **Check the header exactly**: every column name, in order. A changed file fails loudly instead of loading shifted columns.
5. **Stream it into Postgres in chunks of 100,000 rows** using COPY, so the 219 MB file never sits in memory. Rows with the wrong number
   of fields are logged as `malformed_column_count` in `staging.dq_issue`.
6. Record everything in **`staging.ingest_batch`** (rows read and loaded, duration, status, file path, trigger).
7. **Archive** the file to `landing/archive/` (or `landing/failed/` if ingestion failed).

The raw tables are **UNLOGGED** (no write-ahead log): bulk loads are much faster and the data is reproducible from the file.
The trade-off: an unclean Docker restart empties them, so later steps check that the raw row count still matches the batch record.

A **Postgres advisory lock** guarantees only one processor (watcher, API or Airflow task) works on the landing zone at a time.

### 4.4 validate (about 26 to 30 s)
`pipeline/validate.py`. Turns raw text into typed, checked rows. For each staged batch, in slices of 100,000 rows, inside one
transaction per batch:

- **Parse** every column strictly. Blank required value = `missing_required`. Present but unparseable = `invalid_value`.
- Apply **reject rules** (row is quarantined) and **warn rules** (row is loaded, the problem is recorded). See Part 6.
- Reject duplicates: repeated IDs inside a batch, IDs already loaded (`already_loaded`), and a repeated hospital × medicine × month.
- Insert good rows into the typed tables `staging.stg_medicine`, `stg_sales`, `stg_hospital_demand`.
- Every finding goes into **`staging.dq_issue`** with the rule name. The batch moves to status `validated`.

A guard in `tasks.py` stops the pipeline if more than **1%** of a batch's rows are rejected (`DQ_MAX_REJECT_RATE`).

### 4.5 load (about 7 to 9 s)
`pipeline/mart.py`. Moves validated batches that are not yet in the warehouse into DuckDB, in one **transaction** (all or nothing):

1. Extract the new rows from Postgres through a scratch CSV into typed DuckDB temp tables.
2. Extend `dim_date` to cover every date.
3. Apply **SCD Type 2** to Medicine, Pharmacy and Hospital (Part 5.3).
4. Add newly seen combinations to the two junk dimensions.
5. Insert **facts**, looking up each dimension version *as of the event date*. IDs already present are skipped.
6. Record the batch in `etl_batch_load`, rebuild the aggregate tables and views (`mart_serving.sql`), and commit.

If anything fails, the transaction rolls back and the warehouse is untouched.

### 4.6 verify (about 13 to 40 s)
`pipeline/verify.py`. Runs the reconciliation checks and the analytical queries (Part 7). If **any** check fails the task raises
and the pipeline stops before publishing. It also writes `warehouse/reports/phase1_verification.md`.

### 4.7 publish (about 4 to 12 s)
`pipeline/publish.py`. Copies the dashboard-sized tables from DuckDB to the Postgres `mart` schema **inside one transaction**,
compares row counts and totals with DuckDB, and fails (changing nothing) on any difference. Grafana therefore never sees a half-finished refresh (Part 9).

### 4.8 Timing (measured on the rehearsal)
A full refresh takes about **1.6 to 2.2 minutes**. Per stage (seconds), refresh 1 / refresh 2:
generate 9.5 / 2.9, deliver 3.4 / 2.5, stage 20.6 / 26.0, validate 22.0 / 29.6, load 6.9 / 9.2, verify 41.8 / 13.0, publish 8.6 / 3.7.
Wall clock: 129 s and 99 s. The initial load of the original 500,000-row file takes about 8 minutes (the sales file alone about 2 minutes to stage).

### 4.9 Running a step again is safe
Every step skips work already done: generation reuses files, delivery skips files already waiting, staging skips identical
content, validation and load only handle batches not yet processed, publish replaces the tables atomically.

---

## Part 5. The data model (the heart of the project)

### 5.1 The two stars

```
                        Dim_Date (conformed)
              SalesDate | DeliveryDate        DemandMonth
                  \          |                   /
 Dim_Pharmacy --- FactSales   Dim_Medicine   FactHospitalDemand --- Dim_Hospital
 (SCD2)          (transaction)  (conformed,   (hospital x medicine   (SCD2)
 Dim_SalesContext               SCD2)          x month)             Dim_DemandContext
 (junk)                                                              (junk)
```

**FactSales**: one row per `SalesTransactionID`. Measures: packs sold, unit price, gross, discount, net, tax,
cost of goods, gross margin, packs returned. All fully additive except the unit price. Degenerate keys (IDs kept on the fact):
transaction, order and delivery IDs.

**FactHospitalDemand**: one row per hospital × medicine × month. Measures: forecast, requested, approved, received, emergency,
dispensed, consumed, wastage, unfulfilled packs and stockout days (additive); opening and closing stock (**semi-additive**: add across hospitals, never across months);
`ServiceLevelPct` (**non-additive**: never add or average it).

### 5.2 The dimensions
| Dimension | Rows | Type | Notes |
|---|---|---|---|
| Dim_Date | 1,097 | Type 0, conformed | A row per day for 2023 to 2025 plus the unknown row. Role-playing: the same table is used as SalesDate, DeliveryDate and DemandMonth. `MonthStartDateKey` lets the two facts meet at month grain. |
| Dim_Medicine | 64 at baseline | **SCD2**, conformed | 63 medicines + unknown. Shared by both facts. |
| Dim_Pharmacy | 61 | **SCD2** | 60 pharmacies + unknown. |
| Dim_Hospital | 13 | **SCD2** | 12 hospitals + unknown. Monthly occupancy and disease counts are deliberately **not** here: they change monthly and would be double counted. |
| Dim_SalesContext | 454 | Junk | 453 observed combinations of channel, customer segment, payer, payment method, prescription flag, e-commerce status, return flag and sale status. |
| Dim_DemandContext | small | Junk | Observed combinations of request status and formulary status. |

**Unknown member.** Every dimension has a row with key 0. If a fact row cannot find its dimension row, it gets key 0 instead of being dropped. The verification step then checks that
no fact points at key 0 (so a problem is visible, not hidden).

**Foreign keys are verified, not declared.** DuckDB refuses to update a dimension row that a declared foreign key points at, and SCD2 must
close old versions in place. So integrity is proven by checks (Part 7) instead.

### 5.3 SCD Type 2: a worked example
Medicine `MED001` costs **$2.90**. In refresh 2 its price rises 5% to **$3.04**, effective 2026-04-01.

Before refresh 2, `dim_medicine` has one row for MED001:

| MedicineKey | MedicineID | RetailPrice | EffectiveFrom | EffectiveTo | IsCurrent |
|---|---|---|---|---|---|
| 12 | MED001 | 2.90 | 1900-01-01 | 9999-12-31 | true |

After the refresh the old row is **closed** and a new one is **added** (the key numbers here are illustrative):

| MedicineKey | MedicineID | RetailPrice | EffectiveFrom | EffectiveTo | IsCurrent |
|---|---|---|---|---|---|
| 12 | MED001 | 2.90 | 1900-01-01 | **2026-03-31** | false |
| 64 | MED001 | **3.04** | **2026-04-01** | 9999-12-31 | true |

How the code does it (`apply_scd2` in `mart.py`):
- A **row hash** (MD5 of all tracked attributes) detects a change. Same hash, no change.
- Versions are ordered by the **event date** (for medicines, the master file's effective date).
- The first version of any key starts at **1900-01-01**, so facts dated before the first master row still resolve.
- When a change arrives, the old version's `EffectiveTo` becomes the day before the new `EffectiveFrom`.

Facts are linked by date: a sale on 2026-03-15 finds the $2.90 version, a sale on 2026-04-15 finds the $3.04 version
(`sales_date BETWEEN EffectiveFrom AND EffectiveTo`). After refresh 2 the dimension holds **68 medicine versions, 5 closed**
(5 medicines were repriced). The verification step proves each key has exactly one current version and the date ranges touch with no gaps or overlaps.

### 5.4 Ratio of sums, not average of ratios
Every percentage KPI is computed from **summed numerators and denominators**:

- Over forecast = (Σ consumed − Σ forecast) / Σ forecast
- Forecast WAPE = Σ |consumed − forecast| / Σ consumed (absolute errors taken at hospital × medicine × month first, so over- and under-forecasts do not cancel)
- Request fill rate = Σ received / Σ requested
- Gross margin rate = Σ margin / Σ net sales

Averaging row percentages would overweight tiny rows. Zero denominators return NULL. This is also why the WAPE and fill-rate tiles have no sparkline: a line of monthly ratios is not the ratio of the totals.

### 5.5 Aggregate first, then compare (the 12× and 226× trap)
To compare sales with hospital use for the same medicine and month, the obvious query joins the two fact tables on medicine and month. That multiplies every sales row by
every hospital row for that medicine and month. Our verification step runs the naive join on purpose and shows the damage:
sales packs come out **12.0×** too high and consumed packs **226.4×** too high. The correct approach (query q3) first
summarises each fact to medicine × month (`agg_sales_month`, `agg_hospital_demand_month`), then joins the two small summaries. A check proves q3's totals equal each fact's totals exactly.

### 5.6 Serving layer (inside DuckDB)
`pipeline/sql/mart_serving.sql` rebuilds after every load:
- Views `v_sales` and `v_hospital_demand` flatten each star once so every query uses the same definitions.
- `ChannelGroup` is defined once: e-commerce channel → "E-commerce"; physical sale at a hospital pharmacy → "Hospital pharmacy"; other physical sales → "Retail pharmacy".
- Tables `agg_sales_month` (5,779 rows at baseline) and `agg_hospital_demand_month` (2,268 rows) hold monthly summaries by medicine.

### 5.7 Physical design notes
DuckDB has no declarative partitioning, so facts are inserted in **date order**: its automatic zone maps then skip whole blocks when a query filters by date.
Unique indexes on the source IDs (`SalesTransactionID`, `HospitalDemandRecordID`) make loads idempotent.

---

## Part 6. Data quality

### 6.1 The principle: never silently lose or change data
- A row that breaks a **hard rule** is **rejected**: not loaded, but logged in `staging.dq_issue` with the exact rule and the row number.
- A row that breaks a **soft rule** is **warned**: loaded as delivered, and the discrepancy is logged. **Source values are never recalculated or overwritten.**

### 6.2 Reject rules (examples)
Missing or unparseable required fields; unknown `MedicineID` (not in the master); negative quantities or amounts; price ≤ 0;
discount greater than gross; returned greater than sold; percentages outside 0 to 100; stockout days greater than the days in that month;
storage min temperature above max; duplicate IDs; duplicate hospital × medicine × month.

### 6.3 Warn rules (examples)
Gross ≠ quantity × price; net ≠ gross − discount; margin ≠ net − cost (each to the cent); return flag disagreeing with returned quantity;
sale date vs timestamp; delivery after sale; sold after batch expiry; approved > requested; received > approved;
stock flow (opening + received − dispensed − wastage ≠ closing); GTIN differs from the master; `DemandMonth` not the first of the month.

### 6.4 What the real data produced
The supplied data produced **zero rejects and zero warnings**: all arithmetic identities hold on every row. So the reject and warn paths are exercised by the test suite
(`test_pipeline_negative.py`), which injects bad rows deliberately and checks each rule class. Be ready to say this: "the dashboards show 0 data-quality issues because the data is clean; the tests prove the rules would catch problems."

### 6.5 Idempotency
Re-delivering the same file is detected by its hash. Re-delivering the same *rows* in a different file is caught by `already_loaded`.
A master (medicine) row may legitimately repeat in later batches (that is how SCD2 changes arrive), so only in-batch duplicates are rejected there.

---

## Part 7. Verification: how we know the numbers are right

`verify.py` runs these check families. At the baseline there are **23 checks**, all passing; the count grows with each batch (28 with six batches, 32 after both refreshes).

| Family | What it proves |
|---|---|
| Source vs raw (per sales/hospital file) | The CSV's row count and every measure total equal what was staged: ingestion lost nothing. Each file is checked once, then remembered (`source_verified_at`); `VERIFY_FULL=1` forces a re-check. |
| Batch accounting (per batch) | rows read = rows valid + rows rejected. Nothing vanished. |
| Staging vs warehouse (2) | Row counts and all measure totals in Postgres equal the DuckDB facts. |
| Foreign keys (9) | No fact points at the unknown member or at a missing dimension row. |
| SCD2 (3) | Exactly one current version per key; date ranges contiguous, non-overlapping. |
| Grain (1) | No duplicate hospital × medicine × month in the fact. |
| Cross-fact (1) | Query q3 preserves both facts' totals, with the naive-join inflation shown for contrast. |
| Aggregates (2) | The monthly summary tables equal the fact tables. |

It also runs the **eight analytical queries** from `analysis_queries.sql` (q1, q1b, q2, q2b, q3, q3b, q4, q5), logs their timings to `etl_query_log`
(feeds the query-performance dashboard), and writes the markdown report.

Two of those queries worth knowing: **q3b** finds medicines whose sales rose in the latest 6 months *and* had unmet hospital demand. It returned
no rows on the original data; after refresh 1 it returns **13 medicines**: an example of a new insight appearing when new data arrives.
**q5** ranks fast and slow movers by packs over the latest 12 months, including medicines with no sales.

---

## Part 8. The oversampled data (the generator)

### 8.1 Why it exists
The course requires data generated for *each refresh*, covering *different periods*, *added to* history. We generate two quarterly refreshes:

| Refresh | Period | Files |
|---|---|---|
| 1 | Jan to Mar 2026 | sales (48,600 rows), hospital demand (2,268 rows) |
| 2 | Apr to Jun 2026 | master (63 rows, price change), sales (48,600), hospital demand (2,268) |

Result: **36 → 39 → 42 months**. The files, `DATA_DICTIONARY.md` and `generation_manifest.json` are in `oversampled/` (about 43 MB, stored with Git LFS).

### 8.2 How big, and why
`48,600 = 180,000 × 1.08 ÷ 4`: one quarter of 2025's 180,000 sales rows, grown 8% (the average of the observed 6.5% and 9.1% yearly growth). That is about 10% of the
original data per refresh, so a live refresh takes minutes. Hospital rows: `12 hospitals × 63 medicines × 3 months = 2,268`.

### 8.3 How sales are made
Real sales since July 2024 are **resampled in whole delivery blocks** (about 367 deliveries of about 132 sales each, as observed). New transaction, delivery and prescription IDs are issued,
dates are placed inside the window using the historical weekday mix, and only lots that will not expire within 30 days of the window are used. All money columns are **recomputed with the source's own rules**:
discount by promotion code (5%, 5%, 8%, 10%), 6% tax, cost = quantity × wholesale price. Rounding mimics Python's `round()` because the source does. Verified on all 500,000 original rows: gross, cost and unit price reproduce exactly.

### 8.4 How hospital demand is made
A month-by-month **simulation**: forecast = same month last year × 1.03 × small noise; request, approval and receipt ratios are drawn together from real *non-stockout* rows; **stock is chained** (this month's opening = last month's closing, starting from the last real month). Stockouts and unfulfilled demand therefore *emerge from stock levels* instead of being copied.
The source's identities hold on every generated row (closing = opening + received − dispensed − wastage; service level formula; "Partially fulfilled" exactly on stockout rows).

### 8.5 The price change that demonstrates SCD2
Refresh 2's master file raises retail and wholesale prices **5%** for five medicines (MED001, MED034, MED039, MED041, MED053) effective 2026-04-01, with the effective date advanced so the warehouse does not back-date it.

### 8.6 Reproducible
The fixed seed **20261** regenerates identical files (verified byte for byte). Each refresh and each data stream derives its own random generator from (seed, refresh, stream), so refresh 2 does not depend on running refresh 1 first.

### 8.7 Honest limits
- The data is synthetic. 2026 months look taller and smoother than mid-2025: each refresh spreads a fixed quarterly total, while the source is bursty (for example one 95,000-row burst in January 2025).
- Only the three Phase 1 sources are generated.

---

## Part 9. Serving the dashboards

### 9.1 Why we copy to Postgres
Grafana reading the DuckDB file directly would hold a lock and could block the pipeline's single writer. So the verified, dashboard-sized tables are **copied to a Postgres `mart` schema**.
The 500,000-row `fact_sales` is *not* published; it is represented by its monthly aggregate. Published: the six dimensions, `fact_hospital_demand`, the two aggregates, `etl_batch_load`, `etl_query_log`, plus `table_stats` (row counts, date coverage),
`storage_stats` (sizes of staging tables) and `publish_log` (one row per publish).

### 9.2 Atomic and checked
All tables are replaced in **one database transaction**: readers see the old data until the new data is complete. Then row counts and measure totals are compared with DuckDB. Any difference raises an error and the transaction rolls back, so the dashboards keep the previous good data.

### 9.3 Read-only access
Grafana connects as the `grafana_reader` role, which can `SELECT` only from the published tables and two log tables (`ingest_batch`, `dq_issue`). It cannot see raw data and cannot write.

---

## Part 10. Orchestration and automation

### 10.1 The two Airflow DAGs
- **`sdi_initial_load`** (run once on a fresh checkout, about 8 minutes): ingest the supplied extract → validate → load → verify → publish.
- **`sdi_refresh`** (run per refresh): generate → deliver → stage → validate → load → verify → publish. Parameters: `refresh_number` (1 or 2) and `regenerate` (false by default). `schedule=None` (triggered on demand), `max_active_runs=1`,
  one retry after 30 seconds, and a time limit per task.

The DAG files only wire functions from `pipeline/tasks.py`. Task results (small JSON summaries) are passed between tasks and visible in the Airflow UI.

### 10.2 The `warehouse` pool
DuckDB allows one writer. An Airflow **pool** named `warehouse` with **1 slot** makes every warehouse-touching task wait its turn, so two runs can never write at once. (Do not run the load from the command line while Airflow is loading.)

### 10.3 Watcher and API (the "24/7 arrival" path)
- **`pipeline/watcher.py`** polls the landing folder every 5 seconds (polling, not file-system events, because events are unreliable on Docker bind mounts on Windows). A file is processed only after it has been unchanged for two polls.
- **`pipeline/api.py`** (FastAPI) lets another system upload files: `PUT /files/{name}` (validates the name and header, writes to a hidden folder, renames when complete), `POST /process` (stage now), `GET /batches`, `/sources`, `/health`. The API does not load data itself; staging happens in the watcher, so every path produces the same batch records.
- Both use the same ingestion code and the same Postgres advisory lock. The watcher and API do not trigger Airflow; inside the DAG the `stage` task calls the same staging code directly.

### 10.4 Running outside Airflow
`python -m pipeline.run_phase1 [ingest|landing|validate|mart|verify|publish]` runs any step from a terminal.

---

## Part 11. The dashboards

Seven dashboards are generated by code (`grafana/build_dashboards.py` for helpers and the four pipeline dashboards, `grafana/build_bi.py` for the three business ones) and provisioned automatically. All use the Postgres `mart` schema through the read-only role.
Rebuild with `python grafana/build_dashboards.py`; test every panel query with `python tests/test_dashboards.py`.

### 11.1 Design rules we applied
- **Colour means something:** green on target, amber watch, coral failing, cyan actual volume, slate baseline/forecast. Channels keep fixed colours (blue retail, orange hospital pharmacy, green e-commerce); cold chain is orange.
- **No clipped text:** short tile titles (full wording in the tooltip), explicit table widths, short labels.
- **Honest scales:** fill rate on an 88 to 96% axis with a dashed 95% target line (the 95% is *our assumption*: the source defines no SLA). Table bars scale to the visible rows.
- **Axes fit the data:** monthly charts end at the last month with data and grow after a refresh.
- **Filters apply to every panel;** the heat map shows only categories and hospitals in the current filter.
- **One screen:** each business dashboard shows compact tiles and its **two key charts** first; the rest sits in collapsed sections. Filters sit in the top bar (Grafana 11.6 cannot place them in a left panel).

### 11.2 Business dashboards (the story each tells)
**1. Hospital forecast vs consumption** (home page). Tiles: over forecast (+1.1%), forecast WAPE (5.9%), fill rate (92.7%), service level (99.96%), unfulfilled packs (2,563), stockout days (159).
Key charts: forecast vs consumption per month; unfulfilled demand by month. Detail: variance by disease category (Infectious +1.39% highest), largest forecast gaps by medicine, forecast error by month (no improvement over time),
fill rate by month vs the 95% target, a **hospital × disease-category heat map** and a hotspots table (Pacific University Hospital has 850 unfulfilled Pain & Inflammation packs), and stockout days by hospital.
*Story:* hospitals use about 1% more than forecast, supply falls short mainly at a few hospitals and categories, in recurring peaks (Dec 2024, Oct 2025).

**2. Channel revenue and margin.** Tiles: net sales ($5.97M), packs, transactions, margin (23.4%), return rate (1.00%), 12-month growth (+10.3%).
Key charts: net sales by month and channel (stacked); revenue share (retail 60.1%, hospital pharmacy 23.0%, e-commerce 16.9%). Detail: yearly stacked totals, growth by channel (e-commerce +13.9%, retail +11.8%, hospital +3.8%), margin and returns table, net sales by disease category.
*Story:* retail is the bulk; e-commerce grows fastest; margin does not separate channels. The tall bars (Dec 2023, Jan 2024, Jan 2025) are bulk deliveries in the data, not seasonality.

**3. Fast and slow movers.** Tiles for the selected window (default last 12 months): net sales, packs, cold-chain share of sales (16%) and of packs (2.3%), fastest mover (Amoxicillin), slowest mover (Semaglutide).
Key charts: top 10 by packs; top 10 by net sales. Detail: bottom 10 by packs, disease categories, cold-chain table (net per pack: Semaglutide $120), the full ranking.
*Story:* **volume is not revenue**: Semaglutide sells the fewest packs yet is second by revenue.

### 11.3 Pipeline (data-engineering) dashboards
- **Batch ingestion:** success rate, failed batches, files and rows loaded, load speed; load duration, rows and speed per file; data-quality findings by rule; every batch.
- **Storage and coverage:** fact rows, DuckDB and Postgres size; rows per table; staging storage by source domain; date coverage (any month gap shows red); every table.
- **Query performance:** average and slowest query, error rate; average time per query; total per run; per-query statistics; a "What failed?" table of errors (the 2.6% error rate is one early bug, since fixed).
- **Refresh monitor:** proves new data arrived: last publish, months of sales data (36 → 42), latest month, files staged, rows after each publish, net sales per month, newest batches.

### 11.4 How dashboards stay in sync
Grafana reads the Postgres `mart` tables and refreshes every 30 seconds, so a publish becomes visible within half a minute.

---

## Part 12. Performance, testing and engineering story

### 12.1 Two bottlenecks we found and fixed
The first rehearsal took **6.6 and 8.2 minutes** per refresh:
1. **Load wrote its scratch CSV onto a Windows Docker bind mount**, where many small writes are very slow (130 s of 146 s). It now writes to the container's temp folder: load dropped from about 136 s to about 8 s.
2. **Verify re-read every historical CSV** each run (the 218 MB sales file alone took over a minute), so each refresh was slower than the last. Now each file is reconciled once and remembered: verify dropped from 156 s to about 15 s.

An earlier fix: Postgres validation was very slow because the parsing helper functions marked `IMMUTABLE` were not inlined; marking the date/time helpers `STABLE`, plus larger memory settings (`work_mem` 128 MB, `shared_buffers` 512 MB), made validation about 4× faster.

### 12.2 Tests (five suites, 14 test functions, all passing)
| Suite | Tests | Protects |
|---|---|---|
| `test_generator.py` | 5 | Generated files obey the source's rules (IDs, money identities, distributions, hospital identities, SCD2-ready master). |
| `test_pipeline_negative.py` | 1 (large) | Every reject/warn rule, malformed rows, duplicates, skipped re-deliveries, SCD2 versions, no-op re-runs. |
| `test_tasks.py` | 2 | Two full refreshes through the task chain; a bad batch stops at the validate gate; restart safety; publish parity and atomicity. |
| `test_watcher_api.py` | 4 | File-stability detection, watcher lifecycle, second processor gets "busy", API upload rules. |
| `test_dashboards.py` | 2 | All 76 panel queries (plus the annotation) run through Grafana's API with the filters resolved as a browser would. Needs the stack running. |

### 12.3 Practical environment lessons
Docker Hub timed out (we pull through a mirror); PyPI is slow (long pip timeouts); Windows bind mounts are slow for small writes; Docker Desktop must be started after a reboot.

---

## Part 13. The questions you are likely to be asked

1. **Why two fact tables?** Different processes, different grains. One table would repeat hospital rows per sale and multiply totals (12× and 226× in the naive join). We aggregate each to medicine × month before comparing.
2. **Why DuckDB and Postgres both?** Postgres is the reliable staging/ODS and the BI source; DuckDB is a fast analytical store for the star schema. Grafana reads Postgres so it cannot block DuckDB's single writer.
3. **What is SCD Type 2 and where do you use it?** Keep history by closing the old row and adding a new one. Medicine, Pharmacy and Hospital. Demo: MED001 $2.90 → $3.04 on 2026-04-01; 68 versions, 5 closed.
4. **How do you know the numbers are correct?** 23 reconciliation checks per run (source to raw, raw to staging, staging to warehouse, keys, SCD2, grain, cross-fact, aggregates); the pipeline stops if any fails.
5. **What happens with bad data?** Hard-rule failures are quarantined in `dq_issue`; soft ones are loaded and flagged. Source values are never altered. A batch with over 1% rejected rows stops the pipeline.
6. **What if the same file arrives twice?** The SHA-256 hash catches it (skipped duplicate); duplicate row IDs are rejected; loads skip IDs already present.
7. **What if something fails halfway?** Each stage is transactional (validation per batch, warehouse load as one transaction, publish as one transaction). The previous good data stays visible.
8. **How is it automated?** Airflow DAG `sdi_refresh` with seven tasks, a one-slot warehouse pool, retries and timeouts; plus a watcher and API for arrival of files.
9. **How did you create new data?** A seeded generator: resampled real delivery blocks for sales with the source's own money rules, a chained-stock simulation for hospitals, and a 5% price rise on five medicines in refresh 2.
10. **Why are there no data-quality issues on the dashboard?** The supplied data is clean; the tests inject bad rows to prove the rules work.
11. **Why is fill rate different from service level?** Different definitions (received/requested vs 1 − unfulfilled/(dispensed + unfulfilled)). The source's `ServiceLevelPct` is the second.
12. **Why does margin not appear as a chart?** It is about 23.4% everywhere (a fixed markup in the source), so a chart would exaggerate a 0.05-point range. We show it as a tile and a table.
13. **Is the 95% target line real?** No. It is our assumption, stated in the dashboard text; the source has no service-level agreement.
14. **What did you not do?** Excel (.xlsx) ingestion (supplied sources are CSV; it can plug into the same entry point), the streaming-ingestion dashboard (belongs with the Phase 3 IoT data), filters in a left side panel (Grafana 11.6 limit), and the four other source files (later phases).
15. **What was the hardest problem?** Performance of the refresh (6.6 to 8.2 minutes down to about 2), caused by bind-mount scratch writes and re-reading all history during verification.
16. **How would it scale?** Chunked loading, incremental verification, batch-based processing and aggregate tables already avoid rereading history. A larger deployment would move DuckDB to a server-class warehouse and run Airflow on a real executor.

---

## Part 14. File-by-file map

| Path | What it does |
|---|---|
| `pipeline/config.py` | Settings from environment variables (ports, paths, chunk size, scratch folder). |
| `pipeline/sources.py` | The three sources: expected file patterns, exact column lists, key columns. |
| `pipeline/db.py` | Connection helpers for Postgres and DuckDB. |
| `pipeline/ingest.py` | Stream a CSV into raw staging as one batch (hash, header check, chunked COPY). |
| `pipeline/watcher.py` | Landing-zone watcher and the shared `process_landing()` used by Airflow and the API. |
| `pipeline/api.py` | FastAPI upload and status endpoints. |
| `pipeline/validate.py` | Typing, reject/warn rules, quarantine, duplicates; generates the typed-table DDL. |
| `pipeline/mart.py` | Load into DuckDB: SCD2, junk dimensions, facts, aggregates, one transaction. |
| `pipeline/verify.py` | The reconciliation checks, query timings, the markdown report. |
| `pipeline/publish.py` | Copy dashboard tables to Postgres `mart`, parity checks, the read-only role. |
| `pipeline/tasks.py` | One function per Airflow task (the DAGs only wire these). |
| `pipeline/run_phase1.py` | Command-line runner for any step. |
| `pipeline/sql/staging_ddl.sql` | Batch and quality tables and the strict parsing functions. |
| `pipeline/sql/mart_ddl.sql` | The star schemas, sequences, ETL metadata, unknown members. |
| `pipeline/sql/mart_serving.sql` | Views and monthly aggregate tables. |
| `pipeline/sql/analysis_queries.sql` | The eight named analytical queries. |
| `pipeline/generate/` | The data generator (`sales.py`, `hospital.py`, `master.py`, `dictionary.py`, `__main__.py`). |
| `airflow/dags/` | `sdi_initial_load_dag.py` and `sdi_refresh_dag.py`. |
| `airflow/Dockerfile`, `entrypoint.sh` | Airflow image and startup (database, login, warehouse pool, scheduler, web UI). |
| `docker-compose.yml` | Postgres (tuned), Airflow and Grafana. |
| `grafana/` | Builders, provisioning (datasource, dashboards) and the seven generated dashboard JSON files. |
| `oversampled/` | Generated refresh files, `DATA_DICTIONARY.md`, `generation_manifest.json`. |
| `dataset/` | The supplied CSV files and profile. |
| `warehouse/` | The DuckDB file (not committed) and the verification report. |
| `tests/` | The five test suites. |
| `Milestone.1.SDI.DWH.Excel.xlsx` | The design workbook (logical model, mappings, rules, KPIs). |
| `README.md`, `PROJECT_DECISIONS.md` | How to run it; every design decision (1 to 24) with reasons. |

---

## Part 15. Running it

```bash
docker compose up -d postgres airflow grafana     # start everything
# Airflow  http://localhost:8080   (admin / admin)
# Grafana  http://localhost:3000   (view without login; admin / admin to edit)

# First time only: load the original extract
#   Airflow UI > sdi_initial_load > Trigger   (about 8 minutes)

# A refresh: Airflow UI > sdi_refresh > Trigger DAG w/ config > {"refresh_number": 1}
docker exec pharma-airflow airflow dags trigger sdi_refresh -c '{"refresh_number": 1}'

.venv/Scripts/python tests/test_dashboards.py     # check every dashboard query
```

Rehearse a refresh without using up the real ones: clone the database and warehouse and point Airflow and Grafana at the clone (README, "rehearse a refresh"). Before a real demo, run
`python -m pipeline.run_phase1 verify` once so the original files are already verified; afterwards, restore the verification report with `git checkout warehouse/reports/phase1_verification.md`.

---

## Part 16. Numbers to remember

| Item | Value |
|---|---|
| Source files used / total | 3 of 7 |
| Medicines / pharmacies / hospitals | 63 / 60 / 12 |
| Original sales rows / hospital rows | 500,000 / 27,216 |
| Months: baseline → refresh 1 → refresh 2 | 36 → 39 → 42 |
| Refresh size | 48,600 sales rows + 2,268 hospital rows (+63 master rows in refresh 2) |
| Fact rows after refreshes | sales 500,000 → 548,600 → 597,200; demand 27,216 → 29,484 → 31,752 |
| Generator seed | 20261 |
| Medicines repriced (+5%) | MED001, MED034, MED039, MED041, MED053 (MED001: $2.90 → $3.04) |
| Medicine versions after refresh 2 | 68 (5 closed) |
| Verification checks at baseline | 23 |
| Naive-join inflation | 12.0× sales packs, 226.4× consumed packs |
| Net sales | $5.97M → $6.56M → $7.06M |
| Gross margin rate | 23.39% (flat) |
| Hospital consumed packs | 5,649,506 → 6,167,512 → 6,643,293 |
| Unfulfilled packs | 2,563 → 3,091 → 3,482 |
| Over forecast / WAPE / fill rate / service level (baseline) | +1.1% / 5.9% / 92.7% / 99.96% |
| Revenue share (retail / hospital / e-commerce) | 60.1% / 23.0% / 16.9% |
| Cold-chain share of packs / of sales | 2.3% / 16.0% |
| q3b result | 0 rows at baseline → 13 medicines after refresh 1 |
| Storage (Postgres + DuckDB) | 352 MB → 416 MB → 475 MB |
| Refresh wall clock | about 99 to 129 s (earlier: 6.6 to 8.2 minutes) |
| Dashboards / panels | 7 / 76 |
| Tests | 5 suites, 14 test functions |

---

## Part 17. Honest limits (say them before you are asked)

- The data is **synthetic**, and 2026 months are smoother than the source's bursty history.
- Only **3 of 7** sources are built; the others are later phases.
- **Excel ingestion** was not built (the supplied sources are CSV); **streaming ingestion** is deferred to the IoT phase.
- The dashboard filters sit in a **top bar**; a left-hand filter panel is not possible in Grafana 11.6.
- The **95% fill-rate target** is our assumption.
- **Net sales ignores returns** (the source's definition); returns are shown separately.
- January 2023 is a **partial month** and February a ramp-up; growth figures exclude them.
- The pipeline is built for a **single machine** (DuckDB single writer, LocalExecutor); scaling out would need a different warehouse and executor.
