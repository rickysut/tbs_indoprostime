# Copyright (c) 2026, Team ERP and contributors
# For license information, please see license.txt

"""Freight Charge per Item.

Padanan Freight Charge (Only) di FoxPro (`so_item_reg.scx`, lihat
foxpro/so-report-foxpro.md §3.8). Rekap satu kode biaya di seluruh Customer Order,
bukan rekap per order.

Tiga hal yang diambil dari sumbernya, bukan dari ringkasan:

- `set filter to itemcode = mitem` -- Cost code hanya satu item, karena itu wajib diisi.
- Rentang tanggalnya `sohdr.etd`, bukan tanggal order.
- Judul report default `"CREDIT NOTE FOR FREIGHT CHARGE "`, bisa diganti user dan
  ikut tercetak -- jadi hasilnya dokumen yang dikirim keluar, bukan rekap internal.

Di FoxPro report ini hanya dipasang di menu Air Export, tapi form-nya sendiri melayani
AE, AX, AI, SE, SI, DE, dan DI. Di sini Division dibiarkan jadi filter biasa dengan
default AE, tidak dikunci.
"""

import frappe
from frappe import _
from frappe.utils import cstr, escape_html, flt, format_date

from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet

NUMERIC_FIELDTYPES = ("Currency", "Float", "Int")
SORT_BY = {
	"Date": "so.custom_etd, master_no, so.name",
	"MAWB": "master_no, so.custom_etd, so.name",
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return _get_columns(), _get_data(filters), _get_message(filters)


def _get_data(filters):
	if not filters.item:
		return []

	conditions = [
		"so.docstatus < 2",
		"IFNULL(so.custom_voided, '') = ''",
		"soi.item_code = %(item)s",
	]

	if filters.division:
		conditions.append("so.custom_division = %(division)s")
	if filters.branch:
		conditions.append("so.custom_branch = %(branch)s")
	if filters.from_date:
		conditions.append("so.custom_etd >= %(from_date)s")
	if filters.to_date:
		conditions.append("so.custom_etd <= %(to_date)s")
	# FoxPro: prstr + ' and sohdr.freight = prterms', hanya kalau terms dipilih
	if filters.freight:
		conditions.append("so.custom_freight = %(freight)s")

	master = "IFNULL(NULLIF(so.custom_mawb, ''), so.custom_mbl)"
	if filters.from_master:
		conditions.append(f"{master} >= %(from_master)s")
	if filters.to_master:
		conditions.append(f"{master} <= %(to_master)s")

	rows = frappe.db.sql(
		"""
		SELECT
			so.custom_division AS division,
			{master} AS master_no,
			so.name AS sales_order,
			so.custom_etd AS etd,
			so.customer, so.customer_name,
			so.custom_freight AS freight,
			so.custom_chgbl_weight AS chargeable_weight,
			soi.item_code, soi.item_name, soi.qty, soi.rate,
			soi.custom_valas AS valas, soi.amount, soi.custom_total_cost AS cost
		FROM `tabSales Order Item` soi
		INNER JOIN `tabSales Order` so ON so.name = soi.parent
		WHERE {conditions}
		ORDER BY {order_by}
		""".format(
			master=master,
			conditions=" AND ".join(conditions),
			order_by=SORT_BY.get(filters.sort_by) or SORT_BY["Date"],
		),
		filters,
		as_dict=True,
	)

	for row in rows:
		row.valas = row.valas or frappe.db.get_default("currency")
	return rows


def _get_message(filters):
	"""Judul report yang di FoxPro dicetak di kepala halaman."""
	parts = []
	if filters.title:
		parts.append("<b>{0}</b>".format(escape_html(filters.title)))
	if filters.item:
		parts.append(_("Cost Code: {0}").format(escape_html(filters.item)))
	if filters.from_date and filters.to_date:
		parts.append(
			_("ETD: {0} - {1}").format(format_date(filters.from_date), format_date(filters.to_date))
		)
	return "<br>".join(parts)


def _get_columns():
	return [
		{"label": _("Division"), "fieldname": "division", "fieldtype": "Link", "options": "Division", "width": 75},
		{"label": _("Master No"), "fieldname": "master_no", "fieldtype": "Data", "width": 120},
		{"label": _("Customer Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 135},
		{"label": _("ETD"), "fieldname": "etd", "fieldtype": "Date", "width": 90},
		{"label": _("Customer"), "fieldname": "customer", "fieldtype": "Link", "options": "Customer", "width": 100},
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 190},
		{"label": _("Freight"), "fieldname": "freight", "fieldtype": "Data", "width": 80},
		{"label": _("Chg Wgt"), "fieldname": "chargeable_weight", "fieldtype": "Float", "width": 90},
		{"label": _("Item"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 100},
		{"label": _("Description"), "fieldname": "item_name", "fieldtype": "Data", "width": 170},
		{"label": _("Qty"), "fieldname": "qty", "fieldtype": "Float", "width": 70},
		{"label": _("Rate"), "fieldname": "rate", "fieldtype": "Currency", "options": "valas", "width": 110},
		{"label": _("Valas"), "fieldname": "valas", "fieldtype": "Link", "options": "Currency", "width": 70},
		{"label": _("Amount"), "fieldname": "amount", "fieldtype": "Currency", "options": "valas", "width": 125},
		{"label": _("Cost"), "fieldname": "cost", "fieldtype": "Currency", "options": "valas", "width": 125},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Export Excel dengan kepala surat dan tabel bergaris."""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("Sales Order", "read", throw=True)
	frappe.permissions.can_export("Sales Order", raise_exception=True)

	columns = _get_columns()
	data = _get_data(filters)
	name = " ".join(
		part
		for part in ["Freight Charge", filters.item, filters.from_date, filters.to_date]
		if part
	)
	provide_binary_file(name, "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	sheet = XlsxSheet("Freight Charge", [max(9, int(col["width"] / 7)) for col in columns])

	sheet.heading(filters.title or _("Freight Charge per Item"))
	sheet.meta(_("Cost Code"), filters.item or "")
	sheet.meta(_("ETD"), f"{format_date(filters.from_date)} - {format_date(filters.to_date)}")
	sheet.meta(_("Division"), filters.division or _("All"))
	sheet.meta(_("Branch"), filters.branch or _("All"))
	sheet.meta(
		_("Master No"),
		"{0} - {1}".format(filters.from_master or _("All"), filters.to_master or _("All")),
	)
	sheet.meta(_("Freight Terms"), filters.freight or _("All"))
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
