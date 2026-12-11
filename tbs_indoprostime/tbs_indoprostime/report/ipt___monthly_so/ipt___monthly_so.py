# Copyright (c) 2026, Team ERP and contributors
# For license information, please see license.txt

"""Monthly SO -- Sea Import.

Padanan SO Monthly Report FoxPro (`so_reg3.scx`, lihat foxpro/so-report-foxpro.md §3.2).
Hanya untuk divisi Sea Import; versi Door Export (`so_reg_de.scx`) tidak dibuat.

Beda dengan Register Customer Order: report ini satu pelanggan, satu periode, dan
barisnya baris Sales Order (FoxPro: `set skip to sodtl`), bukan satu baris per order.

Aturan yang diambil dari `cmdprint.Click` di so_reg3.scx:

- `sohdr.custcode = startco`  -> Customer wajib diisi, bukan rentang
- `empty(sohdr.voided)`       -> SO VOID selalu dibuang
- `set filter to amount#0 or cost#0` -> baris yang jual dan biayanya nol dibuang
- `fGantung()` (Data selected = Open) -> ada baris amount != 0 yang belum diinvoice
- `xrate = frate('USD')`      -> satu kurs untuk seluruh report, bisa ditimpa user

Baris container deposit (akun biaya bertipe Aset) TIDAK dibuang di sini. Yang
membuangnya di FoxPro hanya P/L Report (§3.3), bukan report bulanan ini.
"""

import frappe
from frappe import _
from frappe.utils import escape_html, flt, format_date

from tbs_indoprostime.tbs_indoprostime.overrides.sales_order import so_item_currency
from tbs_indoprostime.tbs_indoprostime.utils.accounting import get_company_currency
from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import GROUP_FILL, HEADER_FILL, XlsxSheet

DIVISION = "SI"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	orders = _get_orders(filters)
	data = _build_rows(orders, filters)
	return _get_columns(), data, _get_message(filters)


def _get_orders(filters):
	conditions = [
		"so.docstatus < 2",
		"so.custom_division = %(division)s",
		"IFNULL(so.custom_voided, '') = ''",
		"so.customer = %(customer)s",
		"so.transaction_date >= %(from_date)s",
		"so.transaction_date <= %(to_date)s",
	]
	if filters.branch:
		conditions.append("so.custom_branch = %(branch)s")

	return frappe.db.sql(
		"""
		SELECT
			so.name, so.transaction_date, so.po_no, so.customer, so.customer_name,
			so.custom_branch, so.custom_mbl, so.custom_hbl,
			so.custom_origin, so.custom_destination,
			so.custom_valas, so.currency, so.company
		FROM `tabSales Order` so
		WHERE {conditions}
		ORDER BY so.transaction_date, so.name
		""".format(conditions=" AND ".join(conditions)),
		dict(filters, division=DIVISION),
		as_dict=True,
	)


def _get_items(orders):
	items = frappe.get_all(
		"Sales Order Item",
		filters={"parent": ["in", [d.name for d in orders]]},
		fields=[
			"parent",
			"idx",
			"item_code",
			"item_name",
			"amount",
			"custom_total_cost",
			"custom_valas",
			"custom_kurs",
			"custom_kurs_jual",
			"custom_customer_invoice",
		],
		order_by="parent, idx",
	)

	by_order = {}
	for row in items:
		by_order.setdefault(row.parent, []).append(row)
	return by_order


def _is_open(rows):
	"""FGantung(): masih ada baris bernilai jual yang belum diinvoice."""
	return any(flt(row.amount) and not row.custom_customer_invoice for row in rows)


def _rates(order, row, filters, company_currency):
	"""Kurs jual dan kurs beli untuk satu baris.

	Kurs di filter menggantikan kurs per baris untuk baris valas saja, seperti
	`xrate` di FoxPro yang berlaku untuk seluruh report. Baris yang sudah dalam
	mata uang perusahaan tidak pernah dikonversi.
	"""
	if so_item_currency(order, row) == company_currency:
		return 1, 1

	rate = flt(filters.rate)
	if rate > 0:
		return rate, rate
	return flt(row.custom_kurs_jual) or 1, flt(row.custom_kurs) or 1


def _build_rows(orders, filters):
	if not orders:
		return []

	items = _get_items(orders)
	company_currency = get_company_currency(orders[0].company)

	data = []
	for order in orders:
		rows = items.get(order.name) or []
		if filters.status == "Open" and not _is_open(rows):
			continue

		for row in rows:
			amount = flt(row.amount)
			cost = flt(row.custom_total_cost)
			# FoxPro: set filter to amount#0 or cost#0
			if not amount and not cost:
				continue

			kurs_jual, kurs = _rates(order, row, filters, company_currency)
			amount_idr = amount * kurs_jual
			cost_idr = cost * kurs
			data.append(
				{
					# customer_name tidak punya kolom: dipakai print format untuk
					# kepala surat, tidak ditampilkan di tabel layar.
					"customer_name": order.customer_name,
					"transaction_date": order.transaction_date,
					"sales_order": order.name,
					"job_no": order.po_no,
					"master_no": order.custom_mbl,
					"house_no": order.custom_hbl,
					"origin": order.custom_origin,
					"destination": order.custom_destination,
					"item_code": row.item_code,
					"item_name": row.item_name,
					"valas": so_item_currency(order, row),
					"amount": amount,
					"cost": cost,
					"amount_idr": amount_idr,
					"cost_idr": cost_idr,
					"profit_idr": amount_idr - cost_idr,
					"customer_invoice": row.custom_customer_invoice,
				}
			)
	return data


def _get_message(filters):
	"""Judul dan No. Ref yang di FoxPro dicetak di kepala report."""
	parts = []
	if filters.title:
		parts.append("<b>{0}</b>".format(escape_html(filters.title)))
	if filters.ref_no:
		parts.append(_("Ref No: {0}").format(escape_html(filters.ref_no)))
	if filters.from_date and filters.to_date:
		parts.append(
			_("Period: {0} - {1}").format(format_date(filters.from_date), format_date(filters.to_date))
		)
	if flt(filters.rate) > 0:
		parts.append(_("Rate: {0}").format(flt(filters.rate)))
	return "<br>".join(parts)


def _get_columns():
	return [
		{"label": _("Date"), "fieldname": "transaction_date", "fieldtype": "Date", "width": 95},
		{"label": _("Customer Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 140},
		{"label": _("Job No"), "fieldname": "job_no", "fieldtype": "Data", "width": 110},
		{"label": _("MBL"), "fieldname": "master_no", "fieldtype": "Data", "width": 120},
		{"label": _("HBL"), "fieldname": "house_no", "fieldtype": "Data", "width": 120},
		{"label": _("Origin"), "fieldname": "origin", "fieldtype": "Data", "width": 90},
		{"label": _("Destination"), "fieldname": "destination", "fieldtype": "Data", "width": 90},
		{"label": _("Item"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 120},
		{"label": _("Description"), "fieldname": "item_name", "fieldtype": "Data", "width": 180},
		{"label": _("Valas"), "fieldname": "valas", "fieldtype": "Link", "options": "Currency", "width": 70},
		{"label": _("Amount"), "fieldname": "amount", "fieldtype": "Currency", "options": "valas", "width": 110},
		{"label": _("Cost"), "fieldname": "cost", "fieldtype": "Currency", "options": "valas", "width": 110},
		{"label": _("Amount (IDR)"), "fieldname": "amount_idr", "fieldtype": "Currency", "width": 120},
		{"label": _("Cost (IDR)"), "fieldname": "cost_idr", "fieldtype": "Currency", "width": 120},
		{"label": _("Profit (IDR)"), "fieldname": "profit_idr", "fieldtype": "Currency", "width": 120},
		{"label": _("Customer Invoice"), "fieldname": "customer_invoice", "fieldtype": "Data", "width": 150},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Export Excel dengan susunan yang sama dengan print format.

	Menu Export bawaan membuang kepala surat, grup per Customer Order, dan
	subtotalnya. Dipanggil tombol Export Excel di ipt___monthly_so.js.

	Penulisan berkasnya lewat utils/xlsx_report.py, bukan
	frappe.utils.xlsxutils.make_xlsx: helper bawaan menulis sel polos tanpa garis.
	"""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("Sales Order", "read", throw=True)
	frappe.permissions.can_export("Sales Order", raise_exception=True)

	data = _build_rows(_get_orders(filters), filters)
	name = " ".join(
		part for part in ["Monthly SO", filters.customer, filters.from_date, filters.to_date] if part
	)
	provide_binary_file(name, "xlsx", _build_workbook(filters, data))


def _build_workbook(filters, data):
	columns = [
		(_("Item"), 16),
		(_("Description"), 34),
		(_("Valas"), 8),
		(_("Amount"), 16),
		(_("Cost"), 16),
		(_("Amount (IDR)"), 18),
		(_("Cost (IDR)"), 18),
		(_("Profit (IDR)"), 18),
	]
	sheet = XlsxSheet("Monthly SO", [width for _label, width in columns])
	last_col = sheet.last_col

	sheet.heading(filters.title or _("Monthly Report"))

	customer = filters.customer or ""
	if data and data[0].get("customer_name"):
		customer = f"{customer} - {data[0]['customer_name']}"

	sheet.meta(_("Customer"), customer)
	sheet.meta(_("Ref No"), filters.ref_no or "")
	sheet.meta(_("Period"), f"{format_date(filters.from_date)} - {format_date(filters.to_date)}")
	sheet.meta(_("Rate"), flt(filters.rate) if flt(filters.rate) > 0 else _("rate on each row"))
	sheet.meta(_("Division"), filters.division or "")
	sheet.meta(_("Branch"), filters.branch or _("All"))
	sheet.meta(_("Data Selected"), filters.status or _("All"))
	sheet.blank()
	sheet.header([label for label, _width in columns])

	grand_amount = grand_cost = 0
	for order, group in _group_by_order(data):
		head = group[0]
		detail = [format_date(head["transaction_date"])]
		for label, value in (
			(_("Job No"), head["job_no"]),
			(_("MBL"), head["master_no"]),
			(_("HBL"), head["house_no"]),
		):
			if value:
				detail.append(f"{label}: {value}")
		if head["origin"] or head["destination"]:
			detail.append("{0} - {1}".format(head["origin"] or "", head["destination"] or ""))

		sheet.row([order, " | ".join(detail)], fill=GROUP_FILL, bold=True, merge=(2, last_col))

		sub_amount = sub_cost = 0
		for item in group:
			sub_amount += flt(item["amount_idr"])
			sub_cost += flt(item["cost_idr"])
			sheet.row(
				[
					item["item_code"],
					item["item_name"],
					item["valas"],
					flt(item["amount"]),
					flt(item["cost"]),
					flt(item["amount_idr"]),
					flt(item["cost_idr"]),
					flt(item["profit_idr"]),
				]
			)

		sheet.row(
			[_("Subtotal {0}").format(order), "", "", "", "", sub_amount, sub_cost, sub_amount - sub_cost],
			bold=True,
			merge=(1, 5),
			align="right",
		)
		grand_amount += sub_amount
		grand_cost += sub_cost

	if data:
		sheet.row(
			[_("Grand Total"), "", "", "", "", grand_amount, grand_cost, grand_amount - grand_cost],
			fill=HEADER_FILL,
			bold=True,
			merge=(1, 5),
			align="right",
		)

	return sheet.content()


def _group_by_order(data):
	"""Baris berurutan dengan Customer Order yang sama, urutannya ikut _build_rows()."""
	groups = []
	for row in data:
		if not groups or groups[-1][0] != row["sales_order"]:
			groups.append((row["sales_order"], []))
		groups[-1][1].append(row)
	return groups
