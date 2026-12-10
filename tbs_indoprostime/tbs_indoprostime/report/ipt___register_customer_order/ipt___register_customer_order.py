# Copyright (c) 2026, Team ERP and contributors
# For license information, please see license.txt

"""Register Customer Order.

Padanan SO Report FoxPro (`so_reg.scx`, lihat foxpro/so-report-foxpro.md §3.1).
Di FoxPro report ini disalin per cabang dan dikirimi divisi sebagai parameter;
di sini keduanya cukup jadi filter.

Nilai jual dan biaya dihitung sama dengan CustomSalesOrder.get_order_profit():
amount * kurs jual dan custom_total_cost * kurs beli, per baris.
"""

import frappe
from frappe import _
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.utils.accounting import get_asset_cost_items

INVOICE_STATUS_NOT = "Not Invoiced"
INVOICE_STATUS_PARTLY = "Partly Invoiced"
INVOICE_STATUS_FULL = "Invoiced"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	orders = _get_orders(filters)
	totals = _get_item_totals(orders)
	data = _build_rows(orders, totals, filters)
	return _get_columns(), data


def _get_orders(filters):
	conditions = ["so.docstatus < 2"]

	if filters.from_date:
		conditions.append("so.transaction_date >= %(from_date)s")
	if filters.to_date:
		conditions.append("so.transaction_date <= %(to_date)s")
	if filters.division:
		conditions.append("so.custom_division = %(division)s")
	if filters.branch:
		conditions.append("so.custom_branch = %(branch)s")
	if filters.customer:
		conditions.append("so.customer = %(customer)s")

	# Open / Posted / Void mengikuti FoxPro "Data selected".
	# Posted = SO sudah di-submit; Void = draft yang dibatalkan.
	if filters.status == "Open":
		conditions.append("so.docstatus = 0")
		conditions.append("IFNULL(so.custom_voided, '') = ''")
	elif filters.status == "Posted":
		conditions.append("so.docstatus = 1")
	elif filters.status == "Void":
		conditions.append("IFNULL(so.custom_voided, '') != ''")

	return frappe.db.sql(
		"""
		SELECT
			so.name, so.transaction_date, so.po_no, so.customer, so.customer_name,
			so.custom_division, so.custom_branch, so.custom_sales,
			so.custom_origin, so.custom_destination,
			so.custom_mawb, so.custom_mbl, so.custom_hawb, so.custom_hbl,
			so.custom_chgbl_weight, so.custom_valas, so.currency,
			so.docstatus, so.custom_posted, so.custom_voided, so.company
		FROM `tabSales Order` so
		WHERE {conditions}
		ORDER BY so.transaction_date, so.name
		""".format(conditions=" AND ".join(conditions)),
		filters,
		as_dict=True,
	)


def _get_item_totals(orders):
	"""Nilai jual, biaya, dan jumlah baris yang sudah diinvoice, per Sales Order.

	Baris yang akun biayanya bertipe Aset (container deposit) tidak ikut dihitung ke
	Revenue dan Cost, mengikuti filter `left(glcogs,1) # '1'` di FoxPro. Baris itu
	tetap dihitung di Invoice Status, karena tetap harus ditagih.
	"""
	if not orders:
		return {}

	items = frappe.get_all(
		"Sales Order Item",
		filters={"parent": ["in", [d.name for d in orders]]},
		fields=[
			"parent",
			"item_code",
			"amount",
			"custom_total_cost",
			"custom_kurs",
			"custom_kurs_jual",
			"custom_customer_invoice",
		],
	)

	item_codes = [d.item_code for d in items]
	deposit_items = set()
	for company in {d.company for d in orders if d.company}:
		deposit_items |= get_asset_cost_items(item_codes, company)

	totals = {}
	for row in items:
		total = totals.setdefault(
			row.parent,
			frappe._dict(revenue=0, cogs=0, total_rows=0, invoiced_rows=0, invoices=[]),
		)
		total.total_rows += 1
		if row.custom_customer_invoice:
			total.invoiced_rows += 1
			if row.custom_customer_invoice not in total.invoices:
				total.invoices.append(row.custom_customer_invoice)

		if row.item_code in deposit_items:
			continue
		total.revenue += flt(row.amount) * (flt(row.custom_kurs_jual) or 1)
		total.cogs += flt(row.custom_total_cost) * (flt(row.custom_kurs) or 1)

	for total in totals.values():
		total.invoices = ", ".join(sorted(total.invoices))
	return totals


def _invoice_status(total):
	if not total or not total.total_rows:
		return ""
	if not total.invoiced_rows:
		return INVOICE_STATUS_NOT
	if total.invoiced_rows >= total.total_rows:
		return INVOICE_STATUS_FULL
	return INVOICE_STATUS_PARTLY


def _order_status(order):
	if order.custom_voided:
		return "Void"
	if order.docstatus == 1:
		return "Posted"
	return "Open"


def _build_rows(orders, totals, filters):
	data = []
	for order in orders:
		total = totals.get(order.name) or frappe._dict()
		invoice_status = _invoice_status(total)
		if filters.invoice_status and invoice_status != filters.invoice_status:
			continue

		revenue = flt(total.revenue)
		cogs = flt(total.cogs)
		data.append(
			{
				"division": order.custom_division,
				"branch": order.custom_branch,
				"sales_order": order.name,
				"transaction_date": order.transaction_date,
				"job_no": order.po_no,
				"customer": order.customer,
				"customer_name": order.customer_name,
				"sales_person": order.custom_sales,
				"master_no": order.custom_mawb or order.custom_mbl,
				"house_no": order.custom_hawb or order.custom_hbl,
				"origin": order.custom_origin,
				"destination": order.custom_destination,
				"chargeable_weight": flt(order.custom_chgbl_weight),
				"valas": order.custom_valas or order.currency,
				"revenue": revenue,
				"cogs": cogs,
				"profit": revenue - cogs,
				"status": _order_status(order),
				"invoice_status": invoice_status,
				"customer_invoice": total.invoices,
			}
		)
	return data


def _get_columns():
	return [
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 80},
		{"label": _("Branch"), "fieldname": "branch", "fieldtype": "Link", "options": "Branch", "width": 90},
		{"label": _("Customer Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 140},
		{"label": _("Date"), "fieldname": "transaction_date", "fieldtype": "Date", "width": 95},
		{"label": _("Job No"), "fieldname": "job_no", "fieldtype": "Data", "width": 110},
		{"label": _("Customer"), "fieldname": "customer", "fieldtype": "Link", "options": "Customer", "width": 120},
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 180},
		{"label": _("Sales"), "fieldname": "sales_person", "fieldtype": "Data", "width": 90},
		{"label": _("Master No"), "fieldname": "master_no", "fieldtype": "Data", "width": 120},
		{"label": _("House No"), "fieldname": "house_no", "fieldtype": "Data", "width": 120},
		{"label": _("Origin"), "fieldname": "origin", "fieldtype": "Data", "width": 90},
		{"label": _("Destination"), "fieldname": "destination", "fieldtype": "Data", "width": 90},
		{"label": _("Chg Wgt"), "fieldname": "chargeable_weight", "fieldtype": "Float", "width": 85},
		{"label": _("Valas"), "fieldname": "valas", "fieldtype": "Link", "options": "Currency", "width": 70},
		{"label": _("Revenue"), "fieldname": "revenue", "fieldtype": "Currency", "width": 120},
		{"label": _("Cost"), "fieldname": "cogs", "fieldtype": "Currency", "width": 120},
		{"label": _("Profit"), "fieldname": "profit", "fieldtype": "Currency", "width": 120},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 80},
		{"label": _("Invoice Status"), "fieldname": "invoice_status", "fieldtype": "Data", "width": 110},
		{"label": _("Customer Invoice"), "fieldname": "customer_invoice", "fieldtype": "Data", "width": 160},
	]
