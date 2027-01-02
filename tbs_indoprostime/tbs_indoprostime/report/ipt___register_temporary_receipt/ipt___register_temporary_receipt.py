# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

"""Register Temporary Receipt.

Padanan FoxPro `Form/tr_reg.scx` ("Temporary Receipt Report", repvar
Tr_Sum.frx / Tr_Det.frx). Pilihan Summary/Detail di sana jadi filter `view`.

Status mengikuti enam kasus `do case` di tr_reg.scx CmdPrint.Click:

	Opened  empty(paid) and empty(posted) and empty(voided)
	Paid    not empty(paid) and empty(posted)
	PV      empty(posted) and Tr_PvSub('VAL') # 0
	Posted  not empty(posted) or not empty(c_paid)
	Cancel  not empty(c_paid)
	All     empty(voided)

FoxPro juga mengganti dasar tanggalnya: Opened dan All disaring dengan
`written`, sisanya dengan `paid`. Itu dipertahankan di sini lewat
_date_field(), dan dasar yang terpakai ikut dicetak di kepala Excel supaya
pemakai tahu kolom mana yang disaring.

Staff dan nomor TR disaring sebagai rentang, dan laporannya diurut per kode
staff, meniru `set order to staff` + `seek startname` + `while staff <= endname
for ntr >= startno and ntr <= endno`. Kode staff ada di
`Employee.employee_number`; lihat utils/report_filters.py.

Filter Division dan Branch di sini tambahan, bukan padanan: `txtDiv` di
tr_reg.scx cuma di-set 'ALL' waktu init dan tidak pernah masuk ekspresi
cetaknya, dan filter branch tidak ada sama sekali di form itu. Yang asli dari
FoxPro cuma Type (`prtype`, dari `coxTypes`).
"""

import frappe
from frappe import _
from frappe.utils import flt, format_date

from tbs_indoprostime.tbs_indoprostime.utils.report_filters import (
	range_label,
	staff_code,
	staff_range_label,
)
from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet

NUMERIC_FIELDTYPES = ("Currency", "Float", "Int")

# Status yang dasar tanggalnya paid_date, bukan transaction_date (tr_reg.scx).
PAID_BASIS_STATUS = ("Paid", "With PV", "Posted", "Cancelled")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	receipts = _get_receipts(filters)

	if filters.view == "Detail":
		return _get_detail_columns(), _build_detail_rows(receipts)

	return _get_columns(), _build_rows(receipts)


def _date_field(filters):
	"""FoxPro menyaring Paid/PV/Posted/Cancel dengan paid, sisanya dengan written."""
	if filters.status in PAID_BASIS_STATUS:
		return "IFNULL(tr.paid_date, tr.transaction_date)"
	return "tr.transaction_date"


def _get_receipts(filters):
	date_field = _date_field(filters)
	conditions = [f"{date_field} >= %(from_date)s", f"{date_field} <= %(to_date)s"]

	if filters.division:
		conditions.append("tr.division = %(division)s")
	if filters.branch:
		conditions.append("tr.branch = %(branch)s")
	if filters.tr_type:
		conditions.append("tr.tr_type = %(tr_type)s")

	# seek startname / while staff <= endname: rentang atas kode staff FoxPro.
	staff_from = staff_code(filters.staff_from)
	staff_to = staff_code(filters.staff_to)
	if staff_from:
		conditions.append("emp.employee_number >= %(staff_from_code)s")
	if staff_to:
		conditions.append("emp.employee_number <= %(staff_to_code)s")

	# for ntr >= startno and ntr <= endno: rentang nomor TR.
	if filters.tr_from:
		conditions.append("tr.name >= %(tr_from)s")
	if filters.tr_to:
		conditions.append("tr.name <= %(tr_to)s")

	# "With PV" = kasus PV di FoxPro: TR belum POST tapi sudah terpakai sebagian
	# oleh Payment Voucher. Tanpa status, FoxPro memakai `empty(voided)`.
	if filters.status == "Open":
		conditions.append("tr.status IN ('Draft', 'Unpaid')")
	elif filters.status == "With PV":
		conditions.append("tr.status NOT IN ('Posted', 'Cancelled', 'Void')")
		conditions.append("IFNULL(tr.total_pv, 0) != 0")
	elif filters.status:
		conditions.append("tr.status = %(status)s")
	else:
		conditions.append("tr.status != 'Void'")

	return frappe.db.sql(
		f"""
		select
			tr.name, tr.transaction_date, tr.division, tr.branch, tr.staff,
			tr.staff_name, emp.employee_number as staff_code,
			tr.tr_type, tr.sales_order, tr.job_no, tr.currency,
			tr.exchange_rate, tr.total_tr, tr.total_pv, tr.balance, tr.status,
			tr.paid_date, tr.posted_date, tr.cancel_date, tr.closing_no,
			tr.closed_by_pv
		from `tabTemporary Receipt` tr
		left join `tabEmployee` emp on emp.name = tr.staff
		where {" and ".join(conditions)}
		order by emp.employee_number, tr.name
		""",
		dict(filters, staff_from_code=staff_from, staff_to_code=staff_to),
		as_dict=True,
	)


def _build_rows(receipts):
	return [
		{
			"division": tr.division,
			"branch": tr.branch,
			"temporary_receipt": tr.name,
			"transaction_date": tr.transaction_date,
			"staff": tr.staff,
			"staff_code": tr.staff_code,
			"staff_name": tr.staff_name,
			"tr_type": tr.tr_type,
			"job_no": tr.job_no,
			"sales_order": tr.sales_order,
			"currency": tr.currency,
			"exchange_rate": flt(tr.exchange_rate),
			"total_tr": flt(tr.total_tr),
			"total_pv": flt(tr.total_pv),
			"balance": flt(tr.balance),
			"status": tr.status,
			"paid_date": tr.paid_date,
			"posted_date": tr.posted_date,
			"cancel_date": tr.cancel_date,
			"closed_by_pv": tr.closed_by_pv,
		}
		for tr in receipts
	]


def _build_detail_rows(receipts):
	"""Satu baris per baris TR, nomor TR hanya ditulis di baris pertamanya.

	Sama dengan Tr_Det.frx yang memakai group band per `ntr`.
	"""
	if not receipts:
		return []

	by_parent = _get_items([tr.name for tr in receipts])
	rows = []

	for tr in receipts:
		items = by_parent.get(tr.name) or []
		for position, item in enumerate(items):
			first = position == 0
			rows.append(
				{
					"division": tr.division if first else None,
					"temporary_receipt": tr.name if first else None,
					"transaction_date": tr.transaction_date if first else None,
					"staff": tr.staff if first else None,
					"staff_code": tr.staff_code if first else None,
					"staff_name": tr.staff_name if first else None,
					"status": tr.status if first else None,
					"item_code": item.item_code,
					"description": item.description,
					"job_no": tr.job_no if first else None,
					"tr_cost": flt(item.tr_cost),
					"pv_cost": flt(item.pv_cost),
					"item_balance": flt(item.tr_cost) - flt(item.pv_cost),
					"pv_no": item.pv_no,
					"pv_date": item.pv_date,
				}
			)

	return rows


def _get_items(names):
	items = frappe.db.sql(
		"""
		select parent, idx, item_code, description, tr_cost, pv_cost, pv_no, pv_date
		from `tabTemporary Receipt Item`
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
		{"label": _("Branch"), "fieldname": "branch", "fieldtype": "Link", "options": "Branch", "width": 90},
		{"label": _("TR No"), "fieldname": "temporary_receipt", "fieldtype": "Link", "options": "Temporary Receipt", "width": 140},
		{"label": _("Date"), "fieldname": "transaction_date", "fieldtype": "Date", "width": 95},
		{"label": _("Staff"), "fieldname": "staff", "fieldtype": "Link", "options": "Employee", "width": 110},
		{"label": _("Code"), "fieldname": "staff_code", "fieldtype": "Data", "width": 70},
		{"label": _("Staff Name"), "fieldname": "staff_name", "fieldtype": "Data", "width": 150},
		{"label": _("Type"), "fieldname": "tr_type", "fieldtype": "Data", "width": 80},
		{"label": _("Job No"), "fieldname": "job_no", "fieldtype": "Data", "width": 110},
		{"label": _("Sales Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 140},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "width": 80},
		{"label": _("Rate"), "fieldname": "exchange_rate", "fieldtype": "Float", "width": 90},
		{"label": _("Total TR"), "fieldname": "total_tr", "fieldtype": "Currency", "width": 130},
		{"label": _("Total PV"), "fieldname": "total_pv", "fieldtype": "Currency", "width": 130},
		{"label": _("Balance"), "fieldname": "balance", "fieldtype": "Currency", "width": 130},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 90},
		{"label": _("Paid"), "fieldname": "paid_date", "fieldtype": "Date", "width": 95},
		{"label": _("Posted"), "fieldname": "posted_date", "fieldtype": "Date", "width": 95},
		{"label": _("Cancelled"), "fieldname": "cancel_date", "fieldtype": "Date", "width": 95},
		{"label": _("Closed by PV"), "fieldname": "closed_by_pv", "fieldtype": "Link", "options": "Payment Voucher", "width": 140},
	]


def _get_detail_columns():
	return [
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 90},
		{"label": _("TR No"), "fieldname": "temporary_receipt", "fieldtype": "Link", "options": "Temporary Receipt", "width": 140},
		{"label": _("Date"), "fieldname": "transaction_date", "fieldtype": "Date", "width": 95},
		{"label": _("Staff"), "fieldname": "staff", "fieldtype": "Link", "options": "Employee", "width": 110},
		{"label": _("Code"), "fieldname": "staff_code", "fieldtype": "Data", "width": 70},
		{"label": _("Staff Name"), "fieldname": "staff_name", "fieldtype": "Data", "width": 150},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 90},
		{"label": _("Job No"), "fieldname": "job_no", "fieldtype": "Data", "width": 110},
		{"label": _("Item"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 120},
		{"label": _("Description"), "fieldname": "description", "fieldtype": "Data", "width": 220},
		{"label": _("TR Cost"), "fieldname": "tr_cost", "fieldtype": "Currency", "width": 130},
		{"label": _("PV Cost"), "fieldname": "pv_cost", "fieldtype": "Currency", "width": 130},
		{"label": _("Balance"), "fieldname": "item_balance", "fieldtype": "Currency", "width": 130},
		{"label": _("PV No"), "fieldname": "pv_no", "fieldtype": "Link", "options": "Payment Voucher", "width": 140},
		{"label": _("PV Date"), "fieldname": "pv_date", "fieldtype": "Date", "width": 95},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Excel dengan kepala surat dan garis tabel, dipanggil dari tombol
	Export Excel di ipt___register_temporary_receipt.js.
	"""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("Temporary Receipt", "read", throw=True)
	frappe.permissions.can_export("Temporary Receipt", raise_exception=True)

	columns, data = execute(filters)
	name = _("Register Temporary Receipt")
	provide_binary_file(name, "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	# lebar kolom report dalam pixel; satuan Excel kira-kira satu karakter per 7 pixel
	sheet = XlsxSheet(
		"Register Temporary Receipt", [max(9, int(col["width"] / 7)) for col in columns]
	)
	basis = (
		_("Paid Date") if filters.status in PAID_BASIS_STATUS else _("Transaction Date")
	)

	sheet.heading(_("Register Temporary Receipt"))
	sheet.meta(_("Period"), f"{format_date(filters.from_date)} - {format_date(filters.to_date)}")
	sheet.meta(_("Filtered On"), basis)
	sheet.meta(_("Division"), filters.division or _("All"))
	sheet.meta(_("Branch"), filters.branch or _("All"))
	sheet.meta(_("Staff"), staff_range_label(filters.staff_from, filters.staff_to))
	sheet.meta(_("TR No"), range_label(filters.tr_from, filters.tr_to))
	sheet.meta(_("Type"), filters.tr_type or _("All"))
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
