# Copyright (c) 2026, Team ERP and contributors
# For license information, please see license.txt

"""P/L Report per Customer Order.

Padanan P/L Report per SO di FoxPro (`sopl_reg_export.scx`, `sopl_reg_import.scx`,
`sopl_reg.scx`; lihat foxpro/so-report-foxpro.md §3.3). Tiga berkas itu isinya sama,
hanya dibagi per arah (export / import / door) — di sini cukup filter Division.

Dua aturan hitung dari FoxPro, keduanya dipakai di sini:

	set filter to left(glcogs,1) # '1' and (amount # 0 or cost # 0)

1. Baris yang akun biayanya bertipe Aset dibuang — itu container deposit, bukan biaya.
2. Baris yang nilai jual dan biayanya dua-duanya nol dibuang.

Pemisahan IDR / valas mengikuti kursnya, bukan field valas, persis seperti FoxPro:

	msell_idr = iif(sodtl.arate = 1, sodtl.amount, 0)
	mbuy_idr  = iif(sodtl.rate  = 1, sodtl.cost,   0)

`arate` = kurs jual (custom_kurs_jual), `rate` = kurs beli (custom_kurs). Kurs 1
berarti Rupiah. Satu baris bisa jual Rupiah tapi beli valas, dan itu tetap terpisah.

Filter **Group By** membuat report ini sekaligus menggantikan dua report FoxPro lain
(lihat §7 di dokumen yang sama):

- `Agent`    -> P/L Report per Agent (`sopl_reg_agent.scx`, §3.5)
- `Division` -> P/L Summary lintas divisi (`sopl_reg_sum.scx`, §3.6)

P/L per Master tidak ikut di sini: sudah jadi report sendiri, IPT - PL Master Report.

Profit dihitung dalam Rupiah dengan rumus yang sama dengan
CustomSalesOrder.get_order_profit(), jadi angkanya sejalan dengan syarat POST.
"""

import frappe
from frappe import _
from frappe.utils import cstr, flt, format_date

from tbs_indoprostime.tbs_indoprostime.utils.accounting import get_asset_cost_items
from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet

GROUP_BY_ORDER = "Customer Order"
# Group By -> kolom Sales Order yang dipakai sebagai kunci ringkasan
GROUP_FIELDS = {"Agent": "custom_overseas_agent", "Division": "custom_division"}

SORT_BY = {
	"Date": "so.transaction_date, so.name",
	"Number": "so.name",
	"Customer": "so.customer, so.transaction_date, so.name",
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return _get_columns(filters), _get_data(filters)


def _get_data(filters):
	orders = _get_orders(filters)
	totals = get_order_pl_totals(orders)
	if _group_by(filters) == GROUP_BY_ORDER:
		return _build_rows(orders, totals)
	return _build_summary(orders, totals, _group_by(filters))


def _group_by(filters):
	return filters.group_by if filters.group_by in GROUP_FIELDS else GROUP_BY_ORDER


def _get_orders(filters):
	conditions = ["so.docstatus < 2", "IFNULL(so.custom_voided, '') = ''"]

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

	# "Data selected" FoxPro: VOID selalu dibuang di atas, sisanya Open / Posted
	if filters.status == "Open":
		conditions.append("so.docstatus = 0")
	elif filters.status == "Posted":
		conditions.append("so.docstatus = 1")

	return frappe.db.sql(
		"""
		SELECT
			so.name, so.transaction_date, so.custom_eta, so.po_no,
			so.customer, so.customer_name, so.custom_division, so.custom_branch,
			so.custom_exporter__shipper, so.custom_importer__consignee,
			so.custom_overseas_agent,
			so.custom_mawb, so.custom_mbl, so.custom_hawb, so.custom_hbl,
			so.custom_origin, so.custom_destination, so.custom_freight,
			so.custom_chgbl_weight, so.company
		FROM `tabSales Order` so
		WHERE {conditions}
		ORDER BY {order_by}
		""".format(
			conditions=" AND ".join(conditions),
			order_by=SORT_BY.get(filters.sort_by) or SORT_BY["Date"],
		),
		filters,
		as_dict=True,
	)


def get_order_pl_totals(orders):
	"""Nilai jual dan biaya per Sales Order, dipisah Rupiah dan valas.

	Dipakai juga IPT - PL Master Report supaya aturan buang barisnya satu versi.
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
		],
	)

	deposit_items = set()
	item_codes = [d.item_code for d in items]
	for company in {d.company for d in orders if d.company}:
		deposit_items |= get_asset_cost_items(item_codes, company)

	totals = {}
	for row in items:
		# FoxPro: left(glcogs,1) # '1' -- container deposit bukan biaya
		if row.item_code in deposit_items:
			continue

		amount = flt(row.amount)
		cost = flt(row.custom_total_cost)
		# FoxPro: amount # 0 or cost # 0
		if not amount and not cost:
			continue

		kurs_jual = flt(row.custom_kurs_jual) or 1
		kurs = flt(row.custom_kurs) or 1
		total = totals.setdefault(
			row.parent,
			frappe._dict(sell_idr=0, sell_valas=0, buy_idr=0, buy_valas=0, revenue=0, cogs=0),
		)

		if kurs_jual == 1:
			total.sell_idr += amount
		else:
			total.sell_valas += amount
		if kurs == 1:
			total.buy_idr += cost
		else:
			total.buy_valas += cost

		total.revenue += amount * kurs_jual
		total.cogs += cost * kurs

	return totals


def _build_rows(orders, totals):
	data = []
	for order in orders:
		total = totals.get(order.name)
		# SO yang semua barisnya terbuang tidak punya laba rugi untuk dilaporkan
		if not total:
			continue

		data.append(
			{
				"division": order.custom_division,
				"sales_order": order.name,
				"transaction_date": order.transaction_date,
				"eta": order.custom_eta,
				"customer_name": order.customer_name or order.customer,
				"shipper": order.custom_exporter__shipper,
				"consignee": order.custom_importer__consignee,
				"master_no": order.custom_mawb or order.custom_mbl,
				"house_no": order.custom_hawb or order.custom_hbl,
				"origin": order.custom_origin,
				"destination": order.custom_destination,
				"freight": order.custom_freight,
				"chargeable_weight": flt(order.custom_chgbl_weight),
				"sell_idr": flt(total.sell_idr),
				"sell_valas": flt(total.sell_valas),
				"buy_idr": flt(total.buy_idr),
				"buy_valas": flt(total.buy_valas),
				"profit": flt(total.revenue) - flt(total.cogs),
			}
		)
	return data


def _build_summary(orders, totals, group_by):
	"""Satu baris per Agent atau per Division."""
	field = GROUP_FIELDS[group_by]
	groups = {}
	for order in orders:
		total = totals.get(order.name)
		if not total:
			continue

		key = order.get(field) or ""
		group = groups.get(key)
		if not group:
			group = groups[key] = {
				"group_key": key,
				"group_name": "",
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

	if group_by == "Agent":
		names = get_partner_names([key for key in groups if key])
		for key, group in groups.items():
			group["group_name"] = names.get(key) or (_("No Agent") if not key else "")

	return sorted(groups.values(), key=lambda d: d["group_key"])


def get_partner_names(codes):
	"""Nama Business Partner per kode. Dipakai juga IPT - PL Agent Report."""
	if not codes:
		return {}
	rows = frappe.get_all(
		"Business Partner", filters={"name": ["in", codes]}, fields=["name", "partner_name"]
	)
	return {d.name: d.partner_name for d in rows}


def _summary_columns(group_by):
	if group_by == "Agent":
		key_column = {
			"label": _("Agent"),
			"fieldname": "group_key",
			"fieldtype": "Link",
			"options": "Business Partner",
			"width": 110,
		}
		columns = [key_column, {"label": _("Agent Name"), "fieldname": "group_name", "fieldtype": "Data", "width": 220}]
	else:
		columns = [
			{
				"label": _("Division"),
				"fieldname": "group_key",
				"fieldtype": "Link",
				"options": "Division",
				"width": 110,
			}
		]

	return columns + [
		{"label": _("Orders"), "fieldname": "orders", "fieldtype": "Int", "width": 80},
		{"label": _("Chg Wgt"), "fieldname": "chargeable_weight", "fieldtype": "Float", "width": 100},
		{"label": _("Sell IDR"), "fieldname": "sell_idr", "fieldtype": "Currency", "width": 140},
		{"label": _("Sell Valas"), "fieldname": "sell_valas", "fieldtype": "Float", "width": 130},
		{"label": _("Buy IDR"), "fieldname": "buy_idr", "fieldtype": "Currency", "width": 140},
		{"label": _("Buy Valas"), "fieldname": "buy_valas", "fieldtype": "Float", "width": 130},
		{"label": _("Profit (IDR)"), "fieldname": "profit", "fieldtype": "Currency", "width": 145},
	]


def _get_columns(filters=None):
	group_by = _group_by(frappe._dict(filters or {}))
	if group_by != GROUP_BY_ORDER:
		return _summary_columns(group_by)

	return [
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 75},
		{"label": _("Customer Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 135},
		{"label": _("Date"), "fieldname": "transaction_date", "fieldtype": "Date", "width": 90},
		{"label": _("ETA"), "fieldname": "eta", "fieldtype": "Date", "width": 90},
		{"label": _("Customer"), "fieldname": "customer_name", "fieldtype": "Data", "width": 170},
		{"label": _("Shipper"), "fieldname": "shipper", "fieldtype": "Link", "options": "Business Partner", "width": 140},
		{"label": _("Consignee"), "fieldname": "consignee", "fieldtype": "Link", "options": "Business Partner", "width": 140},
		{"label": _("Master No"), "fieldname": "master_no", "fieldtype": "Data", "width": 110},
		{"label": _("House No"), "fieldname": "house_no", "fieldtype": "Data", "width": 110},
		{"label": _("Origin"), "fieldname": "origin", "fieldtype": "Data", "width": 90},
		{"label": _("Destination"), "fieldname": "destination", "fieldtype": "Data", "width": 90},
		{"label": _("Freight"), "fieldname": "freight", "fieldtype": "Data", "width": 85},
		{"label": _("Chg Wgt"), "fieldname": "chargeable_weight", "fieldtype": "Float", "width": 85},
		{"label": _("Sell IDR"), "fieldname": "sell_idr", "fieldtype": "Currency", "width": 120},
		{"label": _("Sell Valas"), "fieldname": "sell_valas", "fieldtype": "Float", "width": 110},
		{"label": _("Buy IDR"), "fieldname": "buy_idr", "fieldtype": "Currency", "width": 120},
		{"label": _("Buy Valas"), "fieldname": "buy_valas", "fieldtype": "Float", "width": 110},
		{"label": _("Profit (IDR)"), "fieldname": "profit", "fieldtype": "Currency", "width": 125},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Export Excel, padanan "Excell File" di FoxPro (§3.3).

	Bedanya di FoxPro hasilnya dump mentah `export to ... type xls`; di sini ada
	kepala surat, garis, dan baris total.
	"""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("Sales Order", "read", throw=True)
	frappe.permissions.can_export("Sales Order", raise_exception=True)

	columns = _get_columns(filters)
	data = _get_data(filters)
	name = " ".join(
		part
		for part in ["PL Report", filters.division, filters.branch, filters.from_date, filters.to_date]
		if part
	)
	provide_binary_file(name, "xlsx", _build_workbook(filters, columns, data))


NUMERIC_FIELDTYPES = ("Currency", "Float", "Int")


def _build_workbook(filters, columns, data):
	sheet = XlsxSheet("PL Report", [max(9, int(col["width"] / 7)) for col in columns])

	sheet.heading(_("Profit and Loss per {0}").format(_group_by(filters)))
	sheet.meta(_("Period"), f"{format_date(filters.from_date)} - {format_date(filters.to_date)}")
	sheet.meta(_("Division"), filters.division or _("All"))
	sheet.meta(_("Branch"), filters.branch or _("All"))
	sheet.meta(_("Customer"), filters.customer or _("All"))
	sheet.meta(_("Data Selected"), filters.status or _("All"))
	sheet.meta(_("Group By"), _group_by(filters))
	sheet.meta(_("Sort By"), filters.sort_by or "Date")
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
