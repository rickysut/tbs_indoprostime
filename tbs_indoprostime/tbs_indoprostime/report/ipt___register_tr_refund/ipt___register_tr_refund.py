# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

"""Register TR Refund.

Padanan FoxPro `Form/tr_recap_reg.scx` ("LIST OF TR RECAP", repvar
Tr_recap_Sum.frx / Tr_recap_Det.frx). Pilihan Summary/Detail di sana jadi
filter `view`, sama seperti Register Temporary Receipt.

Sumber datanya di FoxPro adalah `trhdr_recap` dan `trdtl_recap`; di sini
DocType TR Refund dan TR Refund Item. Penyaringnya mengikuti form: rentang
`written` (transaction_date) dan rentang staff. FoxPro tidak punya penyaring
status, jadi dokumen Cancelled tidak ikut kecuali Status dipilih sendiri.

Staff disaring sebagai rentang dan laporannya diurut per staff, meniru
`set order to staff` + `seek startname` + `while staff <= endname` di
tr_recap_reg.scx. Yang dibandingkan adalah kode staff FoxPro, yang di ERPNext
tersimpan di `Employee.employee_number` (CGK, GPR, YKI, ...), bukan nama
dokumen Employee yang urutannya mengikuti urutan perekrutan.

Filter Division di sini tambahan, bukan padanan: `txtDiv` di form FoxPro cuma
di-set 'ALL' waktu init dan tidak pernah masuk ke ekspresi cetaknya.
"""

import frappe
from frappe import _
from frappe.utils import flt, format_date

from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet

NUMERIC_FIELDTYPES = ("Currency", "Float", "Int")

DOCSTATUS_BY_STATUS = {"Draft": 0, "Submitted": 1, "Cancelled": 2}
STATUS_BY_DOCSTATUS = {0: "Draft", 1: "Submitted", 2: "Cancelled"}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	refunds = _get_refunds(filters)

	if filters.view == "Detail":
		return _get_detail_columns(), _build_detail_rows(refunds)

	return _get_columns(), _build_rows(refunds)


def _get_refunds(filters):
	conditions = ["rf.transaction_date >= %(from_date)s", "rf.transaction_date <= %(to_date)s"]

	if filters.division:
		conditions.append("rf.division = %(division)s")
	if filters.currency:
		conditions.append("rf.currency = %(currency)s")

	# seek startname / while staff <= endname: rentang atas kode staff FoxPro.
	staff_from = staff_code(filters.staff_from)
	staff_to = staff_code(filters.staff_to)
	if staff_from:
		conditions.append("emp.employee_number >= %(staff_from_code)s")
	if staff_to:
		conditions.append("emp.employee_number <= %(staff_to_code)s")

	if filters.status:
		conditions.append("rf.docstatus = %(docstatus)s")
	else:
		# FoxPro tidak menyimpan rekap yang dibatalkan, jadi defaultnya tanpa Cancelled.
		conditions.append("rf.docstatus < 2")

	return frappe.db.sql(
		f"""
		select
			rf.name, rf.transaction_date, rf.division, rf.staff, rf.staff_name,
			emp.employee_number as staff_code,
			rf.currency, rf.exchange_rate, rf.total_tr, rf.total_pv, rf.balance,
			rf.printed_date, rf.docstatus
		from `tabTR Refund` rf
		left join `tabEmployee` emp on emp.name = rf.staff
		where {" and ".join(conditions)}
		order by emp.employee_number, rf.name
		""",
		dict(
			filters,
			docstatus=DOCSTATUS_BY_STATUS.get(filters.status),
			staff_from_code=staff_from,
			staff_to_code=staff_to,
		),
		as_dict=True,
	)


def staff_code(employee):
	"""Kode staff FoxPro milik satu Employee, untuk batas rentang."""
	if not employee:
		return None

	code = frappe.db.get_value("Employee", employee, "employee_number")
	if not code:
		frappe.throw(_("Employee {0} has no Employee Number (staff code)").format(employee))

	return code


def _staff_range_label(filters):
	start = staff_code(filters.staff_from)
	end = staff_code(filters.staff_to)
	if not start and not end:
		return _("All")

	return f"{start or _('First')} - {end or _('Last')}"


def _build_rows(refunds):
	return [
		{
			"division": rf.division,
			"tr_refund": rf.name,
			"transaction_date": rf.transaction_date,
			"staff": rf.staff,
			"staff_code": rf.staff_code,
			"staff_name": rf.staff_name,
			"currency": rf.currency,
			"exchange_rate": flt(rf.exchange_rate),
			"total_tr": flt(rf.total_tr),
			"total_pv": flt(rf.total_pv),
			"balance": flt(rf.balance),
			"printed_date": rf.printed_date,
			"status": STATUS_BY_DOCSTATUS.get(rf.docstatus),
		}
		for rf in refunds
	]


def _build_detail_rows(refunds):
	"""Satu baris per TR yang direkap; nomor rekapnya hanya di baris pertama.

	Sama dengan Tr_recap_Det.frx yang memakai group band per `tr_no`.
	"""
	if not refunds:
		return []

	by_parent = _get_items([rf.name for rf in refunds])
	rows = []

	for rf in refunds:
		items = by_parent.get(rf.name) or []
		for position, item in enumerate(items):
			first = position == 0
			rows.append(
				{
					"division": rf.division if first else None,
					"tr_refund": rf.name if first else None,
					"transaction_date": rf.transaction_date if first else None,
					"staff": rf.staff if first else None,
					"staff_code": rf.staff_code if first else None,
					"staff_name": rf.staff_name if first else None,
					"status": STATUS_BY_DOCSTATUS.get(rf.docstatus) if first else None,
					"temporary_receipt": item.temporary_receipt,
					"tr_date": item.transaction_date,
					"job_no": item.job_no,
					"sales_order": item.sales_order,
					"description": item.description,
					"total_tr": flt(item.total_tr),
					"total_pv": flt(item.total_pv),
					"balance": flt(item.balance),
				}
			)

	return rows


def _get_items(names):
	items = frappe.db.sql(
		"""
		select
			parent, idx, temporary_receipt, transaction_date, sales_order, job_no,
			description, total_tr, total_pv, balance
		from `tabTR Refund Item`
		where parent in %(names)s
		order by parent, idx
		""",
		{"names": names},
		as_dict=True,
	)

	by_parent = {}
	for item in items:
		by_parent.setdefault(item.parent, []).append(item)
	return by_parent


def _get_columns():
	return [
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 90},
		{"label": _("Refund No"), "fieldname": "tr_refund", "fieldtype": "Link", "options": "TR Refund", "width": 150},
		{"label": _("Date"), "fieldname": "transaction_date", "fieldtype": "Date", "width": 95},
		{"label": _("Staff"), "fieldname": "staff", "fieldtype": "Link", "options": "Employee", "width": 110},
		{"label": _("Code"), "fieldname": "staff_code", "fieldtype": "Data", "width": 70},
		{"label": _("Staff Name"), "fieldname": "staff_name", "fieldtype": "Data", "width": 150},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "width": 80},
		{"label": _("Rate"), "fieldname": "exchange_rate", "fieldtype": "Float", "width": 90},
		{"label": _("Total TR"), "fieldname": "total_tr", "fieldtype": "Currency", "width": 130},
		{"label": _("Total PV"), "fieldname": "total_pv", "fieldtype": "Currency", "width": 130},
		{"label": _("Balance"), "fieldname": "balance", "fieldtype": "Currency", "width": 130},
		{"label": _("Printed"), "fieldname": "printed_date", "fieldtype": "Date", "width": 95},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 90},
	]


def _get_detail_columns():
	return [
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 90},
		{"label": _("Refund No"), "fieldname": "tr_refund", "fieldtype": "Link", "options": "TR Refund", "width": 150},
		{"label": _("Date"), "fieldname": "transaction_date", "fieldtype": "Date", "width": 95},
		{"label": _("Staff"), "fieldname": "staff", "fieldtype": "Link", "options": "Employee", "width": 110},
		{"label": _("Code"), "fieldname": "staff_code", "fieldtype": "Data", "width": 70},
		{"label": _("Staff Name"), "fieldname": "staff_name", "fieldtype": "Data", "width": 150},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 90},
		{"label": _("TR No"), "fieldname": "temporary_receipt", "fieldtype": "Link", "options": "Temporary Receipt", "width": 140},
		{"label": _("TR Date"), "fieldname": "tr_date", "fieldtype": "Date", "width": 95},
		{"label": _("Job No"), "fieldname": "job_no", "fieldtype": "Data", "width": 110},
		{"label": _("Sales Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 140},
		{"label": _("Description"), "fieldname": "description", "fieldtype": "Data", "width": 220},
		{"label": _("Total TR"), "fieldname": "total_tr", "fieldtype": "Currency", "width": 130},
		{"label": _("Total PV"), "fieldname": "total_pv", "fieldtype": "Currency", "width": 130},
		{"label": _("Balance"), "fieldname": "balance", "fieldtype": "Currency", "width": 130},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Excel dengan kepala surat dan garis tabel, dipanggil dari tombol
	Export Excel di ipt___register_tr_refund.js.
	"""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("TR Refund", "read", throw=True)
	frappe.permissions.can_export("TR Refund", raise_exception=True)

	columns, data = execute(filters)
	name = _("Register TR Refund")
	provide_binary_file(name, "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	# lebar kolom report dalam pixel; satuan Excel kira-kira satu karakter per 7 pixel
	sheet = XlsxSheet("Register TR Refund", [max(9, int(col["width"] / 7)) for col in columns])

	sheet.heading(_("Register TR Refund"))
	sheet.meta(_("Period"), f"{format_date(filters.from_date)} - {format_date(filters.to_date)}")
	sheet.meta(_("Division"), filters.division or _("All"))
	sheet.meta(_("Staff"), _staff_range_label(filters))
	sheet.meta(_("Currency"), filters.currency or _("All"))
	sheet.meta(_("Status"), filters.status or _("All"))
	sheet.blank()
	sheet.header([col["label"] for col in columns])

	totals = {}
	for row in data:
		sheet.row([_cell_value(row, col) for col in columns])
		for col in columns:
			if col["fieldtype"] in NUMERIC_FIELDTYPES:
				totals[col["fieldname"]] = totals.get(col["fieldname"], 0) + flt(row.get(col["fieldname"]))

	if data:
		_append_total(sheet, columns, totals)

	return sheet.content()


def _append_total(sheet, columns, totals):
	# Rate tidak dijumlahkan: totalnya tidak punya arti.
	summed = [col for col in columns if col["fieldtype"] == "Currency"]
	first_number = next(
		(idx for idx, col in enumerate(columns, start=1) if col in summed), len(columns)
	)

	row = [None] * len(columns)
	row[0] = _("Total")
	for idx, col in enumerate(columns):
		if col in summed:
			row[idx] = flt(totals.get(col["fieldname"]))

	sheet.row(row, fill=HEADER_FILL, bold=True, merge=(1, max(1, first_number - 1)), align="right")


def _cell_value(row, col):
	value = row.get(col["fieldname"])
	if value is None:
		return None
	if col["fieldtype"] == "Date":
		return format_date(value)
	if col["fieldtype"] in NUMERIC_FIELDTYPES:
		return flt(value)
	return value
