# Copyright (c) 2026, Team ERP and contributors
# For license information, please see license.txt

"""Master Manifest.

Padanan Master Manifest Report di FoxPro (`somm_reg.scx`, lihat
foxpro/so-report-foxpro.md §3.9). Rincian house AWB di bawah satu master AWB —
di form-nya disebut "Break Down Manifest".

Yang diambil dari sumbernya, bukan dari ringkasan:

- Di `MENUTAMA.MPR` form ini hanya dipasang sekali, bar 13 divisi Air Export
  (`do form SoMm_reg.scx with 'AE'`), jadi nomor master-nya MAWB, bukan MBL.
- `coxForm` punya dua pilihan, Detail dan Summary, yang di FoxPro memilih
  `SoMm_RegD.frx` atau `SOMm_RegS.frx`. Di sini jadi filter Report Form:
  Detail satu baris per house AWB, Summary satu baris per master AWB.
- Rentang tanggalnya `sohdr.etd` (`prstr` untuk `pflag = 'AE'`), bukan tanggal
  order, dan urutannya `set order to mawb` — nomor master, bukan tanggal.
- Form membuka tabel `notified` — Notify Party ikut tercetak di manifest.

Susunan kolomnya tidak bisa dipastikan: kedua `.frx`-nya tidak ikut di export
FoxPro (§4). Kolom di bawah diambil dari field AEHDR yang dipakai manifest
(shipper, consignee, notify, pieces, berat, barang, flight), bukan dari cetakan
lama.
"""

import frappe
from frappe import _
from frappe.utils import cstr, flt, format_date

from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet

NO_MASTER = "(No Master)"
NUMERIC_FIELDTYPES = ("Currency", "Float", "Int")

# AE memakai MAWB; MBL cuma cadangan kalau report dipakai untuk divisi laut
MASTER_NO = "IFNULL(NULLIF(so.custom_mawb, ''), so.custom_mbl)"
HOUSE_NO = "IFNULL(NULLIF(so.custom_hawb, ''), so.custom_hbl)"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return _get_columns(filters), _get_data(filters)


def _get_data(filters):
	orders = _get_orders(filters)
	if _is_summary(filters):
		return _summarize(orders)
	return orders


def _is_summary(filters):
	return (filters.report_form or "Summary") == "Summary"


def _get_orders(filters):
	conditions = [
		"so.docstatus < 2",
		"IFNULL(so.custom_voided, '') = ''",
	]

	if filters.division:
		conditions.append("so.custom_division = %(division)s")
	if filters.branch:
		conditions.append("so.custom_branch = %(branch)s")
	if filters.from_date:
		conditions.append("so.custom_etd >= %(from_date)s")
	if filters.to_date:
		conditions.append("so.custom_etd <= %(to_date)s")

	# rentang MAWB dibandingkan sebagai teks, seperti `seek startno` /
	# `while sohdr.mawb <= endno` di FoxPro
	if filters.from_master:
		conditions.append(f"{MASTER_NO} >= %(from_master)s")
	if filters.to_master:
		conditions.append(f"{MASTER_NO} <= %(to_master)s")

	return frappe.db.sql(
		"""
		SELECT
			so.custom_division AS division,
			{master} AS master_no,
			{house} AS house_no,
			so.name AS sales_order,
			so.custom_etd AS etd,
			so.customer, so.customer_name,
			shipper.partner_name AS shipper,
			consignee.partner_name AS consignee,
			notify.partner_name AS notify_party,
			so.custom_origin AS origin,
			so.custom_destination AS destination,
			so.custom_flight_ai AS flight,
			so.custom_carrier AS carrier,
			IFNULL(NULLIF(so.custom_goods__description, ''), so.custom_goods) AS goods,
			so.custom_quantity AS pieces,
			so.custom_unit AS unit,
			so.custom_gross_weight AS gross_weight,
			so.custom_chgbl_weight AS chargeable_weight,
			so.custom_freight AS freight
		FROM `tabSales Order` so
		LEFT JOIN `tabBusiness Partner` shipper ON shipper.name = so.custom_exporter__shipper
		LEFT JOIN `tabBusiness Partner` consignee ON consignee.name = so.custom_importer__consignee
		LEFT JOIN `tabBusiness Partner` notify ON notify.name = so.custom_notify_party
		WHERE {conditions}
		ORDER BY {master}, {house}, so.name
		""".format(
			master=MASTER_NO,
			house=HOUSE_NO,
			conditions=" AND ".join(conditions),
		),
		filters,
		as_dict=True,
	)


def _summarize(orders):
	"""Satu baris per master AWB, padanan `SOMm_RegS.frx`."""
	groups = {}
	for order in orders:
		master = order.master_no or NO_MASTER
		group = groups.get(master)
		if not group:
			group = groups[master] = frappe._dict(
				{
					"division": order.division,
					"master_no": master,
					"etd": order.etd,
					"flight": order.flight,
					"carrier": order.carrier,
					"origin": order.origin,
					"destination": order.destination,
					"freight": order.freight,
					"houses": 0,
					"pieces": 0,
					"gross_weight": 0,
					"chargeable_weight": 0,
				}
			)

		# ETD paling awal dipakai sebagai ETD master
		if order.etd and (not group.etd or order.etd < group.etd):
			group.etd = order.etd

		group.houses += 1
		group.pieces += flt(order.pieces)
		group.gross_weight += flt(order.gross_weight)
		group.chargeable_weight += flt(order.chargeable_weight)

	return list(groups.values())


def _get_columns(filters):
	if _is_summary(filters):
		return [
			{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 75},
			{"label": _("Master No"), "fieldname": "master_no", "fieldtype": "Data", "width": 140},
			{"label": _("ETD"), "fieldname": "etd", "fieldtype": "Date", "width": 90},
			{"label": _("Flight"), "fieldname": "flight", "fieldtype": "Data", "width": 100},
			{"label": _("Carrier"), "fieldname": "carrier", "fieldtype": "Data", "width": 110},
			{"label": _("Origin"), "fieldname": "origin", "fieldtype": "Data", "width": 100},
			{"label": _("Destination"), "fieldname": "destination", "fieldtype": "Data", "width": 100},
			{"label": _("Freight"), "fieldname": "freight", "fieldtype": "Data", "width": 80},
			{"label": _("Houses"), "fieldname": "houses", "fieldtype": "Int", "width": 75},
			{"label": _("Pieces"), "fieldname": "pieces", "fieldtype": "Float", "width": 85},
			{"label": _("Gross Wgt"), "fieldname": "gross_weight", "fieldtype": "Float", "width": 100},
			{"label": _("Chg Wgt"), "fieldname": "chargeable_weight", "fieldtype": "Float", "width": 100},
		]

	return [
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 75},
		{"label": _("Master No"), "fieldname": "master_no", "fieldtype": "Data", "width": 140},
		{"label": _("House No"), "fieldname": "house_no", "fieldtype": "Data", "width": 140},
		{"label": _("Customer Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 135},
		{"label": _("ETD"), "fieldname": "etd", "fieldtype": "Date", "width": 90},
		{"label": _("Shipper"), "fieldname": "shipper", "fieldtype": "Data", "width": 180},
		{"label": _("Consignee"), "fieldname": "consignee", "fieldtype": "Data", "width": 180},
		{"label": _("Notify Party"), "fieldname": "notify_party", "fieldtype": "Data", "width": 160},
		{"label": _("Origin"), "fieldname": "origin", "fieldtype": "Data", "width": 100},
		{"label": _("Destination"), "fieldname": "destination", "fieldtype": "Data", "width": 100},
		{"label": _("Flight"), "fieldname": "flight", "fieldtype": "Data", "width": 100},
		{"label": _("Carrier"), "fieldname": "carrier", "fieldtype": "Data", "width": 110},
		{"label": _("Goods"), "fieldname": "goods", "fieldtype": "Data", "width": 190},
		{"label": _("Pieces"), "fieldname": "pieces", "fieldtype": "Float", "width": 85},
		{"label": _("Unit"), "fieldname": "unit", "fieldtype": "Link", "options": "UOM", "width": 70},
		{"label": _("Gross Wgt"), "fieldname": "gross_weight", "fieldtype": "Float", "width": 100},
		{"label": _("Chg Wgt"), "fieldname": "chargeable_weight", "fieldtype": "Float", "width": 100},
		{"label": _("Freight"), "fieldname": "freight", "fieldtype": "Data", "width": 80},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Export Excel dengan kepala surat dan tabel bergaris."""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("Sales Order", "read", throw=True)
	frappe.permissions.can_export("Sales Order", raise_exception=True)

	columns = _get_columns(filters)
	data = _get_data(filters)
	name = " ".join(
		part
		for part in [
			"Master Manifest",
			filters.report_form or "Summary",
			filters.from_date,
			filters.to_date,
		]
		if part
	)
	provide_binary_file(name, "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	sheet = XlsxSheet("Master Manifest", [max(9, int(col["width"] / 7)) for col in columns])

	sheet.heading(_("Master Manifest"))
	sheet.meta(
		_("ETD"), f"{format_date(filters.from_date)} - {format_date(filters.to_date)}"
	)
	sheet.meta(_("Division"), filters.division or _("All"))
	sheet.meta(_("Branch"), filters.branch or _("All"))
	sheet.meta(
		_("Master No"),
		"{0} - {1}".format(filters.from_master or _("All"), filters.to_master or _("All")),
	)
	sheet.meta(_("Report Form"), filters.report_form or "Summary")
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
