"""Tests with normal and unusual inputs. Run:  python tests.py"""
import io, json, tempfile
from pathlib import Path
import pandas as pd
from validate_clean import SchemaError, load_schema, read_csv_as_text, validate_frame, write_outputs

results = []
def check(name, ok):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name)

def run_text(csv_text, schema):
    return validate_frame(pd.read_csv(io.StringIO(csv_text), dtype=str, keep_default_na=False), schema)

orders = load_schema("schema.json")

# ---- 1. the real file against the planted truth ----
truth = json.load(open("data/planted_truth.json"))
res = validate_frame(read_csv_as_text("data/orders_raw.csv"), orders)
rules = {k: v for k, v in truth.items() if not k.startswith("fix:") and k not in ("rows_in", "dropped_duplicates")}
check("every rule count equals the number of planted problems", all(res.rule_counts.get(k, 0) == v for k, v in rules.items()))
check("no rule fired that was not planted", set(res.rule_counts) == set(rules))
check("exact duplicates dropped = 12", res.dropped_duplicates == truth["dropped_duplicates"])
check("rows add up: in = clean + rejected + duplicates", res.rows_in == len(res.clean) + len(res.rejected) + res.dropped_duplicates)
check("fixes counted: 60 text, 12 thousands, 10 date formats, 18 defaults",
      (res.fixes["text cells tidied (spaces or case)"], res.fixes["thousands separators removed"],
       res.fixes["dates converted from a second format"], res.fixes["optional values filled with default"]) == (60, 12, 10, 18))
c = res.clean
check("clean amounts are numbers, quantities are whole numbers", pd.api.types.is_float_dtype(c.amount) and str(c.quantity.dtype) == "Int64")
check("clean dates are real dates inside 2026", pd.api.types.is_datetime64_any_dtype(c.order_date) and c.order_date.between("2026-01-01", "2026-12-31").all())
check("no missing values left in required columns", c[["order_id", "customer_email", "order_date", "quantity", "amount", "status"]].notna().all().all())
check("status values are only Paid, Pending or Refunded", set(c.status) <= {"Paid", "Pending", "Refunded"})
check("order_id is unique in the clean data", c.order_id.is_unique)
check("every rejected row has a reason and a row number", (res.rejected.reasons != "").all() and res.rejected.row_in_file.notna().all())

# ---- 2. idempotency: cleaning clean data changes nothing ----
with tempfile.TemporaryDirectory() as d:
    write_outputs(res, Path(d), orders)
    again = validate_frame(read_csv_as_text(Path(d) / "clean_orders.csv"), orders)
    check("re-running on clean output rejects and drops nothing", len(again.rejected) == 0 and again.dropped_duplicates == 0)
    check("re-running on clean output changes nothing", len(again.clean) == len(res.clean) and sum(again.fixes.values()) == 0)

# ---- 3. unusual inputs ----
header = "order_id,customer_name,customer_email,order_date,quantity,amount,status,city\n"
empty = run_text(header, orders)
check("header-only file: no crash, zero rows", empty.rows_in == 0 and len(empty.clean) == 0)
try:
    run_text("order_id,amount\n1,5\n", orders); check("missing columns raise a clear error", False)
except SchemaError as e:
    check("missing columns raise a clear error that names them", "customer_email" in str(e))
allbad = run_text(header + "x,,bad,nope,0,-5,Lost,\n" * 3, orders)
check("a file where every row is bad: all rejected, none lost", len(allbad.rejected) + allbad.dropped_duplicates == 3 and len(allbad.clean) == 0)
reordered = "status,amount,order_id,customer_email,order_date,quantity,customer_name,city\nPaid,10,7,a@b.com,2026-02-01,1,Ann,Pune\n"
check("columns in a different order still work", len(run_text(reordered, orders).clean) == 1)
extra = header.strip() + ",notes\n5,Ann,a@b.com,2026-02-01,1,10,Paid,Pune,keep me\n"
check("extra columns do not break the run", len(run_text(extra, orders).clean) == 1)
spaced = " order_id , customer_name,customer_email,order_date,quantity,amount,status,city\n"
check("spaces around header names are tolerated", len(run_text(spaced + "9,Ann,A@B.com,2026-02-01,1,10,paid,Pune\n", orders).clean) == 1)
r = run_text(header + "9,ann lee,A@B.COM,2026-02-01,2,\"1,200.50\",paid ,pune\n", orders)
check("email lowercased, name and status title-cased, 1,200.50 read as 1200.5",
      r.clean.iloc[0].customer_email == "a@b.com" and r.clean.iloc[0].customer_name == "Ann Lee" and r.clean.iloc[0].amount == 1200.5 and r.clean.iloc[0].status == "Paid")
check("ambiguous date 03/04/2026 is rejected, not guessed", "bad_date:order_date" in run_text(header + "1,A,a@b.com,03/04/2026,1,5,Paid,Pune\n", orders).rejected.reasons.iloc[0])
check("a quantity like 2.5 is rejected as not whole", "not_whole_number:quantity" in run_text(header + "1,A,a@b.com,2026-02-01,2.5,5,Paid,Pune\n", orders).rejected.reasons.iloc[0])
check("unicode names are kept", run_text(header + "1,Zoë Müller,a@b.com,2026-02-01,1,5,Paid,Pune\n", orders).clean.iloc[0].customer_name == "Zoë Müller")
two = run_text(header + "1,A,a@b.com,2026-02-01,1,5,Paid,Pune\n1,A,a@b.com,2026-02-01,1,5,Paid,Pune\n", orders)
check("two identical rows: one kept, one dropped as duplicate", len(two.clean) == 1 and two.dropped_duplicates == 1)
conf = run_text(header + "1,A,a@b.com,2026-02-01,1,5,Paid,Pune\n1,A,a@b.com,2026-02-01,1,9,Paid,Pune\n", orders)
check("same ID with different values: both held back for review", len(conf.rejected) == 2 and len(conf.clean) == 0)
blank_ids = run_text(header + ",A,a@b.com,2026-02-01,1,5,Paid,Pune\n,B,b@b.com,2026-02-02,1,6,Paid,Pune\n", orders)
check("two blank IDs are 'missing', not 'duplicate key'", set(blank_ids.rule_counts) == {"missing_required:order_id"})

# ---- 4. the template works on a different dataset with a different schema ----
people = {"name": "people", "key": ["id"], "columns": {
    "id": {"type": "int", "required": True, "min": 1},
    "age": {"type": "int", "required": True, "min": 0, "max": 120},
    "country": {"type": "text", "required": True, "case": "upper", "allowed": ["IN", "US", "UK"]},
    "joined": {"type": "date", "required": False, "formats": ["%Y-%m-%d"]}}}
p = run_text("id,age,country,joined\n1,30,in,2026-01-01\n2,200,us,\n3,41,fr,2026-02-02\n4,25,uk,not a date\n", people)
check("a second dataset and schema work with no code changes",
      len(p.clean) == 1 and set(p.rule_counts) == {"out_of_range:age", "not_allowed:country", "bad_date:joined"})

print(f"\n{sum(results)} of {len(results)} tests passed")
raise SystemExit(0 if all(results) else 1)
