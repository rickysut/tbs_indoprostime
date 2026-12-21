# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

"""AP Statement.

Padanan FoxPro `Form/apstatement.scx` ("AP Statements").

Pecahan nilainya mengikuti `vinvoice.scx`, yang memilah tiap baris biaya menjadi
tiga keranjang lalu menjumlahkannya:

	amount_pph = baris PPh 23          -> custom_pph_amount
	amount_vat = baris VAT             -> total_taxes_and_charges
	amount_sub = baris selain keduanya -> net_total - custom_pph_amount
	amount_tot = ketiganya             -> grand_total
	amount_pay = grand_total - outstanding_amount
	amount_bal = outstanding_amount

PPh di sisi AP bukan pajak yang dipotong melainkan baris biaya, jadi nilainya
ikut di dalam `net_total` dan harus dikeluarkan dari Subtotal supaya
Subtotal + PPh + VAT = Total seperti di FoxPro.

View ketiga di FoxPro, "Per Page" (`ApState_Page.frx`), belum dibuat — bedanya
dengan Detail masih menunggu penjelasan user.
"""

import frappe
from frappe import _
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet

NUMERIC_FIELDTYPES = ("Currency", "Float", "Int")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	invoices = _get_invoices(filters)

	if filters.view == "Detail":
		return _get_detail_columns(), _build_detail_rows(invoices)

	return _get_summary_columns(), _build_summary_rows(invoices)


def _get_invoices(filters):
	conditions = [
		"pi.docstatus = 1",
		"pi.posting_date >= %(from_date)s",
		"pi.posting_date <= %(to_date)s",
	]

	if filters.company:
		conditions.append("pi.company = %(company)s")
	if filters.supplier:
		conditions.append("pi.supplier = %(supplier)s")
	if filters.division:
		conditions.append("pi.custom_division = %(division)s")
	if filters.currency:
		conditions.append("pi.currency = %(currency)s")

	return frappe.db.sql(
		"""
		SELECT
			pi.name, pi.posting_date, pi.due_date, pi.supplier, pi.supplier_name,
			pi.custom_division, pi.bill_no, pi.currency, pi.conversion_rate,
			pi.net_total, pi.custom_pph_amount, pi.total_taxes_and_charges,
			pi.grand_total, pi.outstanding_amount
		FROM `tabPurchase Invoice` pi
		WHERE {conditions}
		ORDER BY pi.supplier, pi.posting_date, pi.name
		""".format(conditions=" AND ".join(conditions)),
		filters,
		as_dict=True,
	)


def _amounts(invoice):
	"""Pecahan nilai satu invoice, dalam valas invoice itu sendiri."""
	return {
		"amount_sub": flt(invoice.net_total) - flt(invoice.custom_pph_amount),
		"amount_pph": flt(invoice.custom_pph_amount),
		"amount_tax": flt(invoice.total_taxes_and_charges),
		"amount_tot": flt(invoice.grand_total),
		"amount_pay": flt(invoice.grand_total) - flt(invoice.outstanding_amount),
		"amount_bal": flt(invoice.outstanding_amount),
	}


def _build_detail_rows(invoices):
	return [
		{
			"posting_date": invoice.posting_date,
			"invoice": invoice.name,
			"bill_no": invoice.bill_no,
			"due_date": invoice.due_date,
			"supplier": invoice.supplier,
			"supplier_name": invoice.supplier_name,
			"division": invoice.custom_division,
			"currency": invoice.currency,
			"conversion_rate": flt(invoice.conversion_rate),
			**_amounts(invoice),
		}
		for invoice in invoices
	]


def _build_summary_rows(invoices):
	"""Satu baris per vendor per valas; nilai beda valas tidak dijumlahkan."""
	grouped = {}
	for invoice in invoices:
		key = (invoice.supplier, invoice.currency)
		row = grouped.setdefault(
			key,
			{
				"supplier": invoice.supplier,
				"supplier_name": invoice.supplier_name,
				"currency": invoice.currency,
				"invoices": 0,
				"amount_sub": 0.0,
				"amount_pph": 0.0,
				"amount_tax": 0.0,
				"amount_tot": 0.0,
				"amount_pay": 0.0,
				"amount_bal": 0.0,
			},
		)
		row["invoices"] += 1
		for field, value in _amounts(invoice).items():
			row[field] += value

	return list(grouped.values())


def _amount_columns():
	return [
		{"label": _("Subtotal"), "fieldname": "amount_sub", "fieldtype": "Currency", "options": "currency", "width": 120},
		{"label": _("PPh 23"), "fieldname": "amount_pph", "fieldtype": "Currency", "options": "currency", "width": 110},
		{"label": _("VAT"), "fieldname": "amount_tax", "fieldtype": "Currency", "options": "currency", "width": 110},
		{"label": _("Total"), "fieldname": "amount_tot", "fieldtype": "Currency", "options": "currency", "width": 130},
		{"label": _("Paid"), "fieldname": "amount_pay", "fieldtype": "Currency", "options": "currency", "width": 130},
		{"label": _("Balance"), "fieldname": "amount_bal", "fieldtype": "Currency", "options": "currency", "width": 130},
	]


def _get_detail_columns():
	return [
		{"label": _("Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 100},
		{"label": _("Invoice"), "fieldname": "invoice", "fieldtype": "Link", "options": "Purchase Invoice", "width": 150},
		{"label": _("Supplier Invoice No"), "fieldname": "bill_no", "fieldtype": "Data", "width": 150},
		{"label": _("Due Date"), "fieldname": "due_date", "fieldtype": "Date", "width": 100},
		{"label": _("Supplier"), "fieldname": "supplier", "fieldtype": "Link", "options": "Supplier", "width": 120},
		{"label": _("Supplier Name"), "fieldname": "supplier_name", "fieldtype": "Data", "width": 180},
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 90},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "width": 80},
		{"label": _("Rate"), "fieldname": "conversion_rate", "fieldtype": "Float", "width": 90},
		*_amount_columns(),
	]


def _get_summary_columns():
	return [
		{"label": _("Supplier"), "fieldname": "supplier", "fieldtype": "Link", "options": "Supplier", "width": 120},
		{"label": _("Supplier Name"), "fieldname": "supplier_name", "fieldtype": "Data", "width": 220},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "width": 80},
		{"label": _("Invoices"), "fieldname": "invoices", "fieldtype": "Int", "width": 80},
		*_amount_columns(),
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Export Excel di ipt___ap_statement.js."""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("Purchase Invoice", "read", throw=True)
	frappe.permissions.can_export("Purchase Invoice", raise_exception=True)

	columns, data = execute(filters)
	name = _("AP Statement")
	provide_binary_file(name, "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	sheet = XlsxSheet(_("AP Statement"), [col.get("width", 100) / 8 for col in columns])
	sheet.heading(_("AP Statement"))
	sheet.meta(_("Period"), f"{filters.from_date} — {filters.to_date}")
	if filters.division:
		sheet.meta(_("Division"), filters.division)
	if filters.currency:
		sheet.meta(_("Currency"), filters.currency)
	sheet.blank()

	sheet.header([col["label"] for col in columns])
	totals = {}
	for row in data:
		sheet.row([_cell_value(col, row) for col in columns])
		for col in columns:
			if col["fieldtype"] in NUMERIC_FIELDTYPES:
				totals[col["label"]] = totals.get(col["label"], 0) + flt(row.get(col["fieldname"]))

	if data:
		_append_total(sheet, [col["label"] for col in columns], totals)

	return sheet.content()


def _append_total(sheet, labels, totals):
	first_number = next((idx for idx, label in enumerate(labels, start=1) if label in totals), len(labels))
	row = [_("Total")] + [totals.get(label, "") for label in labels[first_number - 1 :]]
	sheet.row(row, fill=HEADER_FILL, bold=True, merge=(1, max(1, first_number - 1)), align="right")


def _cell_value(col, row):
	value = row.get(col["fieldname"])
	if col["fieldtype"] in NUMERIC_FIELDTYPES:
		return flt(value)
	return value
