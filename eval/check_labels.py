#!/usr/bin/env python
"""Validate eval/questions_dev.jsonl and eval/questions_test.jsonl against the database.

Usage: .venv/bin/python eval/check_labels.py [--show]
Connects as agentops_reader with DB_HOST, DB_PORT, DB_NAME and DB_READER_PASSWORD
from the environment, falling back to the project's .env file. Runs SELECTs only.
--show also prints every question with its gold SQL and result (this reveals the
test set, so do not use it while developing the system).
"""
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

import psycopg

HERE = Path(__file__).resolve().parent
TABLES = {
    "business_licenses", "dob_permits", "film_permits", "high_schools", "hpd_violations",
    "motor_vehicle_collisions", "nypd_complaints", "property_sales", "restaurant_inspections",
    "service_requests_311", "street_trees", "subway_ridership",
}
# category: (dev, test)
EXPECTED = {
    "aggregate": (12, 23), "value": (8, 17), "group": (8, 17), "date": (7, 13),
    "ratio": (5, 10), "join": (3, 7), "multi": (4, 8), "refuse": (3, 5),
}
FIELDS = {"id": str, "category": str, "tables": list, "question": str, "gold_sql": list,
          "ordered": bool, "expected": str, "note": str}
MAX_ROWS = 200


def setting(name, default=None):
    if os.environ.get(name):
        return os.environ[name]
    env = HERE.parent / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == name:
                return value.strip().strip("'\"")
    if default is None:
        sys.exit(f"{name} is not set (environment or .env)")
    return default


def limited_selects(sql):
    """Yield (select_text, order_expression, n) for each SELECT that has a LIMIT, at any depth."""
    for m in re.finditer(r"\bLIMIT\s+(\d+)", sql, re.I):
        depth, start = 0, 0
        for i in range(m.start() - 1, -1, -1):
            if sql[i] == ")":
                depth += 1
            elif sql[i] == "(":
                if depth == 0:
                    start = i + 1
                    break
                depth -= 1
        body = sql[start:m.start()]
        order = list(re.finditer(r"\bORDER\s+BY\s+(.+?)(?:\s+(?:ASC|DESC))?\s*$", body, re.I | re.S))
        yield body, order[-1].group(1) if order else None, int(m.group(1))


def sort_keys(cur, body, key):
    """All sort-key values of the select, in its own order, without the LIMIT."""
    cur.execute(re.sub(r"^\s*SELECT\b", f"SELECT ({key}) AS sort_key,", body, count=1, flags=re.I))
    return [row[0] for row in cur.fetchall()]


def check_query(cur, sql, ordered):
    problems = []
    if not re.match(r"\s*(SELECT|WITH)\b", sql, re.I) or ";" in sql:
        return ["not a single SELECT"], None
    try:
        cur.execute(sql)
        rows = cur.fetchall()
    except psycopg.Error as e:
        return [f"SQL error: {str(e).splitlines()[0]}"], None
    if not rows:
        problems.append("empty result")
    if len(rows) > MAX_ROWS:
        problems.append(f"{len(rows)} rows")
    if any(v is None for row in rows for v in row):
        problems.append("NULL in result")
    limits = list(limited_selects(sql))
    if ordered and not re.search(r"\bORDER\s+BY\b", sql, re.I):
        problems.append("ordered is true but there is no ORDER BY")
    for body, key, n in limits:
        if key is None:
            problems.append("LIMIT without ORDER BY")
            continue
        try:
            keys = sort_keys(cur, body, key)
        except psycopg.Error as e:
            problems.append(f"tie check failed: {str(e).splitlines()[0]}")
            continue
        if len(keys) > n and keys[n - 1] == keys[n]:
            problems.append(f"tie at LIMIT {n}")
        if ordered and len(set(keys[:n])) < len(keys[:n]):
            problems.append("tie inside an ordered result")
    return problems, rows


def main():
    show = "--show" in sys.argv[1:]
    errors, seen, covered, queries = [], {}, {}, 0
    conn = psycopg.connect(
        host=setting("DB_HOST", "localhost"), port=setting("DB_PORT", "5432"),
        dbname=setting("DB_NAME", "agentops"), user="agentops_reader",
        password=setting("DB_READER_PASSWORD"), autocommit=True,
        options="-c search_path=nyc -c default_transaction_read_only=on -c statement_timeout=20000",
    )
    with conn, conn.cursor() as cur:
        for col, split in enumerate(("dev", "test")):
            counts, covered[split] = Counter(), set()
            lines = (HERE / f"questions_{split}.jsonl").read_text().splitlines()
            for number, line in enumerate(lines, 1):
                where = f"{split}:{number}"
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as e:
                    errors.append(f"{where}: bad JSON: {e}")
                    continue
                bad = [k for k, t in FIELDS.items() if not isinstance(item.get(k), t)]
                if bad or set(item) != set(FIELDS):
                    errors.append(f"{where}: missing, extra or mistyped fields {bad}")
                    continue
                if item["id"] != f"{split[0]}{number:03d}":
                    errors.append(f"{where}: unexpected id {item['id']}")
                counts[item["category"]] += 1
                text = re.sub(r"\W+", " ", item["question"].lower()).strip()
                if text in seen:
                    errors.append(f"{where}: duplicate of {seen[text]}")
                seen[text] = where
                refuse = item["category"] == "refuse"
                parts = 0 if refuse else 2 if item["category"] == "multi" else 1
                if item["expected"] != ("refuse" if refuse else "answer"):
                    errors.append(f"{where}: expected does not match the category")
                if len(item["gold_sql"]) != parts:
                    errors.append(f"{where}: {len(item['gold_sql'])} gold queries, wanted {parts}")
                used = {t for t in TABLES if re.search(rf"\b{t}\b", " ".join(item["gold_sql"]))}
                if used != set(item["tables"]):
                    errors.append(f"{where}: tables do not match the gold SQL")
                covered[split] |= used
                if show:
                    print(f"\n{item['id']} [{item['category']}] {item['question']}  ({item['note']})")
                for sql in item["gold_sql"]:
                    queries += 1
                    problems, rows = check_query(cur, sql, item["ordered"])
                    errors += [f"{where}: {p}" for p in problems]
                    if show:
                        print(f"   {sql}\n   -> {[tuple(map(str, r)) for r in (rows or [])[:12]]}")
            wanted = {k: v[col] for k, v in EXPECTED.items()}
            if dict(counts) != wanted:
                errors.append(f"{split}: category counts {dict(counts)}, wanted {wanted}")
            if covered[split] != TABLES:
                errors.append(f"{split}: tables never used: {sorted(TABLES - covered[split])}")
            print(f"{split}: {len(lines)} questions, {len(covered[split])} tables, {dict(sorted(counts.items()))}")
    for e in errors:
        print("FAIL", e)
    print(f"{queries} gold queries run, {len(errors)} problems")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
