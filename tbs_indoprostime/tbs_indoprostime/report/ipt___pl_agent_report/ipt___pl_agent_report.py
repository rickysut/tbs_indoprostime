# Copyright (c) 2026, Team ERP and contributors
# For license information, please see license.txt

"""P/L Report per Agent.

Padanan P/L Report per Agent di FoxPro (`sopl_reg_agent.scx`, lihat
foxpro/so-report-foxpro.md §3.5). Laba rugi dikelompokkan per overseas agent, dan
di FoxPro hanya ada di divisi SI dan SC.

Aturan hitungnya sama dengan IPT - PL Report: baris berakun Aset (container deposit)
dan baris yang jual dan biayanya nol dibuang, lalu nilainya dipisah Rupiah / valas
menurut kursnya. Fungsinya dipakai bersama, bukan disalin.

Bedanya dengan filter Group By = Agent di IPT - PL Report: report ini dikunci ke SI
dan SC, dan punya rentang Agent seperti FoxPro.
"""

import frappe
from frappe import _
from frappe.utils import cstr, flt, format_date

from tbs_indoprostime.tbs_indoprostime.report.ipt___pl_report.ipt___pl_report import (
	get_order_pl_totals,
	get_partner_names,
)
from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet

# FoxPro hanya memasang report ini di dua divisi itu
AGENT_DIVISIONS = ("SI", "SC")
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

	# rentang agent, dibandingkan sebagai teks seperti di FoxPro
	if filters.from_agent:
		conditions.append("IFNULL(so.custom_overseas_agent, '') >= %(from_agent)s")
	if filters.to_agent:
		conditions.append("IFNULL(so.custom_overseas_agent, '') <= %(to_agent)s")

	if filters.status == "Open":
		conditions.append("so.docstatus = 0")
	elif filters.status == "Posted":
		conditions.append("so.docstatus = 1")

	return frappe.db.sql(
		"""
		SELECT
			so.name, so.custom_division, so.custom_branch, so.custom_overseas_agent,
			so.custom_chgbl_weight, so.company
		FROM `tabSales Order` so
		WHERE {conditions}
		ORDER BY so.custom_overseas_agent, so.name
		""".format(conditions=" AND ".join(conditions)),
		dict(filters, divisions=AGENT_DIVISIONS),
		as_dict=True,
	)


def _build_rows(orders, totals):
	groups = {}
	for order in orders:
		total = totals.get(order.name)
		# Customer Order tanpa baris tersisa tidak punya laba rugi untuk dilaporkan
		if not total:
			continue

		agent = order.custom_overseas_agent or ""
		group = groups.get(agent)
		if not group:
			group = groups[agent] = {
				"agent": agent,
				"agent_name": "",
				"orders": 0,
				"chargeable_weight": 0,
				"sell_idr": 0,
				"sell_valas": 0,
				"buy_idr": 0,
				"buy_valas": 0,
				"profit": 0,
			}
		group["orders"] += 1
		group["chargeable_weight"] += flt(order.custom_chgbl_weight)
		group["sell_idr"] += flt(total.sell_idr)
		group["sell_valas"] += flt(total.sell_valas)
		group["buy_idr"] += flt(total.buy_idr)
		group["buy_valas"] += flt(total.buy_valas)
		group["profit"] += flt(total.revenue) - flt(total.cogs)

	names = get_partner_names([agent for agent in groups if agent])
	for agent, group in groups.items():
		group["agent_name"] = names.get(agent) or (_("No Agent") if not agent else "")

	return sorted(groups.values(), key=lambda d: d["agent"])


def _get_columns():
	return [
		{"label": _("Agent"), "fieldname": "agent", "fieldtype": "Link", "options": "Business Partner", "width": 110},
		{"label": _("Agent Name"), "fieldname": "agent_name", "fieldtype": "Data", "width": 240},
		{"label": _("Orders"), "fieldname": "orders", "fieldtype": "Int", "width": 80},
		{"label": _("Chg Wgt"), "fieldname": "chargeable_weight", "fieldtype": "Float", "width": 100},
		{"label": _("Sell IDR"), "fieldname": "sell_idr", "fieldtype": "Currency", "width": 140},
		{"label": _("Sell Valas"), "fieldname": "sell_valas", "fieldtype": "Float", "width": 130},
		{"label": _("Buy IDR"), "fieldname": "buy_idr", "fieldtype": "Currency", "width": 140},
		{"label": _("Buy Valas"), "fieldname": "buy_valas", "fieldtype": "Float", "width": 130},
		{"label": _("Profit (IDR)"), "fieldname": "profit", "fieldtype": "Currency", "width": 145},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Export Excel, padanan "Excell File" di FoxPro (§3.5)."""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("Sales Order", "read", throw=True)
	frappe.permissions.can_export("Sales Order", raise_exception=True)

	columns = _get_columns()
	data = _get_data(filters)
	name = " ".join(
		part
		for part in ["PL Agent Report", filters.division, filters.from_date, filters.to_date]
		if part
	)
	provide_binary_file(name, "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	sheet = XlsxSheet("PL Agent Report", [max(9, int(col["width"] / 7)) for col in columns])

	sheet.heading(_("Profit and Loss per Agent"))
	sheet.meta(_("Period"), f"{format_date(filters.from_date)} - {format_date(filters.to_date)}")
	sheet.meta(_("Division"), filters.division or ", ".join(AGENT_DIVISIONS))
	sheet.meta(_("Branch"), filters.branch or _("All"))
	sheet.meta(
		_("Agent"),
		"{0} - {1}".format(filters.from_agent or _("All"), filters.to_agent or _("All")),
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
