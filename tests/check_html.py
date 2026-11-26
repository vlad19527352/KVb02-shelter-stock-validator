#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Сверка чисел из готового HTML-отчёта с независимым подсчётом."""

import sys
from html.parser import HTMLParser


class Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self._stack = []
        self._cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
            self._stack.append("table")
        elif tag == "tr" and self.tables:
            self.tables[-1].append([])
        elif tag in ("td", "th"):
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            if self.tables and self.tables[-1]:
                self.tables[-1][-1].append("".join(self._cell).strip())
            self._cell = None
        elif tag == "table" and self._stack:
            self._stack.pop()

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def body_rows(table):
    return [row for row in table if row and row[0] not in ("Строка CSV", "Зона")]


with open(sys.argv[1], encoding="utf-8") as f:
    parser = Tables()
    parser.feed(f.read())

tables = [t for t in parser.tables if t]
print("таблиц:", len(tables))
issues_t, zero_t, low_t, summary_t = tables
print("замечаний в HTML:", len(body_rows(issues_t)))
print("нулевых в пополнении:", len(body_rows(zero_t)))
print("ниже минимума в пополнении:", len(body_rows(low_t)))

summary = body_rows(summary_t)
data_rows = [r for r in summary if r[1] != "Итого по зоне"]
totals = [r for r in summary if r[1] == "Итого по зоне"]
print("строк сводки (зона+категория):", len(data_rows))
print("итоговых строк по зонам:", len(totals))
print("сумма корректных по категориям:", sum(int(r[2]) for r in data_rows))
print("сумма нулевых по категориям:", sum(int(r[3]) for r in data_rows))
print("сумма ниже минимума по категориям:", sum(int(r[4]) for r in data_rows))
print("сумма итоговых строк по зонам:", sum(int(r[2]) for r in totals))
