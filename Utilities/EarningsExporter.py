"""Excel workbook builder and exporter for EarningsScreen."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill


def _local_datetime(raw: str | None) -> str:
    if not raw:
        return ""
    value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone().strftime("%Y-%m-%d %H:%M")


def build_earnings_workbook(
    entries: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
    goals: list[dict[str, Any]],
    summary: dict[str, Any],
    projections: dict[str, Any],
) -> openpyxl.Workbook:
    """Build a multi-sheet openpyxl Workbook containing earnings, sessions, goals, and summary."""
    workbook = openpyxl.Workbook()
    header_fill = PatternFill("solid", fgColor="2B2D42")
    header_font = Font(color="FFFFFF", bold=True)

    def sheet(name: str, headers: list[str]):
        reuse_blank = (
            len(workbook.sheetnames) == 1
            and workbook.active.max_row == 1
            and workbook.active["A1"].value is None
        )
        ws = workbook.active if reuse_blank else workbook.create_sheet()
        ws.title = name
        if reuse_blank:
            for column, header in enumerate(headers, start=1):
                ws.cell(1, column, header)
        else:
            ws.append(headers)
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center")
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{openpyxl.utils.get_column_letter(len(headers))}1"
        return ws

    ws = sheet(
        "Earnings",
        ["Date", "SKU", "Name", "Brand", "Product Type", "Source", "Earning", "Session ID"],
    )
    for row in entries:
        ws.append(
            [
                _local_datetime(row["earned_at"]),
                row["sku"],
                row.get("product_name") or "",
                row.get("brand_name") or "",
                row["product_type"].title(),
                row["source"],
                row["payout_cents"] / 100,
                row.get("session_id"),
            ]
        )
        ws.cell(ws.max_row, 7).number_format = "€0.00"

    ws_sessions = sheet(
        "Work Sessions",
        [
            "Started",
            "Completed",
            "Mode",
            "Status",
            "Target Hours",
            "Worked Hours",
            "Products",
            "Earned",
            "Effective €/Hour",
        ],
    )
    for row in sessions:
        ws_sessions.append(
            [
                _local_datetime(row["started_at"]),
                _local_datetime(row.get("completed_at")),
                row["mode"],
                row["status"],
                (row["target_seconds"] or 0) / 3600,
                row["elapsed_seconds"] / 3600,
                row["product_count"],
                row["earned_cents"] / 100,
                row["hourly_cents"] / 100 if row["hourly_cents"] is not None else None,
            ]
        )
        ws_sessions.cell(ws_sessions.max_row, 8).number_format = "€0.00"
        ws_sessions.cell(ws_sessions.max_row, 9).number_format = "€0.00"

    ws_goals = sheet(
        "Goal History",
        [
            "Title",
            "Started",
            "Deadline",
            "Status",
            "Target",
            "Completed",
            "Final Progress",
            "Goal-only Adjustments",
            "Products",
            "Tracked Hours",
        ],
    )
    for row in goals:
        ws_goals.append(
            [
                row.get("title") or "",
                _local_datetime(row["started_at"]),
                row.get("deadline_date"),
                row["status"],
                row["target_cents"] / 100,
                _local_datetime(row.get("completed_at")),
                (row.get("final_earned_cents") or 0) / 100,
                (row.get("adjustment_cents") or 0) / 100,
                row.get("final_product_count") or 0,
                (row.get("final_tracked_seconds") or 0) / 3600,
            ]
        )
        ws_goals.cell(ws_goals.max_row, 5).number_format = "€0.00"
        ws_goals.cell(ws_goals.max_row, 7).number_format = "€0.00"
        ws_goals.cell(ws_goals.max_row, 8).number_format = "€0.00"

    ws_summary = sheet("Summary", ["Metric", "Value"])
    ws_summary.append(["Today earnings", summary["today_cents"] / 100])
    ws_summary.append(["This week earnings", summary["week_cents"] / 100])
    ws_summary.append(["All-time earnings", summary["all_cents"] / 100])
    ws_summary.append(["All-time products", summary["all_count"]])
    ws_summary.append(["Tracked hours", summary["all_seconds"] / 3600])
    ws_summary.append(["Timed earnings used for rate", summary["timed_cents"] / 100])
    ws_summary.append(["Untimed earnings excluded", summary["untimed_cents"] / 100])
    ws_summary.append(
        [
            "Effective €/hour",
            summary["effective_hourly_cents"] / 100
            if summary["effective_hourly_cents"] is not None
            else None,
        ]
    )
    ws_summary.append(
        [
            "Normal workday projection",
            projections["day_cents"] / 100 if projections["day_cents"] is not None else None,
        ]
    )
    ws_summary.append(
        [
            "Work-week projection",
            projections["week_cents"] / 100 if projections["week_cents"] is not None else None,
        ]
    )
    ws_summary.append(
        [
            "Average-month projection",
            projections["month_cents"] / 100 if projections["month_cents"] is not None else None,
        ]
    )
    ws_summary.append(
        [
            "Work-year projection",
            projections["year_cents"] / 100 if projections["year_cents"] is not None else None,
        ]
    )
    ws_summary.append(["Normal workday hours", projections["day_hours"]])
    ws_summary.append(["Workdays per week", projections["workdays_per_week"]])
    for row_idx in range(2, 5):
        ws_summary.cell(row_idx, 2).number_format = "€0.00"
    for row_idx in range(7, 12):
        ws_summary.cell(row_idx, 2).number_format = "€0.00"

    for ws_current in workbook.worksheets:
        for column in ws_current.columns:
            letter = column[0].column_letter
            ws_current.column_dimensions[letter].width = min(
                45, max(12, max(len(str(cell.value or "")) for cell in column) + 2)
            )

    return workbook


def export_earnings_workbook(
    path: str,
    entries: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
    goals: list[dict[str, Any]],
    summary: dict[str, Any],
    projections: dict[str, Any],
) -> str:
    """Build and save the earnings Excel workbook to ``path``."""
    workbook = build_earnings_workbook(entries, sessions, goals, summary, projections)
    workbook.save(path)
    return path
