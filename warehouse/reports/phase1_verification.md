# Phase 1 verification report

Generated 2026-12-25 19:47 UTC · run `20261225T194723Z-c3a9b3` · **44/44 checks passed**

## Warehouse contents

| Object | Rows |
|---|---|
| dim_date | 2,558 |
| dim_medicine | 69 |
| dim_pharmacy | 61 |
| dim_hospital | 13 |
| dim_sales_context | 454 |
| dim_demand_context | 7 |
| fact_sales | 597,200 |
| fact_hospital_demand | 31,752 |
| agg_sales_month | 6,722 |
| agg_hospital_demand_month | 2,646 |

## Data-quality issues by rule

| Source | Severity | Rule | Detail | Rows |
|---|---|---|---|---|
| iot_reading | warn | threshold_breach_flag_mismatch |  | 367 |
| warehouse_snapshot | warn | closing_exceeds_bin_capacity |  | 1,658 |

## Checks

| Check | Result | Detail |
|---|---|---|
| source_vs_raw[05_pharmacy_sales_data.csv] | PASS | reconciled with the source file on 2026-11-28 20:22 UTC; not re-read (VERIFY_FULL=1 re-checks) |
| source_vs_raw[05_pharmacy_sales_data_refresh1.csv] | PASS | reconciled with the source file on 2026-11-29 12:01 UTC; not re-read (VERIFY_FULL=1 re-checks) |
| source_vs_raw[05_pharmacy_sales_data_refresh2.csv] | PASS | reconciled with the source file on 2026-11-29 12:10 UTC; not re-read (VERIFY_FULL=1 re-checks) |
| source_vs_raw[06_hospital_demand_data.csv] | PASS | reconciled with the source file on 2026-11-28 20:23 UTC; not re-read (VERIFY_FULL=1 re-checks) |
| source_vs_raw[06_hospital_demand_data_refresh1.csv] | PASS | reconciled with the source file on 2026-11-29 12:01 UTC; not re-read (VERIFY_FULL=1 re-checks) |
| source_vs_raw[06_hospital_demand_data_refresh2.csv] | PASS | reconciled with the source file on 2026-11-29 12:10 UTC; not re-read (VERIFY_FULL=1 re-checks) |
| batch_accounting[1:medicine_master] | PASS | read=63 valid=63 rejected=0 warnings=0 |
| batch_accounting[2:pharmacy_sales] | PASS | read=500,000 valid=500,000 rejected=0 warnings=0 |
| batch_accounting[3:hospital_demand] | PASS | read=27,216 valid=27,216 rejected=0 warnings=0 |
| batch_accounting[4:pharmacy_sales] | PASS | read=48,600 valid=48,600 rejected=0 warnings=0 |
| batch_accounting[5:hospital_demand] | PASS | read=2,268 valid=2,268 rejected=0 warnings=0 |
| batch_accounting[6:medicine_master] | PASS | read=63 valid=63 rejected=0 warnings=0 |
| batch_accounting[7:pharmacy_sales] | PASS | read=48,600 valid=48,600 rejected=0 warnings=0 |
| batch_accounting[8:hospital_demand] | PASS | read=2,268 valid=2,268 rejected=0 warnings=0 |
| batch_accounting[9:production_batch] | PASS | read=561 valid=561 rejected=0 warnings=0 |
| batch_accounting[10:inbound_delivery] | PASS | read=999 valid=999 rejected=0 warnings=0 |
| batch_accounting[11:warehouse_snapshot] | PASS | read=112,184 valid=112,184 rejected=0 warnings=0 |
| batch_accounting[48:iot_reading] | PASS | read=293,425 valid=293,425 rejected=0 warnings=320 |
| batch_accounting[1800:production_batch] | PASS | read=46 valid=46 rejected=0 warnings=0 |
| batch_accounting[1801:inbound_delivery] | PASS | read=53 valid=53 rejected=0 warnings=0 |
| batch_accounting[1802:warehouse_snapshot] | PASS | read=9,221 valid=9,221 rejected=0 warnings=376 |
| batch_accounting[1807:production_batch] | PASS | read=46 valid=46 rejected=0 warnings=0 |
| batch_accounting[1808:inbound_delivery] | PASS | read=55 valid=55 rejected=0 warnings=0 |
| batch_accounting[1809:warehouse_snapshot] | PASS | read=8,227 valid=8,227 rejected=0 warnings=1,282 |
| batch_accounting[1836:iot_reading] | PASS | read=21,670 valid=21,670 rejected=0 warnings=19 |
| batch_accounting[1849:iot_reading] | PASS | read=21,574 valid=21,574 rejected=0 warnings=28 |
| staging_vs_mart[fact_sales] | PASS | staging rows=597,200 mart rows=597,200; mismatched measures=none |
| staging_vs_mart[fact_hospital_demand] | PASS | staging rows=31,752 mart rows=31,752; mismatched measures=none |
| fk[fact_sales.SalesDateKey] | PASS | unknown-member rows=0 dangling rows=0 |
| fk[fact_sales.MedicineKey] | PASS | unknown-member rows=0 dangling rows=0 |
| fk[fact_sales.PharmacyKey] | PASS | unknown-member rows=0 dangling rows=0 |
| fk[fact_sales.SalesContextKey] | PASS | unknown-member rows=0 dangling rows=0 |
| fk[fact_hospital_demand.DemandMonthKey] | PASS | unknown-member rows=0 dangling rows=0 |
| fk[fact_hospital_demand.MedicineKey] | PASS | unknown-member rows=0 dangling rows=0 |
| fk[fact_hospital_demand.HospitalKey] | PASS | unknown-member rows=0 dangling rows=0 |
| fk[fact_hospital_demand.DemandContextKey] | PASS | unknown-member rows=0 dangling rows=0 |
| fk[fact_sales.DeliveryDateKey] | PASS | dangling rows=0 |
| scd2[dim_medicine] | PASS | keys=63 versions=68 keys_without_one_current=0 non_contiguous_ranges=0 |
| scd2[dim_pharmacy] | PASS | keys=60 versions=60 keys_without_one_current=0 non_contiguous_ranges=0 |
| scd2[dim_hospital] | PASS | keys=12 versions=12 keys_without_one_current=0 non_contiguous_ranges=0 |
| grain[fact_hospital_demand hospital x medicine x month] | PASS | duplicate grain groups=0 |
| cross_fact_no_multiplication[q3] | PASS | q3 sales packs=710,162 vs fact=710,162; q3 net sales=7,058,939.20 vs fact=7,058,939.20; q3 hospital consumed=6,643,293 vs fact=6,643,293; q3 unfulfilled=3,482 vs fact=3,482. Naive raw join would report sales packs=8,521,944 (x12.0) and consumed=1,530,281,951 (x230.3). |
| aggregate[agg_sales_month] | PASS | agg=(710162, Decimal('7058939.20'), Decimal('1651391.11')) fact=(710162, Decimal('7058939.20'), Decimal('1651391.11')) |
| aggregate[agg_hospital_demand_month] | PASS | agg=(6643293, 3482, 230) fact=(6643293, 3482, 230) |

## Query results and timings

### q1_forecast_vs_consumption_by_class

14.2 ms · 2,058 rows

| YearMonth | TherapeuticClass | ForecastPacks | ConsumedPacks | VariancePacks | VariancePct | WapePct |
|---|---|---|---|---|---|---|
| 2023-01 | 5-HT3 antagonist | 1,980 | 1,959 | -21 | -1.06 | 3.32 |
| 2023-01 | ACE inhibitor | 3,465 | 3,645 | 180 | 5.19 | 6.53 |
| 2023-01 | Acetylcholinesterase inhibitor | 1,269 | 1,289 | 20 | 1.58 | 5.28 |
| 2023-01 | Analgesic and antipyretic | 2,692 | 2,854 | 162 | 6.02 | 9.74 |
| 2023-01 | Angiotensin II antagonist | 6,065 | 6,121 | 56 | 0.92 | 5.91 |
| 2023-01 | Antiepileptic | 4,915 | 5,280 | 365 | 7.43 | 9.87 |
| 2023-01 | Antigout agent | 4,349 | 4,381 | 32 | 0.74 | 6.85 |
| 2023-01 | Antipropulsive | 1,207 | 1,192 | -15 | -1.24 | 4.11 |
| 2023-01 | Antiviral | 1,628 | 1,633 | 5 | 0.31 | 5.70 |
| 2023-01 | Atypical antipsychotic | 4,292 | 4,446 | 154 | 3.59 | 8.32 |
| 2023-01 | Beta blocker | 3,698 | 3,738 | 40 | 1.08 | 5.19 |
| 2023-01 | Biguanide | 2,090 | 2,227 | 137 | 6.56 | 8.58 |

_2,058 rows total; first 12 shown._

### q1b_largest_forecast_variance_medicines

11.3 ms · 10 rows

| MedicineID | GenericName | TherapeuticClass | ForecastPacks | ConsumedPacks | VariancePacks | VariancePct | WapePct |
|---|---|---|---|---|---|---|---|
| MED062 | Colchicine | Antigout agent | 179,492 | 182,182 | 2,690 | 1.50 | 5.94 |
| MED014 | Bisoprolol | Beta blocker | 137,194 | 139,740 | 2,546 | 1.86 | 6.10 |
| MED061 | Pregabalin | Neuropathic pain agent | 169,179 | 171,719 | 2,540 | 1.50 | 5.83 |
| MED025 | Fluticasone Propionate | Inhaled corticosteroid | 144,115 | 146,622 | 2,507 | 1.74 | 6.14 |
| MED024 | Montelukast | Leukotriene receptor antagonist | 135,213 | 137,704 | 2,491 | 1.84 | 6.17 |
| MED059 | Celecoxib | Selective COX-2 inhibitor | 148,494 | 150,361 | 1,867 | 1.26 | 6.15 |
| MED031 | Doxycycline | Tetracycline antibiotic | 96,097 | 97,922 | 1,825 | 1.90 | 6.61 |
| MED055 | Paracetamol | Analgesic and antipyretic | 106,584 | 108,322 | 1,738 | 1.63 | 5.99 |
| MED060 | Tramadol | Opioid analgesic | 160,014 | 161,743 | 1,729 | 1.08 | 6.00 |
| MED057 | Diclofenac Sodium | NSAID | 127,368 | 129,024 | 1,656 | 1.30 | 5.93 |

### q2_unfulfilled_demand_hotspots

7.6 ms · 15 rows

| HospitalID | HospitalName | MedicineID | GenericName | UnfulfilledPacks | RequestedPacks | ReceivedPacks | RequestFillRatePct | UnfulfilledRatePct | StockoutDays | MonthsWithStockout | WorstMonthServiceLevelPct |
|---|---|---|---|---|---|---|---|---|---|---|---|
| HOSP009 | Pacific University Hospital | MED059 | Celecoxib | 530 | 24,816 | 22,398 | 90.26 | 2.14 | 22 | 10 | 71.54 |
| HOSP004 | New England Teaching Hospital | MED026 | Ipratropium Bromide | 295 | 16,142 | 14,697 | 91.05 | 1.83 | 18 | 5 | 70.94 |
| HOSP009 | Pacific University Hospital | MED057 | Diclofenac Sodium | 275 | 20,150 | 18,406 | 91.34 | 1.36 | 17 | 8 | 76.22 |
| HOSP009 | Pacific University Hospital | MED058 | Naproxen | 238 | 22,441 | 20,512 | 91.40 | 1.06 | 11 | 6 | 82.79 |
| HOSP008 | Gulf Coast Medical Center | MED060 | Tramadol | 206 | 20,363 | 18,514 | 90.92 | 1.01 | 8 | 5 | 71.82 |
| HOSP009 | Pacific University Hospital | MED051 | Risperidone | 187 | 13,545 | 12,366 | 91.30 | 1.38 | 14 | 5 | 79.47 |
| HOSP008 | Gulf Coast Medical Center | MED025 | Fluticasone Propionate | 165 | 18,405 | 16,528 | 89.80 | 0.90 | 9 | 4 | 75.61 |
| HOSP009 | Pacific University Hospital | MED063 | Allopurinol | 139 | 15,937 | 14,348 | 90.03 | 0.87 | 8 | 3 | 80.24 |
| HOSP009 | Pacific University Hospital | MED061 | Pregabalin | 121 | 27,531 | 25,505 | 92.64 | 0.44 | 6 | 2 | 83.39 |
| HOSP008 | Gulf Coast Medical Center | MED056 | Ibuprofen | 110 | 14,516 | 13,203 | 90.95 | 0.76 | 8 | 2 | 70.23 |
| HOSP009 | Pacific University Hospital | MED024 | Montelukast | 103 | 22,000 | 20,193 | 91.79 | 0.47 | 6 | 4 | 93.36 |
| HOSP001 | University Medical Center | MED034 | Levofloxacin | 102 | 13,705 | 12,522 | 91.37 | 0.74 | 3 | 2 | 75.77 |

_15 rows total; first 12 shown._

### q2b_unfulfilled_by_month

6.4 ms · 42 rows

| YearMonth | RequestedPacks | ReceivedPacks | RequestFillRatePct | UnfulfilledPacks | StockoutDays |
|---|---|---|---|---|---|
| 2023-01 | 188,672 | 174,906 | 92.70 | 0 | 0 |
| 2023-02 | 177,207 | 163,561 | 92.30 | 0 | 0 |
| 2023-03 | 156,039 | 145,028 | 92.94 | 0 | 0 |
| 2023-04 | 157,781 | 145,907 | 92.47 | 0 | 0 |
| 2023-05 | 153,497 | 143,197 | 93.29 | 0 | 0 |
| 2023-06 | 161,754 | 149,786 | 92.60 | 23 | 3 |
| 2023-07 | 173,108 | 160,476 | 92.70 | 28 | 1 |
| 2023-08 | 158,552 | 147,104 | 92.78 | 17 | 1 |
| 2023-09 | 147,738 | 136,788 | 92.59 | 47 | 3 |
| 2023-10 | 159,690 | 147,966 | 92.66 | 16 | 2 |
| 2023-11 | 185,008 | 171,522 | 92.71 | 16 | 1 |
| 2023-12 | 181,582 | 168,325 | 92.70 | 153 | 3 |

_42 rows total; first 12 shown._

### q3_sales_vs_hospital_by_medicine_month

31.0 ms · 2,646 rows

| YearMonth | MedicineID | GenericName | TherapeuticClass | SalesPacks | NetSalesUSD | HospitalForecastPacks | HospitalConsumedPacks | HospitalUnfulfilledPacks |
|---|---|---|---|---|---|---|---|---|
| 2023-01 | MED001 | Metformin | Biguanide | 0 | 0.00 | 2,090 | 2,227 | 0 |
| 2023-01 | MED002 | Gliclazide MR | Sulfonylurea | 0 | 0.00 | 2,250 | 2,323 | 0 |
| 2023-01 | MED003 | Sitagliptin | DPP-4 inhibitor | 0 | 0.00 | 2,494 | 2,487 | 0 |
| 2023-01 | MED004 | Empagliflozin | SGLT2 inhibitor | 1 | 18.22 | 2,639 | 2,709 | 0 |
| 2023-01 | MED005 | Dapagliflozin | SGLT2 inhibitor | 0 | 0.00 | 2,779 | 2,812 | 0 |
| 2023-01 | MED006 | Glimepiride | Sulfonylurea | 0 | 0.00 | 3,100 | 3,236 | 0 |
| 2023-01 | MED007 | Insulin Glargine | Long-acting insulin | 0 | 0.00 | 3,246 | 3,310 | 0 |
| 2023-01 | MED008 | Insulin Aspart | Rapid-acting insulin | 0 | 0.00 | 3,266 | 3,478 | 0 |
| 2023-01 | MED009 | Semaglutide | GLP-1 receptor agonist | 0 | 0.00 | 1,915 | 1,963 | 0 |
| 2023-01 | MED010 | Amlodipine | Calcium-channel blocker | 0 | 0.00 | 2,598 | 2,799 | 0 |
| 2023-01 | MED011 | Losartan | Angiotensin II antagonist | 0 | 0.00 | 2,835 | 2,890 | 0 |
| 2023-01 | MED012 | Valsartan | Angiotensin II antagonist | 0 | 0.00 | 3,230 | 3,231 | 0 |

_2,646 rows total; first 12 shown._

### q3b_rising_sales_with_unmet_hospital_demand

20.3 ms · 13 rows

| MedicineID | GenericName | TherapeuticClass | PriorPacks | RecentPacks | SalesGrowthPct | RecentUnfulfilledPacks | RecentStockoutDays |
|---|---|---|---|---|---|---|---|
| MED059 | Celecoxib | Selective COX-2 inhibitor | 1,568 | 2,149 | 37.05 | 182 | 9 |
| MED026 | Ipratropium Bromide | Short-acting antimuscarinic | 814 | 1,835 | 125.43 | 142 | 12 |
| MED061 | Pregabalin | Neuropathic pain agent | 1,091 | 1,566 | 43.54 | 121 | 6 |
| MED063 | Allopurinol | Uric-acid production inhibitor | 1,216 | 1,998 | 64.31 | 82 | 6 |
| MED024 | Montelukast | Leukotriene receptor antagonist | 564 | 577 | 2.30 | 79 | 4 |
| MED058 | Naproxen | NSAID | 966 | 3,448 | 256.94 | 68 | 5 |
| MED010 | Amlodipine | Calcium-channel blocker | 565 | 1,892 | 234.87 | 62 | 9 |
| MED031 | Doxycycline | Tetracycline antibiotic | 756 | 1,170 | 54.76 | 51 | 4 |
| MED027 | Acetylcysteine | Mucolytic | 790 | 1,592 | 101.52 | 41 | 6 |
| MED057 | Diclofenac Sodium | NSAID | 599 | 1,458 | 143.41 | 33 | 3 |
| MED037 | Omeprazole | Proton-pump inhibitor | 1,419 | 2,266 | 59.69 | 16 | 3 |
| MED060 | Tramadol | Opioid analgesic | 884 | 1,755 | 98.53 | 10 | 1 |

_13 rows total; first 12 shown._

### q4_channel_revenue_and_margin

16.5 ms · 12 rows

| SalesYear | ChannelGroup | Transactions | PacksSold | PacksReturned | NetSalesUSD | RevenueSharePct | GrossMarginUSD | GrossMarginRatePct |
|---|---|---|---|---|---|---|---|---|
| 2023 | Retail pharmacy | 95,085 | 113,321 | 1,097 | 1,103,996.63 | 59.88 | 258,040.33 | 23.37 |
| 2023 | Hospital pharmacy | 33,315 | 39,645 | 399 | 430,290.33 | 23.34 | 100,682.43 | 23.40 |
| 2023 | E-commerce | 26,600 | 31,666 | 326 | 309,241.61 | 16.77 | 72,247.01 | 23.36 |
| 2024 | Retail pharmacy | 100,368 | 119,470 | 1,211 | 1,173,484.41 | 59.78 | 274,581.61 | 23.40 |
| 2024 | Hospital pharmacy | 36,489 | 43,343 | 392 | 461,508.11 | 23.51 | 107,902.81 | 23.38 |
| 2024 | E-commerce | 28,143 | 33,508 | 346 | 328,005.61 | 16.71 | 76,604.81 | 23.35 |
| 2025 | Retail pharmacy | 109,595 | 130,188 | 1,358 | 1,311,714.78 | 60.60 | 306,800.98 | 23.39 |
| 2025 | Hospital pharmacy | 39,388 | 46,783 | 502 | 479,127.92 | 22.14 | 112,149.42 | 23.41 |
| 2025 | E-commerce | 31,017 | 36,850 | 341 | 373,689.36 | 17.26 | 87,461.06 | 23.40 |
| 2026 | Retail pharmacy | 61,323 | 72,633 | 799 | 695,947.32 | 63.97 | 163,042.13 | 23.43 |
| 2026 | E-commerce | 17,364 | 20,717 | 182 | 200,182.67 | 18.40 | 46,916.84 | 23.44 |
| 2026 | Hospital pharmacy | 18,513 | 22,038 | 251 | 191,750.45 | 17.63 | 44,961.68 | 23.45 |

### q5_fast_slow_movers

20.3 ms · 20 rows

| Mover | MedicineID | GenericName | TherapeuticClass | DiseaseCategory | ColdChainFlag | PacksLast12M | NetSalesLast12M | FastRank | SlowRank | RankInClass |
|---|---|---|---|---|---|---|---|---|---|---|
| Fast | MED029 | Azithromycin | Macrolide antibiotic | Infectious Disease | N | 5,778 | 31,663.47 | 1 | 63 | 1 |
| Fast | MED049 | Duloxetine | SNRI antidepressant | Neurological and Mental Health Conditions | N | 5,755 | 51,085.31 | 2 | 62 | 1 |
| Fast | MED044 | Mesalazine | Intestinal anti-inflammatory | Gastrointestinal Disease | N | 5,701 | 178,789.91 | 3 | 61 | 1 |
| Fast | MED028 | Amoxicillin | Penicillin antibiotic | Infectious Disease | N | 5,367 | 31,547.63 | 4 | 60 | 1 |
| Fast | MED014 | Bisoprolol | Beta blocker | Cardiovascular Disease | N | 4,961 | 22,673.81 | 5 | 59 | 1 |
| Fast | MED053 | Levetiracetam | Antiepileptic | Neurological and Mental Health Conditions | N | 4,793 | 50,926.84 | 6 | 58 | 1 |
| Fast | MED047 | Fluoxetine | SSRI antidepressant | Neurological and Mental Health Conditions | N | 4,435 | 21,405.42 | 7 | 57 | 1 |
| Fast | MED058 | Naproxen | NSAID | Pain and Inflammatory Conditions | N | 4,414 | 17,850.31 | 8 | 56 | 1 |
| Fast | MED004 | Empagliflozin | SGLT2 inhibitor | Diabetes Mellitus | N | 3,886 | 70,134.20 | 9 | 55 | 1 |
| Fast | MED013 | Lisinopril | ACE inhibitor | Cardiovascular Disease | N | 3,784 | 12,834.47 | 10 | 54 | 1 |
| Slow | MED009 | Semaglutide | GLP-1 receptor agonist | Diabetes Mellitus | Y | 936 | 112,632.06 | 63 | 1 | 1 |
| Slow | MED024 | Montelukast | Leukotriene receptor antagonist | Respiratory Disease | N | 1,141 | 8,646.84 | 62 | 2 | 1 |

_20 rows total; first 12 shown._
