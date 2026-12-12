# Data Validation and Templates (pandas)

## What I did
I built a reusable template that checks and cleans any CSV file against a
schema, instead of cleaning one file by hand. The schema (`schema.json`) says
what each column should look like: its type, whether it is required, allowed
values, a minimum and maximum, and an email pattern. The script
(`validate_clean.py`) then does what the lesson covers, but in a safe order.
It finds missing values with `isna`, fixes types with `to_datetime` and
`to_numeric`, cleans text with `strip` and `title`, removes exact duplicates
with `drop_duplicates`, and fills optional gaps with a default. The important
difference is that rows I cannot safely fix are not deleted. They go to
`rejected_orders.csv` with their original values and the reason, so a person
can review them. Every run checks that rows in = clean + rejected + duplicates
dropped, so no row can disappear without being counted.

## Files
- `schema.json`            - the rules for the orders file (copy and edit it for another dataset)
- `validate_clean.py`      - the template: run it from the command line or import it
- `make_data.py`           - creates a messy sample file with a known number of planted problems
- `tests.py`               - 27 tests, including unusual inputs
- `data/`                  - `orders_raw.csv` (synthetic) and `planted_truth.json`
- `output/`                - clean file, rejected file with reasons, and a validation report
- `charts/`, `screenshots/`

## How to run
    pip install pandas matplotlib
    python make_data.py
    python validate_clean.py --input data/orders_raw.csv --schema schema.json --out output --charts charts
    python tests.py

To use it on another dataset, write a new schema file and point `--schema` at it.

## What happened with the sample data (synthetic)
- 500 rows went in. 364 are clean, 124 were rejected with a reason, and 12 exact duplicates were dropped.
- Fixes applied automatically: 60 text cells tidied, 12 amounts with thousands commas (like 1,200.50), 10 dates in a second format, and 18 missing cities set to "Unknown".
- I planted every problem on purpose, so I know the right answer. The template found all 13 kinds of problem with exactly the planted counts.

## What I learned
- Cleaning is not the same as deleting. Rows with a bad value go to a rejected
  file with a reason, and the row counts have to add up, so nothing is lost
  silently.
- Do not guess. A date like 03/04/2026 could be 3 April or 4 March, so my
  template rejects it unless the schema lists that format. The same goes for
  "N/A" in an amount column.
- Order matters. Tidy the text first (spaces and case), and only then look for
  duplicates, or " paid" and "Paid" look like different rows.
- Missing and wrong are different problems. My first version reported "N/A" as
  both "not a number" and "missing". Checking the results against the
  problems I had planted caught it, and I fixed it by counting only cells that
  were blank in the original file as missing.
- Tests on strange inputs find real bugs. An empty file, a file with columns
  in a different order, and a header with extra spaces all behave properly now.
  The spaces test showed I had put the header cleanup in the file loader
  instead of the validator, so I moved it.
- Rows with the same ID but different values are held back for review. I
  cannot know which one is right, so I should not pick one.
- A template is worth more than a one-off script. The same code ran on a
  completely different dataset (people and countries) by changing only the schema.
- Reading everything as text first (`dtype=str`) stops pandas from quietly
  turning values like "N/A" into missing values or numbers before I can check them.
