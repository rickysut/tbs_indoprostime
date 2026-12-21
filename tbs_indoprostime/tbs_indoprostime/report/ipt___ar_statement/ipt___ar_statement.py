# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

"""AR Statement.

Padanan FoxPro `Form/arstatement.scx` ("AR Statements") sekaligus
`Form/ar_statement.scx` ("AR Statements per Division"). Keduanya laporan yang
sama; `ar_statement` cuma menambah filter Division dan Currency, jadi di sini
keduanya jadi satu report dengan dua filter itu.

Pecahan nilainya mengikuti kolom `invoice.DBF`:

	amount_sub = net_total
	amount_vat = PPN                     (lihat utils/sales_tax.get_ppn)
	amount_pph = custom_pph_amount
	amount_mat = custom_materai_amount
	amount_tot = (sub + vat + mat) - pph  = grand_total
	amount_pay = grand_total - outstanding_amount
	amount_bal = outstanding_amount

Opsi `Recalculate ? = Yes` di FoxPro sengaja tidak ditiru: di sana laporan
menulis ulang kolom `amount_*` ke tabel invoice, sedangkan di ERPNext nilainya
sudah dijaga Sales Invoice sendiri. Lihat `foxpro/ar-ap-statement.md` §4.
"""

import frappe
from frappe import _
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.utils.sales_tax import get_ppn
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
		"si.docstatus = 1",
		"si.posting_date >= %(from_date)s",
		"si.posting_date <= %(to_date)s",
	]

	if filters.company:
		conditions.append("si.company = %(company)s")
	if filters.customer:
		conditions.append("si.customer = %(customer)s")
	if filters.division:
		conditions.append("si.custom_division = %(division)s")
	if filters.currency:
		conditions.append("si.currency = %(currency)s")

	return frappe.db.sql(
		"""
		SELECT
			si.name, si.posting_date, si.due_date, si.customer, si.customer_name,
			si.custom_division, si.custom_customer_order, si.currency,
			si.conversion_rate, si.net_total, si.total_taxes_and_charges,
			si.custom_pph_amount, si.custom_materai_amount, si.grand_total,
			si.outstanding_amount
		FROM `tabSales Invoice` si
		WHERE {conditions}
		ORDER BY si.customer, si.posting_date, si.name
		""".format(conditions=" AND ".join(conditions)),
		filters,
		as_dict=True,
	)


def _amounts(invoice):
	"""Pecahan nilai satu invoice, dalam valas invoice itu sendiri."""
	paid = flt(invoice.grand_total) - flt(invoice.outstanding_amount)
	return {
		"amount_sub": flt(invoice.net_total),
		"amount_vat": flt(get_ppn(invoice)),
		"amount_pph": flt(invoice.custom_pph_amount),
		"amount_mat": flt(invoice.custom_materai_amount),
		"amount_tot": flt(invoice.grand_total),
		"amount_pay": paid,
		"amount_bal": flt(invoice.outstanding_amount),
	}


def _build_detail_rows(invoices):
	return [
		{
			"posting_date": invoice.posting_date,
			"invoice": invoice.name,
			"due_date": invoice.due_date,
			"customer": invoice.customer,
			"customer_name": invoice.customer_name,
			"division": invoice.custom_division,
			"sales_order": invoice.custom_customer_order,
			"currency": invoice.currency,
			"conversion_rate": flt(invoice.conversion_rate),
			**_amounts(invoice),
		}
		for invoice in invoices
	]


def _build_summary_rows(invoices):
	"""Satu baris per customer per valas.

	Valas ikut jadi kunci karena nilai beda valas tidak boleh dijumlahkan;
	FoxPro menghindarinya lewat filter Currency di `ar_statement`.
	"""
	grouped = {}
	for invoice in invoices:
		key = (invoice.customer, invoice.currency)
		row = grouped.setdefault(
			key,
			{
				"customer": invoice.customer,
				"customer_name": invoice.customer_name,
				"currency": invoice.currency,
				"invoices": 0,
				"amount_sub": 0.0,
				"amount_vat": 0.0,
				"amount_pph": 0.0,
				"amount_mat": 0.0,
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
		{"label": _("VAT"), "fieldname": "amount_vat", "fieldtype": "Currency", "options": "currency", "width": 110},
		{"label": _("PPh 23"), "fieldname": "amount_pph", "fieldtype": "Currency", "options": "currency", "width": 110},
		{"label": _("Stamp Duty"), "fieldname": "amount_mat", "fieldtype": "Currency", "options": "currency", "width": 110},
		{"label": _("Total"), "fieldname": "amount_tot", "fieldtype": "Currency", "options": "currency", "width": 130},
		{"label": _("Paid"), "fieldname": "amount_pay", "fieldtype": "Currency", "options": "currency", "width": 130},
		{"label": _("Balance"), "fieldname": "amount_bal", "fieldtype": "Currency", "options": "currency", "width": 130},
	]


def _get_detail_columns():
	return [
		{"label": _("Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 100},
		{"label": _("Invoice"), "fieldname": "invoice", "fieldtype": "Link", "options": "Sales Invoice", "width": 140},
		{"label": _("Due Date"), "fieldname": "due_date", "fieldtype": "Date", "width": 100},
		{"label": _("Customer"), "fieldname": "customer", "fieldtype": "Link", "options": "Customer", "width": 120},
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 180},
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 90},
		{"label": _("Sales Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 140},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "width": 80},
		{"label": _("Rate"), "fieldname": "conversion_rate", "fieldtype": "Float", "width": 90},
		*_amount_columns(),
	]


def _get_summary_columns():
	return [
		{"label": _("Customer"), "fieldname": "customer", "fieldtype": "Link", "options": "Customer", "width": 120},
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 220},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "width": 80},
		{"label": _("Invoices"), "fieldname": "invoices", "fieldtype": "Int", "width": 80},
		*_amount_columns(),
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Export Excel di ipt___ar_statement.js."""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("Sales Invoice", "read", throw=True)
	frappe.permissions.can_export("Sales Invoice", raise_exception=True)

	columns, data = execute(filters)
	name = _("AR Statement")
	provide_binary_file(name, "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	sheet = XlsxSheet(_("AR Statement"), [col.get("width", 100) / 8 for col in columns])
	sheet.heading(_("AR Statement"))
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
