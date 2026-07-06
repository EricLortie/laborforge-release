"""Pin the report synthetic-summary title fallback: body H1 before filename.

Mirrors the fix in ``ReportGenerationService._write_synthetic_summary``, which
now uses the report body's H1 ("# Daily Report: The Lofts") as the title
instead of falling back to the raw filename ("daily-report-2026-06-22.md").
"""

from modules.services.report_generation_service import ReportGenerationService


def test_extract_heading_returns_first_h1():
    md = "# Daily Report: The Lofts\n**Period:** June 22, 2026\n\nbody text"
    assert ReportGenerationService._extract_report_heading(md) == "Daily Report: The Lofts"


def test_extract_heading_trims_and_takes_first():
    md = "\n\n#    Spacey Title   \n# Second H1\nbody"
    assert ReportGenerationService._extract_report_heading(md) == "Spacey Title"


def test_extract_heading_ignores_h2_and_returns_empty():
    assert ReportGenerationService._extract_report_heading("## Section\nbody") == ""


def test_extract_heading_empty_inputs():
    assert ReportGenerationService._extract_report_heading("") == ""
    assert ReportGenerationService._extract_report_heading("no heading at all") == ""
