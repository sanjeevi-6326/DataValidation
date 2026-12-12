# Validation report: orders

| Step | Rows |
|---|---:|
| Rows in | 500 |
| Exact duplicates dropped | 12 |
| Rejected (see `rejected_orders.csv`) | 124 |
| **Clean rows kept** | **364** |

Check: 500 = 364 + 124 + 12. No rows were lost.

## Why rows were rejected (one row can break more than one rule)

| Rule | Rows |
|---|---:|
| `bad_date:order_date` | 11 |
| `bad_pattern:customer_email` | 9 |
| `duplicate_key:order_id` | 16 |
| `missing_required:amount` | 15 |
| `missing_required:customer_email` | 10 |
| `missing_required:order_date` | 5 |
| `missing_required:order_id` | 4 |
| `not_a_number:amount` | 14 |
| `not_allowed:status` | 13 |
| `out_of_range:amount` | 11 |
| `out_of_range:order_date` | 7 |
| `out_of_range:quantity` | 9 |

## Fixes applied automatically

| Fix | Count |
|---|---:|
| dates converted from a second format | 10 |
| optional values filled with default | 18 |
| text cells tidied (spaces or case) | 60 |
| thousands separators removed | 12 |
