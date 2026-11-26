#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Независимый контрольный подсчёт (не импортирует validate_stock)."""

import csv
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime

PATH = sys.argv[1] if len(sys.argv) > 1 else "data/stock-check.csv"

with open(PATH, encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))

dates = {r["snapshot_date"].strip() for r in rows}
print("строк:", len(rows))
print("дат среза:", sorted(dates))

issues = []          # (line, field, reason)
seen = {}
for line, r in enumerate(rows, start=2):
    def add(field, reason):
        issues.append((line, field, reason))

    for field in ("item_id", "item_name", "category"):
        if not r[field].strip():
            add(field, "пусто")
    zone = r["zone"].strip()
    if zone not in ("dry", "care"):
        add("zone", "зона")
    if r["unit"].strip() not in ("упак.", "шт.", "кг", "л", "рул.", "компл."):
        add("unit", "единица")
    for field in ("quantity", "reorder_level"):
        v = r[field].strip()
        if not v:
            add(field, "пусто")
        elif not re.fullmatch(r"\d+", v):
            add(field, "не целое >= 0")
    mv = r["last_movement"].strip()
    if mv:
        try:
            d = datetime.strptime(mv, "%Y-%m-%d")
            if d.date().isoformat() != mv:
                raise ValueError
            if d.date() > datetime.strptime(sorted(dates)[0], "%Y-%m-%d").date():
                add("last_movement", "позже среза")
        except ValueError:
            add("last_movement", "не дата")
    if not r["storage_bin"].strip():
        add("storage_bin", "пусто")

    key = (r["item_id"].strip(), zone)
    if key[0] and zone in ("dry", "care"):
        if key in seen:
            add("repeat", f"впервые {seen[key]}")
        else:
            seen[key] = line

bad_lines = sorted({line for line, _, _ in issues})
print("замечаний:", len(issues))
print("строк с замечаниями:", len(bad_lines))
print("прошло:", len(rows) - len(bad_lines))

print("--- замечания по строкам ---")
for line in bad_lines:
    fields = [f"{f}:{why}" for ln, f, why in issues if ln == line]
    print(line, "; ".join(fields))

zero = low = 0
for line, r in enumerate(rows, start=2):
    if line in bad_lines:
        continue
    q = int(r["quantity"])
    rl = int(r["reorder_level"])
    if q < rl:
        if q == 0:
            zero += 1
        else:
            low += 1
print("пополнение: ноль =", zero, ", ниже минимума =", low, ", всего =", zero + low)

summary = defaultdict(lambda: [0, 0, 0])
for line, r in enumerate(rows, start=2):
    if line in bad_lines:
        continue
    q, rl = int(r["quantity"]), int(r["reorder_level"])
    cell = summary[(r["zone"].strip(), r["category"].strip())]
    cell[0] += 1
    if q == 0 and rl > 0:
        cell[1] += 1
    elif q > 0 and q < rl:
        cell[2] += 1
print("--- сводка (зона, категория): всего / ноль / ниже ---")
for key in sorted(summary):
    print(key, summary[key])
print("всего корректных в сводке:", sum(v[0] for v in summary.values()))
print("корректных нулевых остатков:", sum(1 for line, r in enumerate(rows, start=2) if line not in bad_lines and int(r["quantity"]) == 0))
