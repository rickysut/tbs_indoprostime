# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

"""Register Payment Voucher.

Padanan FoxPro `Form/pv_reg.scx` ("LIST OF PAYMENT VOUCHER", repvar
Pvreg_sum.Frx / Pvreg_det.Frx). Filternya di sana: nomor PV awal-akhir,
tanggal awal-akhir, divisi, dan pilihan Summary/Detail.

Rentang nomor PV tidak ditiru: di FoxPro tabel PV dipecah per divisi
(`<DIV>PV`) dengan nomor berurut per divisi, sehingga "start no - end no"
berguna di sana. Di ERPNext nomornya satu seri global (TR/PV naming series),
jadi rentang tanggal + divisi sudah menggantikan fungsinya.

Status disetarakan dengan docstatus: FoxPro pv_reg tidak menyaring posted,
tapi ERPNext menyimpan draft dan dokumen batal di tabel yang sama, jadi
tanpa filter ini angkanya tidak bisa dibandingkan dengan jurnal.
"""

import frappe
from frappe import _
from frappe.utils import flt, format_date

from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet

NUMERIC_FIELDTYPES = ("Currency", "Float", "Int")

DOCSTATUS_BY_STATUS = {"Draft": 0, "Submitted": 1, "Cancelled": 2}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	vouchers = _get_vouchers(filters)

	if filters.view == "Detail":
		return _get_detail_columns(), _build_detail_rows(vouchers)

	return _get_columns(), _build_rows(vouchers)


def _get_vouchers(filters):
	conditions = ["pv.transaction_date >= %(from_date)s", "pv.transaction_date <= %(to_date)s"]

	if filters.division:
		conditions.append("pv.division = %(division)s")
	if filters.staff:
		conditions.append("pv.staff = %(staff)s")
	if filters.supplier:
		conditions.append("pv.supplier = %(supplier)s")

	if filters.status:
		conditions.append("pv.docstatus = %(docstatus)s")
		filters.docstatus = DOCSTATUS_BY_STATUS[filters.status]
	else:
		conditions.append("pv.docstatus < 2")

	return frappe.db.sql(
		f"""
		select
			pv.name, pv.transaction_date, pv.division, pv.division_name, pv.staff,
			pv.staff_name, pv.supplier, pv.currency, pv.exchange_rate, pv.gl_tr,
			pv.total_amount, pv.docstatus
		from `tabPayment Voucher` pv
		where {" and ".join(conditions)}
		order by pv.division, pv.transaction_date, pv.name
		""",
		filters,
		as_dict=True,
	)


def _status(voucher):
	return {0: _("Draft"), 1: _("Submitted"), 2: _("Cancelled")}[voucher.docstatus]


def _build_rows(vouchers):
	suppliers = _get_supplier_names([pv.supplier for pv in vouchers if pv.supplier])

	return [
		{
			"division": pv.division,
			"payment_voucher": pv.name,
			"transaction_date": pv.transaction_date,
			"staff": pv.staff,
			"staff_name": pv.staff_name,
			"supplier": pv.supplier,
			"supplier_name": suppliers.get(pv.supplier),
			"currency": pv.currency,
			"exchange_rate": flt(pv.exchange_rate),
			"total_amount": flt(pv.total_amount),
			"gl_tr": pv.gl_tr,
			"status": _status(pv),
		}
		for pv in vouchers
	]


def _build_detail_rows(vouchers):
	"""Satu baris per baris PV; nomor PV hanya di baris pertamanya.

	Sama dengan Pvreg_det.Frx yang memakai group band per `number`.
	"""
	if not vouchers:
		return []

	by_parent = _get_items([pv.name for pv in vouchers])
	rows = []

	for pv in vouchers:
		items = by_parent.get(pv.name) or []
		for position, item in enumerate(items):
			first = position == 0
			rows.append(
				{
					"division": pv.division if first else None,
					"payment_voucher": pv.name if first else None,
					"transaction_date": pv.transaction_date if first else None,
					"staff": pv.staff if first else None,
					"supplier": pv.supplier if first else None,
					"status": _status(pv) if first else None,
					"temporary_receipt": item.temporary_receipt,
					"job_no": item.job_no,
					"sales_order": item.sales_order,
					"item_code": item.item_code,
					"description": item.description,
					"expense_account": item.expense_account,
					"cost": flt(item.cost),
				}
			)

	return rows


def _get_items(names):
	items = frappe.db.sql(
		"""
		select
			parent, idx, temporary_receipt, sales_order, item_code, description,
			expense_account, cost, job_no
		from `tabPayment Voucher Item`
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


def _get_supplier_names(suppliers):
	if not suppliers:
		return {}

	rows = frappe.db.get_all(
		"Supplier",
		filters={"name": ["in", list(set(suppliers))]},
		fields=["name", "supplier_name"],
	)
	return {row.name: row.supplier_name for row in rows}


def _get_columns():
	return [
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 90},
		{"label": _("PV No"), "fieldname": "payment_voucher", "fieldtype": "Link", "options": "Payment Voucher", "width": 140},
		{"label": _("Date"), "fieldname": "transaction_date", "fieldtype": "Date", "width": 95},
		{"label": _("Staff"), "fieldname": "staff", "fieldtype": "Link", "options": "Employee", "width": 110},
		{"label": _("Staff Name"), "fieldname": "staff_name", "fieldtype": "Data", "width": 150},
		{"label": _("Supplier"), "fieldname": "supplier", "fieldtype": "Link", "options": "Supplier", "width": 120},
		{"label": _("Supplier Name"), "fieldname": "supplier_name", "fieldtype": "Data", "width": 180},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "width": 80},
		{"label": _("Rate"), "fieldname": "exchange_rate", "fieldtype": "Float", "width": 90},
		{"label": _("Total"), "fieldname": "total_amount", "fieldtype": "Currency", "width": 140},
		{"label": _("GL TR"), "fieldname": "gl_tr", "fieldtype": "Link", "options": "Account", "width": 180},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 90},
	]


def _get_detail_columns():
	return [
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 90},
		{"label": _("PV No"), "fieldname": "payment_voucher", "fieldtype": "Link", "options": "Payment Voucher", "width": 140},
		{"label": _("Date"), "fieldname": "transaction_date", "fieldtype": "Date", "width": 95},
		{"label": _("Staff"), "fieldname": "staff", "fieldtype": "Link", "options": "Employee", "width": 110},
		{"label": _("Supplier"), "fieldname": "supplier", "fieldtype": "Link", "options": "Supplier", "width": 120},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 90},
		{"label": _("TR No"), "fieldname": "temporary_receipt", "fieldtype": "Link", "options": "Temporary Receipt", "width": 140},
		{"label": _("Job No"), "fieldname": "job_no", "fieldtype": "Data", "width": 110},
		{"label": _("Sales Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 140},
		{"label": _("Item"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 120},
		{"label": _("Description"), "fieldname": "description", "fieldtype": "Data", "width": 220},
		{"label": _("Expense Account"), "fieldname": "expense_account", "fieldtype": "Link", "options": "Account", "width": 180},
		{"label": _("Cost"), "fieldname": "cost", "fieldtype": "Currency", "width": 140},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Excel dengan kepala surat dan garis tabel, dipanggil dari tombol
	Export Excel di ipt___register_payment_voucher.js.
	"""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("Payment Voucher", "read", throw=True)
	frappe.permissions.can_export("Payment Voucher", raise_exception=True)

	columns, data = execute(filters)
	name = _("Register Payment Voucher")
	provide_binary_file(name, "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	# lebar kolom report dalam pixel; satuan Excel kira-kira satu karakter per 7 pixel
	sheet = XlsxSheet(
		"Register Payment Voucher", [max(9, int(col["width"] / 7)) for col in columns]
	)

	sheet.heading(_("Register Payment Voucher"))
	sheet.meta(_("Period"), f"{format_date(filters.from_date)} - {format_date(filters.to_date)}")
	sheet.meta(_("Division"), filters.division or _("All"))
	sheet.meta(_("Staff"), filters.staff or _("All"))
	sheet.meta(_("Supplier"), filters.supplier or _("All"))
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
