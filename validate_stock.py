#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Проверка выгрузки остатков склада приюта и HTML-отчёт к закупке.

Использование:
    python validate_stock.py data/stock-check.csv
    python validate_stock.py data/stock-check.csv --output report.html

Скрипт только читает исходный CSV и никогда его не изменяет.
"""

from __future__ import annotations

import argparse
import csv
import html
import re
import sys
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

COLUMNS = [
    "snapshot_date",
    "item_id",
    "item_name",
    "category",
    "zone",
    "unit",
    "quantity",
    "reorder_level",
    "last_movement",
    "storage_bin",
]

ZONE_ORDER = ["dry", "care"]
ZONE_LABELS = {"dry": "Сухой склад (dry)", "care": "Зона ухода (care)"}
VALID_ZONES = set(ZONE_LABELS)
VALID_UNITS = {"упак.", "шт.", "кг", "л", "рул.", "компл."}

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
INT_RE = re.compile(r"^[+-]?\d+$")

EXIT_OK = 0
EXIT_FILE_ERROR = 1


@dataclass
class Issue:
    line: int
    item_id: str
    field_name: str
    raw: str
    reason: str


@dataclass
class Row:
    line: int
    data: dict[str, str]
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues

    @property
    def quantity(self) -> int | None:
        return parse_int(self.data.get("quantity", ""))[1]

    @property
    def reorder_level(self) -> int | None:
        return parse_int(self.data.get("reorder_level", ""))[1]

    @property
    def zone(self) -> str:
        return self.data.get("zone", "").strip()

    @property
    def category(self) -> str:
        return self.data.get("category", "").strip()


@dataclass
class Report:
    source: Path
    snapshot_date: str | None = None
    file_error: str | None = None
    total: int = 0
    rows: list[Row] = field(default_factory=list)

    @property
    def issues(self) -> list[Issue]:
        return [issue for row in self.rows for issue in row.issues]

    @property
    def passed(self) -> list[Row]:
        return [row for row in self.rows if row.ok]

    @property
    def failed(self) -> list[Row]:
        return [row for row in self.rows if not row.ok]

    @property
    def zero_ok(self) -> list[Row]:
        return [row for row in self.passed if row.quantity == 0]


# --------------------------------------------------------------------------
# Разбор значений
# --------------------------------------------------------------------------


def parse_int(raw: str) -> tuple[str, int | None]:
    """Возвращает (статус, значение): ok | empty | not_int | negative."""
    value = raw.strip()
    if not value:
        return "empty", None
    if not INT_RE.match(value):
        return "not_int", None
    number = int(value)
    if number < 0:
        return "negative", None
    return "ok", number


def parse_calendar_date(raw: str) -> date | None:
    value = raw.strip()
    if not DATE_RE.match(value):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def raw_text(value: str) -> str:
    return value if value.strip() else "(пусто)"


# --------------------------------------------------------------------------
# Чтение и проверка
# --------------------------------------------------------------------------


def read_csv(path: Path) -> tuple[list[str], list[list[str]], str | None]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            try:
                header = next(reader)
            except StopIteration:
                return [], [], "файл пуст: нет даже строки заголовка"
            rows = [row for row in reader if any(cell.strip() for cell in row)]
        return header, rows, None
    except FileNotFoundError:
        return [], [], f"файл не найден: {path}"
    except IsADirectoryError:
        return [], [], f"путь указывает на папку, а не на файл: {path}"
    except UnicodeDecodeError as exc:
        return [], [], f"файл не читается как UTF-8: {exc}"
    except csv.Error as exc:
        return [], [], f"CSV не разбирается: {exc}"
    except OSError as exc:
        return [], [], f"файл не читается: {exc}"


def check_row(row: Row, snapshot: date) -> None:
    data = row.data
    item_id = data.get("item_id", "").strip()

    def add(field_name: str, reason: str) -> None:
        row.issues.append(
            Issue(
                line=row.line,
                item_id=item_id or "—",
                field_name=field_name,
                raw=raw_text(data.get(field_name, "")),
                reason=reason,
            )
        )

    if not item_id:
        add("item_id", "код товара не заполнен")
    if not data.get("item_name", "").strip():
        add("item_name", "название товара не заполнено")
    if not data.get("category", "").strip():
        add("category", "категория не заполнена")

    zone = data.get("zone", "").strip()
    if not zone:
        add("zone", "зона не заполнена")
    elif zone not in VALID_ZONES:
        add("zone", "недопустимая зона: ожидается dry или care")

    unit = data.get("unit", "").strip()
    if not unit:
        add("unit", "единица измерения не заполнена")
    elif unit not in VALID_UNITS:
        add("unit", "недопустимая единица измерения")

    for field_name, label in (
        ("quantity", "остаток"),
        ("reorder_level", "минимальный остаток"),
    ):
        status, _ = parse_int(data.get(field_name, ""))
        if status == "empty":
            add(field_name, f"{label} не заполнен: значение нужно уточнить")
        elif status == "not_int":
            add(field_name, f"{label} должен быть целым числом от нуля")
        elif status == "negative":
            add(field_name, f"{label} не может быть отрицательным")

    movement_raw = data.get("last_movement", "").strip()
    if movement_raw:
        movement = parse_calendar_date(movement_raw)
        if movement is None:
            add("last_movement", "не календарная дата: ожидается ГГГГ-ММ-ДД")
        elif movement > snapshot:
            add(
                "last_movement",
                f"дата последней операции позже даты среза {snapshot.isoformat()}",
            )

    if not data.get("storage_bin", "").strip():
        add("storage_bin", "ячейка склада не заполнена")


def build_report(path: Path) -> Report:
    report = Report(source=path)
    header, raw_rows, error = read_csv(path)
    if error:
        report.file_error = error
        return report

    header = [column.strip().lstrip("\ufeff") for column in header]
    missing = [column for column in COLUMNS if column not in header]
    if missing:
        report.file_error = (
            "неполный заголовок: отсутствуют столбцы " + ", ".join(missing)
        )
        return report

    if not raw_rows:
        report.file_error = "дата среза отсутствует: в файле нет ни одной записи"
        return report

    rows: list[Row] = []
    for line, raw in enumerate(raw_rows, start=2):
        data = {
            column: (raw[index] if index < len(raw) else "")
            for index, column in enumerate(header)
        }
        rows.append(Row(line=line, data=data))
    report.rows = rows
    report.total = len(rows)

    # Дата среза проверяется на уровне файла.
    empty_date_lines: list[int] = []
    date_values: list[str] = []
    for row in rows:
        value = row.data.get("snapshot_date", "").strip()
        if value:
            date_values.append(value)
        else:
            empty_date_lines.append(row.line)

    if empty_date_lines:
        preview = ", ".join(str(line) for line in empty_date_lines[:5])
        more = (
            ""
            if len(empty_date_lines) <= 5
            else f" и ещё {len(empty_date_lines) - 5}"
        )
        report.file_error = f"дата среза отсутствует в строках {preview}{more}"
        return report

    distinct = sorted(set(date_values))
    if len(distinct) > 1:
        report.file_error = "в файле несколько дат среза: " + ", ".join(distinct)
        return report

    snapshot_raw = distinct[0]
    snapshot = parse_calendar_date(snapshot_raw)
    if snapshot is None:
        report.file_error = (
            f"дата среза не является календарной датой: «{snapshot_raw}»"
        )
        return report
    report.snapshot_date = snapshot_raw

    first_seen: dict[tuple[str, str], int] = {}
    for row in rows:
        check_row(row, snapshot)

        item_id = row.data.get("item_id", "").strip()
        zone = row.zone
        if item_id and zone in VALID_ZONES:
            key = (item_id, zone)
            if key in first_seen:
                row.issues.append(
                    Issue(
                        line=row.line,
                        item_id=item_id,
                        field_name="item_id + zone",
                        raw=f"{item_id} / {zone}",
                        reason=(
                            "повтор пары код и зона, "
                            f"впервые в строке {first_seen[key]}"
                        ),
                    )
                )
            else:
                first_seen[key] = row.line

    return report


# --------------------------------------------------------------------------
# Производные разделы
# --------------------------------------------------------------------------


def replenishment(report: Report) -> tuple[list[Row], list[Row]]:
    zero: list[Row] = []
    low: list[Row] = []
    for row in report.passed:
        quantity, reorder = row.quantity, row.reorder_level
        if quantity is None or reorder is None:
            continue
        if quantity < reorder:
            (zero if quantity == 0 else low).append(row)
    return zero, low


def zone_category_summary(report: Report) -> "OrderedDict[tuple[str, str], dict[str, int]]":
    summary: "OrderedDict[tuple[str, str], dict[str, int]]" = OrderedDict()
    for row in report.passed:
        key = (row.zone, row.category)
        cell = summary.setdefault(key, {"total": 0, "zero": 0, "low": 0})
        cell["total"] += 1
        quantity, reorder = row.quantity, row.reorder_level
        if quantity is None or reorder is None:
            continue
        if quantity == 0 and reorder > 0:
            cell["zero"] += 1
        elif quantity > 0 and quantity < reorder:
            cell["low"] += 1

    def sort_key(item: tuple[str, str]) -> tuple[int, str, str]:
        zone, category = item
        rank = ZONE_ORDER.index(zone) if zone in ZONE_ORDER else len(ZONE_ORDER)
        return rank, zone, category

    return OrderedDict(sorted(summary.items(), key=lambda item: sort_key(item[0])))


# --------------------------------------------------------------------------
# HTML
# --------------------------------------------------------------------------

CSS = """
:root {
  --ink: #1f2933;
  --muted: #64748b;
  --line: #d9e2ec;
  --bg: #eef2f7;
  --card: #ffffff;
  --accent: #1f6feb;
  --warn: #b45309;
  --warn-bg: #fff7ed;
  --bad: #b91c1c;
  --bad-bg: #fef2f2;
  --good: #15803d;
  --good-bg: #f0fdf4;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 32px 20px 64px;
  background: var(--bg);
  color: var(--ink);
  font: 15px/1.5 "Segoe UI", system-ui, -apple-system, Arial, sans-serif;
}
.page { max-width: 1120px; margin: 0 auto; }
header h1 { margin: 0 0 6px; font-size: 26px; line-height: 1.2; }
header .meta { color: var(--muted); font-size: 14px; }
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
  margin: 22px 0 26px;
}
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 14px 16px;
}
.card .label { color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }
.card .value { font-size: 24px; font-weight: 650; margin-top: 4px; }
.card .hint { color: var(--muted); font-size: 12px; margin-top: 2px; }
.card.warn { border-color: #fed7aa; background: var(--warn-bg); }
.card.good { border-color: #bbf7d0; background: var(--good-bg); }
section {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 20px 22px;
  margin-bottom: 22px;
}
section h2 { margin: 0 0 4px; font-size: 19px; }
section .lead { margin: 0 0 16px; color: var(--muted); font-size: 14px; }
.scroll { width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; }
table { width: 100%; border-collapse: collapse; font-size: 14px; min-width: 560px; }
th, td { padding: 8px 10px; text-align: left; vertical-align: top; border-bottom: 1px solid var(--line); }
th { font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); background: #f8fafc; }
tbody tr:nth-child(even) { background: #fbfdff; }
td.num, th.num { text-align: right; white-space: nowrap; }
tr.group-start td { border-top: 2px solid #cbd5e1; }
tr.zone-total td { font-weight: 650; background: #f8fafc; }
.banner { border-radius: 12px; padding: 18px 22px; margin-bottom: 22px; border: 1px solid; }
.banner h2 { margin: 0 0 6px; font-size: 18px; }
.banner p { margin: 4px 0; }
.banner.error { background: var(--bad-bg); border-color: #fecaca; color: #7f1d1d; }
.banner.good { background: var(--good-bg); border-color: #bbf7d0; color: #14532d; }
.banner.warn { background: var(--warn-bg); border-color: #fed7aa; color: #7c2d12; }
.badge { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; }
.badge.zero { background: var(--good-bg); color: var(--good); border: 1px solid #bbf7d0; }
.badge.low { background: var(--warn-bg); color: var(--warn); border: 1px solid #fed7aa; }
.badge.file { background: var(--bad-bg); color: var(--bad); border: 1px solid #fecaca; }
.legend { display: flex; flex-wrap: wrap; gap: 10px 18px; margin-top: 14px; color: var(--muted); font-size: 13px; }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
.dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; }
.dot.bad { background: var(--bad); }
.dot.warn { background: #d97706; }
.dot.good { background: var(--good); }
.muted { color: var(--muted); }
.empty { padding: 14px 16px; border: 1px dashed var(--line); border-radius: 8px; color: var(--muted); }
h3.sub { margin: 20px 0 8px; font-size: 15px; }
h3.sub:first-of-type { margin-top: 0; }
footer { color: var(--muted); font-size: 12px; margin-top: 28px; text-align: center; }
@media print {
  body { background: #fff; padding: 0; }
  section, .card { border: 1px solid #ccc; box-shadow: none; }
  section { break-inside: avoid; }
}
"""


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def zone_label(zone: str) -> str:
    return ZONE_LABELS.get(zone, zone or "—")


def stat_card(label: str, value: str, hint: str = "", css_class: str = "") -> str:
    hint_html = f'<div class="hint">{esc(hint)}</div>' if hint else ""
    return (
        f'<div class="card {css_class}">'
        f'<div class="label">{esc(label)}</div>'
        f'<div class="value">{esc(value)}</div>'
        f"{hint_html}"
        "</div>"
    )


def render_issues(report: Report) -> str:
    issues = report.issues
    if not issues:
        return '<div class="empty">Замечаний нет: все строки прошли проверку.</div>'

    parts = [
        '<div class="scroll"><table>',
        "<thead><tr>"
        "<th>Строка CSV</th><th>Код</th><th>Поле</th>"
        "<th>Исходное значение</th><th>Причина</th>"
        "</tr></thead><tbody>",
    ]
    previous_line: int | None = None
    for issue in issues:
        css = ' class="group-start"' if previous_line not in (None, issue.line) else ""
        parts.append(
            f"<tr{css}>"
            f'<td class="num">{issue.line}</td>'
            f"<td>{esc(issue.item_id)}</td>"
            f"<td>{esc(issue.field_name)}</td>"
            f"<td>{esc(issue.raw)}</td>"
            f"<td>{esc(issue.reason)}</td>"
            "</tr>"
        )
        previous_line = issue.line
    parts.append("</tbody></table></div>")
    return "".join(parts)


def render_replenishment_table(rows: list[Row], empty_text: str) -> str:
    if not rows:
        return f'<div class="empty">{esc(empty_text)}</div>'

    parts = [
        '<div class="scroll"><table>',
        "<thead><tr>"
        "<th>Зона</th><th>Код</th><th>Товар</th><th>Ячейка</th>"
        '<th class="num">Остаток</th><th class="num">Минимум</th>'
        '<th class="num">Добавить</th><th>Единица</th>'
        "</tr></thead><tbody>",
    ]
    for row in rows:
        quantity = row.quantity or 0
        reorder = row.reorder_level or 0
        parts.append(
            "<tr>"
            f"<td>{esc(zone_label(row.zone))}</td>"
            f"<td>{esc(row.data.get('item_id', '').strip())}</td>"
            f"<td>{esc(row.data.get('item_name', '').strip())}</td>"
            f"<td>{esc(row.data.get('storage_bin', '').strip())}</td>"
            f'<td class="num">{quantity}</td>'
            f'<td class="num">{reorder}</td>'
            f'<td class="num">{reorder - quantity}</td>'
            f"<td>{esc(row.data.get('unit', '').strip())}</td>"
            "</tr>"
        )
    parts.append("</tbody></table></div>")
    return "".join(parts)


def render_summary(report: Report) -> str:
    summary = zone_category_summary(report)
    if not summary:
        return '<div class="empty">Корректных позиций нет: сводка не строится.</div>'

    parts = [
        '<div class="scroll"><table>',
        "<thead><tr>"
        "<th>Зона</th><th>Категория</th>"
        '<th class="num">Корректных позиций</th>'
        '<th class="num">Нулевой остаток при ненулевом минимуме</th>'
        '<th class="num">Ненулевой остаток ниже минимума</th>'
        "</tr></thead><tbody>",
    ]

    zone_totals: "OrderedDict[str, dict[str, int]]" = OrderedDict()
    current_zone: str | None = None
    for (zone, category), cell in summary.items():
        if current_zone is not None and zone != current_zone:
            parts.append(zone_total_row(current_zone, zone_totals[current_zone]))
        current_zone = zone
        totals = zone_totals.setdefault(zone, {"total": 0, "zero": 0, "low": 0})
        for key in totals:
            totals[key] += cell[key]
        parts.append(
            "<tr>"
            f"<td>{esc(zone_label(zone))}</td>"
            f"<td>{esc(category)}</td>"
            f'<td class="num">{cell["total"]}</td>'
            f'<td class="num">{cell["zero"]}</td>'
            f'<td class="num">{cell["low"]}</td>'
            "</tr>"
        )
    if current_zone is not None:
        parts.append(zone_total_row(current_zone, zone_totals[current_zone]))

    parts.append("</tbody></table></div>")
    return "".join(parts)


def zone_total_row(zone: str, totals: dict[str, int]) -> str:
    return (
        '<tr class="zone-total">'
        f"<td>{esc(zone_label(zone))}</td>"
        "<td>Итого по зоне</td>"
        f'<td class="num">{totals["total"]}</td>'
        f'<td class="num">{totals["zero"]}</td>'
        f'<td class="num">{totals["low"]}</td>'
        "</tr>"
    )


def render(report: Report) -> str:
    source_name = report.source.name
    title = "Остатки склада приюта — отчёт к закупке"

    if report.file_error:
        cards = "".join(
            [
                stat_card("Дата среза", "—", "не определена", "warn"),
                stat_card("Проверено позиций", "—", "файл не принят", "warn"),
                stat_card("Прошло проверку", "—", "", "warn"),
                stat_card("Требуют сверки", "—", "", "warn"),
                stat_card("Замечаний", "—", "", "warn"),
            ]
        )
        body = (
            '<div class="banner error">'
            "<h2>Ошибка файла: отчёт не годится для закупки</h2>"
            f"<p><strong>Причина:</strong> {esc(report.file_error)}</p>"
            '<p class="muted">Исправьте выгрузку и запустите проверку снова. '
            "До исправления позиции из этого файла в закупку не идут.</p>"
            "</div>"
            '<section><h2>Что произошло</h2>'
            '<p class="lead">Проверка остановлена на уровне файла: построчные '
            "замечания и список пополнения не формируются, чтобы ошибочные "
            "данные не попали в закупку.</p>"
            '<div class="legend">'
            '<span><i class="dot bad"></i>ошибка файла — отчёт не принимается</span>'
            '<span><i class="dot warn"></i>замечание к строке — позиция требует сверки</span>'
            '<span><i class="dot good"></i>корректный нулевой остаток — допустимое значение</span>'
            "</div></section>"
        )
    else:
        issues_total = len(report.issues)
        failed_total = len(report.failed)
        cards = "".join(
            [
                stat_card(
                    "Дата среза",
                    report.snapshot_date or "—",
                    f"файл: {source_name}",
                ),
                stat_card("Проверено позиций", str(report.total), "строк данных"),
                stat_card(
                    "Прошло проверку",
                    str(len(report.passed)),
                    "без замечаний",
                    "good",
                ),
                stat_card(
                    "Требуют сверки",
                    str(failed_total),
                    "строк с замечаниями",
                    "warn" if failed_total else "",
                ),
                stat_card(
                    "Замечаний найдено",
                    str(issues_total),
                    "включая повторы",
                    "warn" if issues_total else "",
                ),
                stat_card(
                    "Корректный нулевой остаток",
                    str(len(report.zero_ok)),
                    "ноль — допустимое значение",
                    "good",
                ),
            ]
        )

        zero_items, low_items = replenishment(report)
        if failed_total == 0 and issues_total == 0:
            status = (
                '<div class="banner good"><h2>Проверка пройдена</h2>'
                "<p>Все строки корректны, замечаний нет.</p></div>"
            )
        else:
            status = (
                '<div class="banner warn"><h2>Есть что сверить</h2>'
                f"<p>{failed_total} строк(и) с замечаниями — сначала сверьте их "
                "с сотрудниками. В пополнение идут только строки без замечаний.</p>"
                "</div>"
            )

        body = (
            status
            + '<section id="review"><h2>1. Что нужно сверить</h2>'
            '<p class="lead">Каждое замечание — отдельная строка таблицы. '
            "Если у позиции несколько проблем, показаны все. Номер строки "
            "соответствует CSV, где заголовок — строка 1.</p>"
            + render_issues(report)
            + '<div class="legend">'
            '<span><i class="dot bad"></i>ошибка файла — отчёт не принимается</span>'
            '<span><i class="dot warn"></i>замечание к строке — позиция требует сверки</span>'
            '<span><i class="dot good"></i>корректный нулевой остаток — допустимое значение</span>'
            "</div></section>"
            '<section id="replenish"><h2>2. Что пополнить</h2>'
            '<p class="lead">Только позиции без замечаний, у которых остаток '
            "строго меньше минимума. Сначала нулевой остаток, затем остальные "
            "ниже минимума. Остаток ровно на минимуме сюда не попадает.</p>"
            f"<h3 class=\"sub\">Нулевой остаток "
            f'<span class="badge zero">{len(zero_items)}</span></h3>'
            + render_replenishment_table(
                zero_items, "Нет корректных позиций с нулевым остатком."
            )
            + f"<h3 class=\"sub\">Ниже минимума, но не ноль "
            f'<span class="badge low">{len(low_items)}</span></h3>'
            + render_replenishment_table(
                low_items, "Нет корректных позиций с ненулевым остатком ниже минимума."
            )
            + "</section>"
            '<section id="summary"><h2>3. Сводка для закупки</h2>'
            '<p class="lead">Только корректные позиции. Количества позиций, '
            "не суммы остатков: штуки, килограммы и упаковки здесь не "
            "складываются.</p>"
            + render_summary(report)
            + "</section>"
        )

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<style>{CSS}</style>
</head>
<body>
<div class="page">
<header>
  <h1>{esc(title)}</h1>
  <div class="meta">Файл: {esc(source_name)} · дата среза: {esc(report.snapshot_date or "—")} · исходный CSV не изменялся</div>
</header>
<div class="cards">{cards}</div>
{body}
<footer>Отчёт сформирован скриптом validate_stock.py. Исходная выгрузка сохранена без изменений.</footer>
</div>
</body>
</html>
"""


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="Проверка остатков склада приюта и HTML-отчёт к закупке."
    )
    parser.add_argument("csv_path", help="путь к исходной выгрузке CSV")
    parser.add_argument(
        "--output",
        "-o",
        help="путь к HTML-отчёту (по умолчанию рядом с CSV: <имя>_report.html)",
    )
    args = parser.parse_args(argv)

    source = Path(args.csv_path)
    report = build_report(source)

    if args.output:
        output = Path(args.output)
    else:
        output = source.with_name(source.stem + "_report.html")
    output = output.resolve()

    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(render(report), encoding="utf-8")
    except OSError as exc:
        print(f"Не удалось записать HTML-отчёт: {exc}", file=sys.stderr)
        return EXIT_FILE_ERROR

    print(f"HTML-отчёт: {output}")

    if report.file_error:
        print(f"Ошибка файла: {report.file_error}")
        return EXIT_FILE_ERROR

    print(
        f"Проверено: {report.total} · прошло: {len(report.passed)} · "
        f"требуют сверки: {len(report.failed)} · замечаний: {len(report.issues)}"
    )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
