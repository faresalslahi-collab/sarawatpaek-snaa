"""Read-only HR signals for Sarawat's daily manager outputs."""

from datetime import timedelta

import frappe
from frappe.utils import getdate


STATUS = {
    "Present": "حاضر",
    "Absent": "غياب مسجّل (ليس اعتمادًا للخصم)",
    "Half Day": "نصف يوم",
    "On Leave": "إجازة",
    "Work From Home": "عمل عن بعد",
}


def snapshot(company, day):
    """Use the company and shift date for Attendance; calendar date for punches."""
    day = getdate(day)
    args = {"company": company, "day": day, "end": day + timedelta(days=1)}
    attendance = None
    if frappe.db.exists("DocType", "Attendance"):
        attendance = frappe.db.sql("""
            SELECT status, COUNT(*) AS total
            FROM `tabAttendance`
            WHERE company=%(company)s AND attendance_date=%(day)s AND docstatus=1
            GROUP BY status ORDER BY status
        """, args, as_dict=True)
    punches = None
    if frappe.db.exists("DocType", "Employee Checkin") and frappe.db.exists("DocType", "Employee"):
        punches = frappe.db.sql("""
            SELECT COUNT(*) AS total, COUNT(DISTINCT c.employee) AS employees,
                COUNT(CASE WHEN COALESCE(c.attendance,'')='' THEN 1 END) AS unlinked,
                COUNT(CASE WHEN c.offshift=1 THEN 1 END) AS offshift
            FROM `tabEmployee Checkin` c JOIN `tabEmployee` e ON e.name=c.employee
            WHERE e.company=%(company)s AND c.time >= %(day)s AND c.time < %(end)s
        """, args, as_dict=True)[0]
    return {"attendance": attendance, "punches": punches}


def attendance_text(rows):
    if rows is None:
        return "سجلات الحضور اليومية غير متاحة؛ الغياب غير محسوم"
    if not rows:
        return "لا توجد سجلات حضور يومية مثبّتة؛ الغياب غير محسوم"
    statuses = "، ".join(f"{STATUS.get(row['status'], 'حالة أخرى')} {row['total']}" for row in rows)
    return f"حضور يومي مثبت في النظام: {statuses}؛ لا يُستنتج الغياب من الحركة الناقصة"


def punches_text(row):
    if row is None:
        return "حركات البصمة غير متاحة"
    if not row["total"]:
        return "لم تظهر حركات بصمة حتى وقت التقرير؛ لا يثبت ذلك غيابًا"
    return (
        f"بصمات تاريخ التقويم: {row['total']} حركة لـ{row['employees']} من الموظفين"
        f"، منها {row['unlinked']} غير مرتبطة بحضور و{row['offshift']} خارج نافذة الوردية"
    )
