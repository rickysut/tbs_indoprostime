# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

"""AP Outstanding.

Padanan FoxPro `Form/ap_outstanding.scx` ("Outstanding Supplier"). Susunannya
sama dengan sisi AR: invoice yang masih bersisa, ditambah Deposit Entry vendor
yang `balance`-nya belum habis sebagai baris tersendiri.

Lihat `foxpro/ar-ap-statement.md` §3.
"""

import frappe
from frappe import _
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet

NUMERIC_FIELDTYPES = ("Currency", "Float", "Int")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	rows = _get_invoices(filters) + _get_deposits(filters)

	if filters.view == "Detail":
		rows.sort(key=lambda row: (row["supplier"] or "", row["posting_date"], row["reference"]))
		return _get_detail_columns(), rows

	return _get_summary_columns(), _build_summary_rows(rows)


def _get_invoices(filters):
	conditions = [
		"pi.docstatus = 1",
		"pi.posting_date >= %(from_date)s",
		"pi.posting_date <= %(to_date)s",
		"ROUND(pi.outstanding_amount, 2) != 0",
	]

	if filters.company:
		conditions.append("pi.company = %(company)s")
	if filters.supplier:
		conditions.append("pi.supplier = %(supplier)s")
	if filters.division:
		conditions.append("pi.custom_division = %(division)s")
	if filters.currency:
		conditions.append("pi.currency = %(currency)s")

	invoices = frappe.db.sql(
		"""
		SELECT
			pi.name, pi.posting_date, pi.due_date, pi.supplier, pi.supplier_name,
			pi.custom_division, pi.currency, pi.grand_total, pi.outstanding_amount
		FROM `tabPurchase Invoice` pi
		WHERE {conditions}
		""".format(conditions=" AND ".join(conditions)),
		filters,
		as_dict=True,
	)

	return [
		{
			"source": _("Invoice"),
			"reference": invoice.name,
			"reference_type": "Purchase Invoice",
			"posting_date": invoice.posting_date,
			"due_date": invoice.due_date,
			"supplier": invoice.supplier,
			"supplier_name": invoice.supplier_name,
			"division": invoice.custom_division,
			"currency": invoice.currency,
			"total": flt(invoice.grand_total),
			"outstanding": flt(invoice.outstanding_amount),
			"deposit": 0.0,
		}
		for invoice in invoices
	]


def _get_deposits(filters):
	"""Deposit Entry vendor yang belum habis terpakai."""
	conditions = [
		"de.docstatus = 1",
		"de.party_type = 'Supplier'",
		"de.posting_date >= %(from_date)s",
		"de.posting_date <= %(to_date)s",
		"ROUND(de.balance, 2) != 0",
	]

	if filters.company:
		conditions.append("de.company = %(company)s")
	if filters.supplier:
		conditions.append("de.party = %(supplier)s")
	if filters.division:
		conditions.append("de.division = %(division)s")
	if filters.currency:
		conditions.append("de.currency = %(currency)s")

	deposits = frappe.db.sql(
		"""
		SELECT
			de.name, de.posting_date, de.party, de.party_name, de.division,
			de.currency, de.instrument_amount, de.balance
		FROM `tabDeposit Entry` de
		WHERE {conditions}
		""".format(conditions=" AND ".join(conditions)),
		filters,
		as_dict=True,
	)

	return [
		{
			"source": _("Deposit"),
			"reference": deposit.name,
			"reference_type": "Deposit Entry",
			"posting_date": deposit.posting_date,
			"due_date": None,
			"supplier": deposit.party,
			"supplier_name": deposit.party_name,
			"division": deposit.division,
			"currency": deposit.currency,
			"total": flt(deposit.instrument_amount),
			"outstanding": 0.0,
			"deposit": flt(deposit.balance),
		}
		for deposit in deposits
	]


def _build_summary_rows(rows):
	"""Satu baris per vendor per valas; nilai beda valas tidak dijumlahkan."""
	grouped = {}
	for row in rows:
		key = (row["supplier"], row["currency"])
		summary = grouped.setdefault(
			key,
			{
				"supplier": row["supplier"],
				"supplier_name": row["supplier_name"],
				"currency": row["currency"],
				"invoices": 0,
				"outstanding": 0.0,
				"deposit": 0.0,
				"net_outstanding": 0.0,
			},
		)
		if row["reference_type"] == "Purchase Invoice":
			summary["invoices"] += 1
		summary["outstanding"] += row["outstanding"]
		summary["deposit"] += row["deposit"]
		summary["net_outstanding"] = summary["outstanding"] - summary["deposit"]

	return sorted(grouped.values(), key=lambda row: (row["supplier"] or "", row["currency"] or ""))


def _get_detail_columns():
	return [
		{"label": _("Type"), "fieldname": "source", "fieldtype": "Data", "width": 90},
		{"label": _("Reference"), "fieldname": "reference", "fieldtype": "Dynamic Link", "options": "reference_type", "width": 150},
		{"label": _("Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 100},
		{"label": _("Due Date"), "fieldname": "due_date", "fieldtype": "Date", "width": 100},
		{"label": _("Supplier"), "fieldname": "supplier", "fieldtype": "Link", "options": "Supplier", "width": 120},
		{"label": _("Supplier Name"), "fieldname": "supplier_name", "fieldtype": "Data", "width": 180},
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 90},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "width": 80},
		{"label": _("Total"), "fieldname": "total", "fieldtype": "Currency", "options": "currency", "width": 130},
		{"label": _("Outstanding"), "fieldname": "outstanding", "fieldtype": "Currency", "options": "currency", "width": 130},
		{"label": _("Deposit"), "fieldname": "deposit", "fieldtype": "Currency", "options": "currency", "width": 130},
	]


def _get_summary_columns():
	return [
		{"label": _("Supplier"), "fieldname": "supplier", "fieldtype": "Link", "options": "Supplier", "width": 120},
		{"label": _("Supplier Name"), "fieldname": "supplier_name", "fieldtype": "Data", "width": 220},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "width": 80},
		{"label": _("Invoices"), "fieldname": "invoices", "fieldtype": "Int", "width": 80},
		{"label": _("Outstanding"), "fieldname": "outstanding", "fieldtype": "Currency", "options": "currency", "width": 140},
		{"label": _("Deposit"), "fieldname": "deposit", "fieldtype": "Currency", "options": "currency", "width": 140},
		{"label": _("Net Outstanding"), "fieldname": "net_outstanding", "fieldtype": "Currency", "options": "currency", "width": 150},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Export Excel di ipt___ap_outstanding.js."""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("Purchase Invoice", "read", throw=True)
	frappe.permissions.can_export("Purchase Invoice", raise_exception=True)

	columns, data = execute(filters)
	name = _("AP Outstanding")
	provide_binary_file(name, "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	sheet = XlsxSheet(_("AP Outstanding"), [col.get("width", 100) / 8 for col in columns])
	sheet.heading(_("AP Outstanding"))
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
