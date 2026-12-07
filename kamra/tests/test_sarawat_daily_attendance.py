"""Synthetic coverage for the manager report's HR-only section."""

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from jinja2 import Environment

from kamra import sarawat_daily_attendance as report


class TestSarawatDailyAttendance(TestCase):
    def test_punch_only_never_means_absent(self):
        db = Mock()
        db.sql.side_effect = [[], [{"total": 16, "employees": 11, "unlinked": 16, "offshift": 2}]]
        with patch.object(report, "frappe", SimpleNamespace(db=db)):
            result = report.snapshot("sarawatpark", "2026-12-07")
        self.assertIn("الغياب غير محسوم", report.attendance_text(result["attendance"]))
        self.assertIn("16 حركة", report.punches_text(result["punches"]))
        args = {"company": "sarawatpark", "day": date(2026, 12, 7), "end": date(2026, 12, 8)}
        attendance, punches = db.sql.call_args_list
        self.assertEqual(attendance.args[1], args)
        self.assertEqual(punches.args[1], args)
        self.assertIn("attendance_date=%(day)s AND docstatus=1", attendance.args[0])
        self.assertIn("WHERE e.company=%(company)s AND c.time >= %(day)s AND c.time < %(end)s", punches.args[0])

    def test_actual_template_section_keeps_signals_separate(self):
        template_path = Path(report.__file__).with_name("www") / "sarawat_daily.html"
        source = template_path.read_text(encoding="utf-8")
        start = source.index('<section class="attendance"')
        end = source.index("</section>", start) + len("</section>")
        section = Environment(autoescape=True).from_string(source[start:end])
        statuses = [{"status": "Present", "total": 2}, {"status": "Absent", "total": 1}]
        figures = {"total": 3, "employees": 2, "unlinked": 1, "offshift": 0}
        output = section.render(statement={
            "attendance_summary": report.attendance_text(statuses),
            "punches_summary": report.punches_text(figures),
        })
        self.assertIn("حاضر 2", output)
        self.assertIn("ليس اعتمادًا للخصم", output)
        self.assertIn("بصمات تاريخ التقويم: 3 حركة", output)
        self.assertIn("لا يثبت ذلك غيابًا", report.punches_text({"total": 0}))

    def test_missing_hr_does_not_query_uninstalled_tables(self):
        db = Mock()
        db.exists.return_value = False
        with patch.object(report, "frappe", SimpleNamespace(db=db)):
            result = report.snapshot("sarawatpark", "2026-12-07")
        self.assertEqual(result, {"attendance": None, "punches": None})
        db.sql.assert_not_called()
