"""Creates a messy sample orders file with a KNOWN number of planted problems (synthetic, fixed seed).
The planted counts are saved to data/planted_truth.json so the validator can be checked against them."""
import json
import numpy as np
import pandas as pd

rng = np.random.default_rng(15)
N = 480
first = ["Asha", "Ravi", "Meena", "John", "Priya", "Kumar", "Sana", "Arjun", "Divya", "Imran"]
last = ["Rao", "Nair", "Iyer", "Khan", "Das", "Mehta", "Reddy", "Singh"]
cities = ["Chennai", "Bengaluru", "Mumbai", "Delhi", "Pune"]
dates = pd.to_datetime("2026-01-01") + pd.to_timedelta(rng.integers(0, 365, N), unit="D")
names = [f"{rng.choice(first)} {rng.choice(last)}" for _ in range(N)]
df = pd.DataFrame({
    "order_id": [str(1001 + i) for i in range(N)],
    "customer_name": names,
    "customer_email": [f"{n.lower().replace(' ', '.')}{i}@example.com" for i, n in enumerate(names)],
    "order_date": [d.strftime("%Y-%m-%d") for d in dates],
    "quantity": [str(int(q)) for q in rng.integers(1, 8, N)],
    "amount": [f"{a:.2f}" for a in np.round(rng.lognormal(7, 0.6, N), 2)],
    "status": rng.choice(["Paid", "Pending", "Refunded"], N, p=[.7, .2, .1]),
    "city": rng.choice(cities, N),
})

def put(r, col, value):
    df.at[r, col] = value


pool = list(rng.permutation(N))           # each problem gets its own rows, so every count is exact
def take(k): return [pool.pop() for _ in range(k)]
truth = {}

def plant(rule, k, fn):
    rows = take(k)
    for r in rows: fn(r)
    truth[rule] = k

# --- problems that must be rejected ---
plant("missing_required:order_id", 4, lambda r: put(r, "order_id", ""))
plant("missing_required:amount", 15, lambda r: put(r, "amount", ""))
plant("missing_required:customer_email", 10, lambda r: put(r, "customer_email", ""))
plant("missing_required:order_date", 5, lambda r: put(r, "order_date", ""))
bad_dates = ["31/02/2026", "tomorrow", "2026-13-01", "13-13-2026", "March 5th"]
plant("bad_date:order_date", 11, lambda r: put(r, "order_date", bad_dates[r % len(bad_dates)]))
plant("out_of_range:order_date", 7, lambda r: put(r, "order_date", ["2025-12-30", "2027-01-05"][r % 2]))
bad_mail = ["john@@example.com", "no-at-sign.com", "name@nodot", "two words@x.com", "@x.com"]
plant("bad_pattern:customer_email", 9, lambda r: put(r, "customer_email", bad_mail[r % len(bad_mail)]))
plant("not_a_number:amount", 14, lambda r: put(r, "amount", ["N/A", "twelve", "TBD"][r % 3]))
rows_neg = take(6); [put(r, "amount", "-250.00") for r in rows_neg]
rows_big = take(5); [put(r, "amount", "9999999") for r in rows_big]
truth["out_of_range:amount"] = 11
plant("out_of_range:quantity", 9, lambda r: put(r, "quantity", ["0", "500"][r % 2]))
plant("not_allowed:status", 13, lambda r: put(r, "status", ["Shipped", "Cancelled"][r % 2]))

# --- problems that are safe to fix (these rows are kept) ---
plant("fix:whitespace_names", 40, lambda r: put(r, "customer_name", "  " + df.at[r, "customer_name"].upper() + " "))
plant("fix:status_case_or_spaces", 20, lambda r: put(r, "status", [" paid", "PENDING ", "refunded"][r % 3]))
def thousands(r): df.at[r, "amount"] = "{:,.2f}".format(max(float(df.at[r, "amount"]), 1500.0))
plant("fix:thousands_separator", 12, thousands)
plant("fix:second_date_format", 10, lambda r: put(r, "order_date", pd.Timestamp(df.at[r, "order_date"]).strftime("%d-%b-%Y")))
plant("fix:optional_city_missing", 18, lambda r: put(r, "city", ""))

# --- duplicates ---
clean_pool = take(20)
exact = df.loc[clean_pool[:12]].copy(); truth["dropped_duplicates"] = 12
conflict_src = df.loc[clean_pool[12:]].copy()
conflict = conflict_src.copy(); conflict["amount"] = (conflict["amount"].astype(float) + 100).map("{:.2f}".format)
truth["duplicate_key:order_id"] = 16          # the 8 originals and their 8 conflicting copies
out = pd.concat([df, exact, conflict], ignore_index=True).sample(frac=1, random_state=3).reset_index(drop=True)
out.to_csv("data/orders_raw.csv", index=False)
truth["rows_in"] = len(out)
json.dump(truth, open("data/planted_truth.json", "w"), indent=2)
print(f"{len(out)} rows written to data/orders_raw.csv; planted problems saved to data/planted_truth.json")
