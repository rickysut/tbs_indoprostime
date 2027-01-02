# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

"""Penyaring laporan yang dipakai bersama.

Laporan FoxPro menyaring dengan rentang, bukan nilai tunggal: `seek startname`
lalu `while staff <= endname` di atas index `staff`. Akibatnya laporan juga
ikut terurut per kode staff. Kode staff itu di ERPNext tersimpan di
`Employee.employee_number` (CGK, GPR, YKI, ...), bukan di nama dokumen
`HR-EMP-000xx` yang urutannya mengikuti urutan perekrutan.
"""

import frappe
from frappe import _


def staff_code(employee):
	"""Kode staff FoxPro milik satu Employee, untuk batas rentang."""
	if not employee:
		return None

	code = frappe.db.get_value("Employee", employee, "employee_number")
	if not code:
		frappe.throw(_("Employee {0} has no Employee Number (staff code)").format(employee))

	return code


def staff_range_label(staff_from, staff_to):
	"""Teks rentang staff untuk kepala Excel."""
	start = staff_code(staff_from)
	end = staff_code(staff_to)
	if not start and not end:
		return _("All")

	return f"{start or _('First')} - {end or _('Last')}"


def range_label(start, end):
	"""Teks rentang apa adanya untuk kepala Excel."""
	if not start and not end:
		return _("All")

	return f"{start or _('First')} - {end or _('Last')}"
