# Copyright (c) 2026, Team ERP and contributors
# For license information, please see license.txt

"""P/L Report per Master.

Padanan P/L Report per Master di FoxPro (`sopl_reg_mawb.scx`, lihat
foxpro/so-report-foxpro.md §3.4). Laba rugi dikelompokkan per MAWB/MBL, bukan per
Customer Order, dan di FoxPro hanya ada di divisi SE, SI, dan SC.

Aturan hitungnya sama persis dengan IPT - PL Report: baris berakun Aset (container
deposit) dan baris yang jual dan biayanya nol dibuang, lalu nilainya dipisah
Rupiah / valas menurut kursnya. Fungsinya dipakai bersama, bukan disalin, supaya
tidak ada dua versi aturan.
"""

import frappe
from frappe import _
from frappe.utils import cstr, flt, format_date

from tbs_indoprostime.tbs_indoprostime.report.ipt___pl_report.ipt___pl_report import (
	get_order_pl_totals,
)
from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet

# FoxPro hanya memasang report ini di tiga divisi itu
MASTER_DIVISIONS = ("SE", "SI", "SC")
NO_MASTER = "(No Master)"
NUMERIC_FIELDTYPES = ("Currency", "Float", "Int")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return _get_columns(), _get_data(filters)


def _get_data(filters):
	orders = _get_orders(filters)
	return _build_rows(orders, get_order_pl_totals(orders))


def _get_orders(filters):
	conditions = [
		"so.docstatus < 2",
		"IFNULL(so.custom_voided, '') = ''",
		"so.custom_division IN %(divisions)s",
	]

	if filters.from_date:
		conditions.append("so.transaction_date >= %(from_date)s")
	if filters.to_date:
		conditions.append("so.transaction_date <= %(to_date)s")
	if filters.division:
		conditions.append("so.custom_division = %(division)s")
	if filters.branch:
		conditions.append("so.custom_branch = %(branch)s")

	# rentang MAWB/MBL, dibandingkan sebagai teks seperti di FoxPro
	if filters.from_master:
		conditions.append("IFNULL(NULLIF(so.custom_mbl, ''), so.custom_mawb) >= %(from_master)s")
	if filters.to_master:
		conditions.append("IFNULL(NULLIF(so.custom_mbl, ''), so.custom_mawb) <= %(to_master)s")

	if filters.status == "Open":
		conditions.append("so.docstatus = 0")
	elif filters.status == "Posted":
		conditions.append("so.docstatus = 1")

	return frappe.db.sql(
		"""
		SELECT
			so.name, so.transaction_date, so.custom_eta, so.customer, so.customer_name,
			so.custom_division, so.custom_branch, so.custom_mawb, so.custom_mbl,
			so.custom_origin, so.custom_destination, so.custom_chgbl_weight, so.company
		FROM `tabSales Order` so
		WHERE {conditions}
		ORDER BY so.custom_division, IFNULL(NULLIF(so.custom_mbl, ''), so.custom_mawb), so.transaction_date
		""".format(conditions=" AND ".join(conditions)),
		dict(filters, divisions=MASTER_DIVISIONS),
		as_dict=True,
	)


def _build_rows(orders, totals):
	groups = {}
	for order in orders:
		total = totals.get(order.name)
		# Customer Order tanpa baris tersisa tidak punya laba rugi untuk dilaporkan
		if not total:
			continue

		master = order.custom_mbl or order.custom_mawb or NO_MASTER
		key = (order.custom_division, master)
		group = groups.get(key)
		if not group:
			group = groups[key] = {
				"division": order.custom_division,
				"master_no": master,
				"transaction_date": order.transaction_date,
				"eta": order.custom_eta,
				"origin": order.custom_origin,
				"destination": order.custom_destination,
				"orders": 0,
				"sales_orders": [],
				"chargeable_weight": 0,
				"sell_idr": 0,
				"sell_valas": 0,
				"buy_idr": 0,
				"buy_valas": 0,
				"profit": 0,
			}

		# tanggal paling awal dipakai sebagai tanggal master
		if order.transaction_date and order.transaction_date < group["transaction_date"]:
			group["transaction_date"] = order.transaction_date
		if order.custom_eta and (not group["eta"] or order.custom_eta < group["eta"]):
			group["eta"] = order.custom_eta

		group["orders"] += 1
		group["sales_orders"].append(order.name)
		group["chargeable_weight"] += flt(order.custom_chgbl_weight)
		group["sell_idr"] += flt(total.sell_idr)
		group["sell_valas"] += flt(total.sell_valas)
		group["buy_idr"] += flt(total.buy_idr)
		group["buy_valas"] += flt(total.buy_valas)
		group["profit"] += flt(total.revenue) - flt(total.cogs)

	data = []
	for group in groups.values():
		group["sales_orders"] = ", ".join(group["sales_orders"])
		data.append(group)
	return data


def _get_columns():
	return [
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 75},
		{"label": _("Master No"), "fieldname": "master_no", "fieldtype": "Data", "width": 130},
		{"label": _("Date"), "fieldname": "transaction_date", "fieldtype": "Date", "width": 90},
		{"label": _("ETA"), "fieldname": "eta", "fieldtype": "Date", "width": 90},
		{"label": _("Origin"), "fieldname": "origin", "fieldtype": "Data", "width": 90},
		{"label": _("Destination"), "fieldname": "destination", "fieldtype": "Data", "width": 90},
		{"label": _("Orders"), "fieldname": "orders", "fieldtype": "Int", "width": 70},
		{"label": _("Customer Order"), "fieldname": "sales_orders", "fieldtype": "Data", "width": 220},
		{"label": _("Chg Wgt"), "fieldname": "chargeable_weight", "fieldtype": "Float", "width": 90},
		{"label": _("Sell IDR"), "fieldname": "sell_idr", "fieldtype": "Currency", "width": 120},
		{"label": _("Sell Valas"), "fieldname": "sell_valas", "fieldtype": "Float", "width": 110},
		{"label": _("Buy IDR"), "fieldname": "buy_idr", "fieldtype": "Currency", "width": 120},
		{"label": _("Buy Valas"), "fieldname": "buy_valas", "fieldtype": "Float", "width": 110},
		{"label": _("Profit (IDR)"), "fieldname": "profit", "fieldtype": "Currency", "width": 125},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Export Excel, padanan "Excell File" di FoxPro (§3.4)."""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("Sales Order", "read", throw=True)
	frappe.permissions.can_export("Sales Order", raise_exception=True)

	columns = _get_columns()
	data = _get_data(filters)
	name = " ".join(
		part
		for part in ["PL Master Report", filters.division, filters.from_date, filters.to_date]
		if part
	)
	provide_binary_file(name, "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	sheet = XlsxSheet("PL Master Report", [max(9, int(col["width"] / 7)) for col in columns])

	sheet.heading(_("Profit and Loss per Master"))
	sheet.meta(_("Period"), f"{format_date(filters.from_date)} - {format_date(filters.to_date)}")
	sheet.meta(_("Division"), filters.division or ", ".join(MASTER_DIVISIONS))
	sheet.meta(_("Branch"), filters.branch or _("All"))
	sheet.meta(
		_("Master No"),
		"{0} - {1}".format(filters.from_master or _("All"), filters.to_master or _("All")),
	)
	sheet.meta(_("Data Selected"), filters.status or _("All"))
	sheet.blank()
	sheet.header([col["label"] for col in columns])

	totals = {}
	for row in data:
		sheet.row([_cell_value(row, col) for col in columns])
		for col in columns:
			if col["fieldtype"] in NUMERIC_FIELDTYPES:
				totals[col["fieldname"]] = totals.get(col["fieldname"], 0) + flt(row.get(col["fieldname"]))

	if data:
		first_number = next(
			(idx for idx, col in enumerate(columns, start=1) if col["fieldtype"] in NUMERIC_FIELDTYPES),
			1,
		)
		row = [totals.get(col["fieldname"], "") for col in columns]
		row[0] = _("Total")
		for idx in range(1, first_number - 1):
			row[idx] = ""
		sheet.row(row, fill=HEADER_FILL, bold=True, merge=(1, max(1, first_number - 1)), align="right")

	return sheet.content()


def _cell_value(row, col):
	value = row.get(col["fieldname"])
	if value is None or value == "":
		return ""
	if col["fieldtype"] == "Date":
		return format_date(value)
	if col["fieldtype"] in NUMERIC_FIELDTYPES:
		return flt(value)
	return cstr(value)
