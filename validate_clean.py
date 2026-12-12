"""Reusable data validation and cleaning template.

Point it at any CSV and a schema file. It cleans what is safe to fix, drops exact duplicates,
and moves rows that break a rule into a rejected file with the reason, so nothing disappears silently.

    python validate_clean.py --input data/orders_raw.csv --schema schema.json --out output
"""
import argparse
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd


class SchemaError(Exception):
    """The file or the schema cannot be used (for example a required column is missing)."""


@dataclass
class Result:
    clean: pd.DataFrame
    rejected: pd.DataFrame
    rows_in: int
    dropped_duplicates: int
    rule_counts: Counter = field(default_factory=Counter)
    fixes: Counter = field(default_factory=Counter)


def load_schema(path) -> dict:
    schema = json.loads(Path(path).read_text())
    for name, spec in schema["columns"].items():
        if spec.get("type") not in ("int", "float", "text", "date"):
            raise SchemaError(f"Column '{name}' has unknown type {spec.get('type')!r}")
    return schema


def read_csv_as_text(path) -> pd.DataFrame:
    """Read everything as text so nothing is guessed. 'N/A' stays 'N/A' and is judged by the rules."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    df.columns = [c.strip() for c in df.columns]
    return df


def _apply_case(s: pd.Series, how) -> pd.Series:
    return {"title": s.str.title, "lower": s.str.lower, "upper": s.str.upper}[how]() if how else s


def validate_frame(raw: pd.DataFrame, schema: dict) -> Result:
    cols = schema["columns"]
    raw = raw.copy()
    raw.columns = [str(c).strip() for c in raw.columns]      # tolerate spaces around header names
    missing_cols = [c for c in cols if c not in raw.columns]
    if missing_cols:
        raise SchemaError(f"Required column(s) missing from the file: {missing_cols}")

    df = raw.copy()
    df["_row"] = range(2, len(df) + 2)                    # row number in the original file (header is row 1)
    reasons = {i: [] for i in df.index}
    fixes: Counter = Counter()
    blank = {}                                            # which cells were empty in the original file

    def flag(mask: pd.Series, label: str):
        for i in mask[mask.fillna(False)].index:
            reasons[i].append(label)

    # ---- 1. text columns: trim, blank -> missing, fix case ----
    for name, spec in cols.items():
        s = df[name].astype("string").str.strip()
        s = s.mask(s == "", pd.NA)
        blank[name] = s.isna()
        if spec["type"] == "text":
            cleaned = _apply_case(s, spec.get("case"))
            fixes["text cells tidied (spaces or case)"] += int(((df[name].astype("string") != cleaned) & cleaned.notna()).sum())
            s = cleaned
        df[name] = s

    # ---- 2. fix types (never guess: values that cannot be converted are flagged, not repaired) ----
    for name, spec in cols.items():
        s = df[name]
        t = spec["type"]
        if t in ("int", "float"):
            thousands = s.str.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?").fillna(False).astype(bool)
            fixes["thousands separators removed"] += int(thousands.sum())
            s2 = s.where(~thousands, s.str.replace(",", "", regex=False))
            num = pd.to_numeric(s2.astype("object"), errors="coerce")
            flag(s.notna() & num.isna(), f"not_a_number:{name}")
            if t == "int":
                frac = num.notna() & (num % 1 != 0)
                flag(frac, f"not_whole_number:{name}")
                num = num.where(~frac)
            df[name] = num
        elif t == "date":
            parsed = pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns]")
            for k, fmt in enumerate(spec.get("formats", ["%Y-%m-%d"])):
                attempt = pd.to_datetime(s.astype("object"), format=fmt, errors="coerce")
                new = parsed.isna() & attempt.notna()
                if k > 0:
                    fixes["dates converted from a second format"] += int(new.sum())
                parsed = parsed.where(~new, attempt)
            flag(s.notna() & parsed.isna(), f"bad_date:{name}")
            df[name] = parsed

    # ---- 3. optional columns: fill defaults ----
    for name, spec in cols.items():
        if not spec.get("required") and "default" in spec:
            na = df[name].isna()
            fixes["optional values filled with default"] += int(na.sum())
            df[name] = df[name].fillna(spec["default"])

    # ---- 4. exact duplicates (after cleaning) are dropped, keeping the first ----
    schema_cols = list(cols)
    dup = df.duplicated(subset=schema_cols, keep="first")
    dropped = int(dup.sum())
    df = df[~dup].copy()

    # ---- 5. rules ----
    for name, spec in cols.items():
        s = df[name]
        if spec.get("required"):
            flag(blank[name].reindex(df.index), f"missing_required:{name}")
        if "min" in spec or "max" in spec:
            lo = pd.Timestamp(spec["min"]) if spec["type"] == "date" and "min" in spec else spec.get("min")
            hi = pd.Timestamp(spec["max"]) if spec["type"] == "date" and "max" in spec else spec.get("max")
            bad = pd.Series(False, index=df.index)
            if lo is not None: bad |= s.notna() & (s < lo)
            if hi is not None: bad |= s.notna() & (s > hi)
            flag(bad, f"out_of_range:{name}")
        if "allowed" in spec:
            flag(s.notna() & ~s.isin(spec["allowed"]), f"not_allowed:{name}")
        if "pattern" in spec:
            flag(s.notna() & ~s.astype("string").str.fullmatch(spec["pattern"]).fillna(False).astype(bool), f"bad_pattern:{name}")
    if schema.get("key"):
        keys = df[schema["key"]]
        has_key = keys.notna().all(axis=1)
        conflict = has_key & keys.duplicated(keep=False)
        flag(conflict, "duplicate_key:" + "+".join(schema["key"]))

    # ---- 6. split ----
    reason_text = pd.Series({i: ";".join(r) for i, r in reasons.items() if i in df.index})
    bad_rows = reason_text.reindex(df.index).fillna("") != ""
    rejected = raw.loc[df.index[bad_rows]].copy()
    rejected.insert(0, "row_in_file", df.loc[bad_rows, "_row"])
    rejected["reasons"] = reason_text[bad_rows]
    clean = df[~bad_rows].drop(columns="_row").reset_index(drop=True)
    for name, spec in cols.items():
        if spec["type"] == "int":
            clean[name] = clean[name].astype("Int64")
    counts = Counter(lbl for i in df.index[bad_rows] for lbl in reasons[i])

    if len(raw) != len(clean) + len(rejected) + dropped:
        raise AssertionError("Row counts do not add up: some rows were lost")
    return Result(clean, rejected.reset_index(drop=True), len(raw), dropped, counts, fixes)


def write_outputs(res: Result, out: Path, schema: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    name = schema.get("name", "data")
    clean = res.clean.copy()
    for c, spec in schema["columns"].items():
        if spec["type"] == "date":
            clean[c] = clean[c].dt.strftime("%Y-%m-%d")
    clean.to_csv(out / f"clean_{name}.csv", index=False)
    res.rejected.to_csv(out / f"rejected_{name}.csv", index=False)
    lines = [f"# Validation report: {name}", "",
             "| Step | Rows |", "|---|---:|",
             f"| Rows in | {res.rows_in} |",
             f"| Exact duplicates dropped | {res.dropped_duplicates} |",
             f"| Rejected (see `rejected_{name}.csv`) | {len(res.rejected)} |",
             f"| **Clean rows kept** | **{len(res.clean)}** |", "",
             f"Check: {res.rows_in} = {len(res.clean)} + {len(res.rejected)} + {res.dropped_duplicates}. No rows were lost.", "",
             "## Why rows were rejected (one row can break more than one rule)", "", "| Rule | Rows |", "|---|---:|"]
    lines += [f"| `{k}` | {v} |" for k, v in sorted(res.rule_counts.items())] or ["| none | 0 |"]
    lines += ["", "## Fixes applied automatically", "", "| Fix | Count |", "|---|---:|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(res.fixes.items())]
    (out / f"validation_report_{name}.md").write_text("\n".join(lines) + "\n")


def make_charts(res: Result, charts: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    charts.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "font.size": 11, "axes.titleweight": "bold"})
    items = sorted(res.rule_counts.items(), key=lambda kv: kv[1])
    fig, ax = plt.subplots(figsize=(7.5, 5))
    bars = ax.barh([k for k, _ in items], [v for _, v in items], color="#2563eb")
    ax.bar_label(bars, padding=3); ax.set_xlabel("Rows"); ax.set_title("Why rows were rejected")
    fig.tight_layout(); fig.savefig(charts / "1_issues_by_rule.png", dpi=130); plt.close(fig)
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    parts = [("Clean", len(res.clean), "#10b981"), ("Rejected", len(res.rejected), "#dc2626"), ("Duplicates dropped", res.dropped_duplicates, "#94a3b8")]
    bars = ax.bar([p[0] for p in parts], [p[1] for p in parts], color=[p[2] for p in parts])
    ax.bar_label(bars, padding=3); ax.set_ylabel("Rows"); ax.set_title(f"Where the {res.rows_in} rows went")
    fig.tight_layout(); fig.savefig(charts / "2_where_rows_went.png", dpi=130); plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True); ap.add_argument("--schema", required=True)
    ap.add_argument("--out", default="output"); ap.add_argument("--charts", default=None, help="folder for charts (optional)")
    a = ap.parse_args()
    schema = load_schema(a.schema)
    try:
        res = validate_frame(read_csv_as_text(a.input), schema)
    except SchemaError as e:
        raise SystemExit(f"Cannot validate: {e}")
    write_outputs(res, Path(a.out), schema)
    if a.charts: make_charts(res, Path(a.charts))
    print(f"Rows in: {res.rows_in}   Duplicates dropped: {res.dropped_duplicates}   Rejected: {len(res.rejected)}   Clean: {len(res.clean)}")
    print(f"Check: {res.rows_in} = {len(res.clean)} + {len(res.rejected)} + {res.dropped_duplicates}")
    print("\nRejected, by rule:")
    for k, v in sorted(res.rule_counts.items()): print(f"  {k:<32}{v:>4}")
    print("\nFixes applied:")
    for k, v in sorted(res.fixes.items()): print(f"  {k:<40}{v:>4}")
    print(f"\nWrote {a.out}/clean_{schema.get('name','data')}.csv, rejected_{schema.get('name','data')}.csv and the report")


if __name__ == "__main__":
    main()
