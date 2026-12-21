# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

"""View Daily Ledger.

Padanan FoxPro `Form/view_gl.scx` ("View Daily Ledger") beserta grid hasilnya
`Form/fview_gl_div.scx`: kolom Date, Reference, Description, Debit, Credit,
Balance, Name, Staff, Cus Id, Vendor, Batch, plus total di kakinya.

Beda dengan `view_gl.scx`:

- Filter "SO No." tidak dibuat. `JOURNAL.SO_NO` tidak pernah diisi di data FoxPro
  (semua 2.000.505 baris berisi byte null), jadi filter itu menyaring kolom kosong.
  Penelusuran per job dipegang `custom_job_no`.
- Filter "Sub-ledger" (`ALL/GL/AR/AP/FN/JE`) belum dibuat; itu `journal.source`
  yang tidak punya padanan di ERPNext. Sementara dipakai Voucher Type bawaan.
  Lihat `foxpro/gl-trial-ledger.md` §4 nomor 1.
- Kolom Batch diganti Voucher No, karena nomor batch posting FoxPro perannya
  dipegang `voucher_no` di ERPNext.

Saldo berjalan dihitung dari saldo awal sebelum `from_date`, sama seperti grid
FoxPro yang mulai dari baris pertama rentang.
"""

import frappe
from frappe import _
from frappe.utils import flt, format_date

from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		frappe.throw(_("Company is required"))
	if not (filters.from_date and filters.to_date):
		frappe.throw(_("From Date and To Date are required"))

	return _get_columns(), _build_rows(filters)


def _conditions(filters):
	conditions = [
		"gle.company = %(company)s",
		"gle.is_cancelled = 0",
		"gle.posting_date >= %(from_date)s",
		"gle.posting_date <= %(to_date)s",
	]

	if filters.account:
		conditions.append("gle.account = %(account)s")
	if filters.party_type:
		conditions.append("gle.party_type = %(party_type)s")
	if filters.party:
		conditions.append("gle.party = %(party)s")
	if filters.voucher_type:
		conditions.append("gle.voucher_type = %(voucher_type)s")
	if filters.staff:
		conditions.append("gle.custom_staff = %(staff)s")
	if filters.job_no:
		conditions.append("gle.custom_job_no = %(job_no)s")

	return conditions


def _get_entries(filters):
	return frappe.db.sql(
		"""
		SELECT
			gle.posting_date, gle.account, gle.voucher_type, gle.voucher_no,
			gle.against, gle.party_type, gle.party, gle.remarks,
			gle.custom_staff, gle.custom_job_no,
			gle.debit, gle.credit, gle.account_currency
		FROM `tabGL Entry` gle
		WHERE {conditions}
		ORDER BY gle.posting_date, gle.account, gle.creation
		""".format(conditions=" AND ".join(_conditions(filters))),
		filters,
		as_dict=True,
	)


def _get_opening(filters):
	"""Saldo sebelum from_date, memakai filter yang sama kecuali rentang tanggal."""
	conditions = [c for c in _conditions(filters) if "gle.posting_date" not in c]
	conditions.append("gle.posting_date < %(from_date)s")

	balance = frappe.db.sql(
		"""
		SELECT IFNULL(SUM(gle.debit), 0) - IFNULL(SUM(gle.credit), 0)
		FROM `tabGL Entry` gle
		WHERE {conditions}
		""".format(conditions=" AND ".join(conditions)),
		filters,
	)
	return flt(balance[0][0]) if balance else 0.0


def _build_rows(filters):
	balance = _get_opening(filters)
	rows = [
		{
			"remarks": _("Opening"),
			"balance": balance,
			"is_opening": 1,
		}
	]

	for entry in _get_entries(filters):
		balance += flt(entry.debit) - flt(entry.credit)
		rows.append(
			{
				"posting_date": entry.posting_date,
				"account": entry.account,
				"voucher_type": entry.voucher_type,
				"voucher_no": entry.voucher_no,
				"remarks": entry.remarks,
				"against": entry.against,
				"party_type": entry.party_type,
				"party": entry.party,
				"staff": entry.custom_staff,
				"job_no": entry.custom_job_no,
				"debit": flt(entry.debit),
				"credit": flt(entry.credit),
				"balance": balance,
			}
		)

	return rows


def _get_columns():
	return [
		{"label": _("Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 100},
		{"label": _("Account"), "fieldname": "account", "fieldtype": "Link", "options": "Account", "width": 200},
		{"label": _("Voucher Type"), "fieldname": "voucher_type", "fieldtype": "Data", "width": 140},
		{"label": _("Reference"), "fieldname": "voucher_no", "fieldtype": "Dynamic Link", "options": "voucher_type", "width": 150},
		{"label": _("Description"), "fieldname": "remarks", "fieldtype": "Small Text", "width": 240},
		{"label": _("Debit"), "fieldname": "debit", "fieldtype": "Currency", "width": 120},
		{"label": _("Credit"), "fieldname": "credit", "fieldtype": "Currency", "width": 120},
		{"label": _("Balance"), "fieldname": "balance", "fieldtype": "Currency", "width": 130},
		{"label": _("Name"), "fieldname": "against", "fieldtype": "Data", "width": 160},
		{"label": _("Party"), "fieldname": "party", "fieldtype": "Dynamic Link", "options": "party_type", "width": 150},
		{"label": _("Staff"), "fieldname": "staff", "fieldtype": "Link", "options": "Employee", "width": 120},
		{"label": _("Job No"), "fieldname": "job_no", "fieldtype": "Data", "width": 120},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Tombol Excell di fview_gl_div.scx, lihat ipt___view_daily_ledger.js."""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("GL Entry", "read", throw=True)
	frappe.permissions.can_export("GL Entry", raise_exception=True)

	columns, data = execute(filters)
	provide_binary_file(_("View Daily Ledger"), "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	labels = [column["label"] for column in columns]
	sheet = XlsxSheet(_("View Daily Ledger"), [column["width"] // 7 for column in columns])
	sheet.heading(_("View Daily Ledger"))
	sheet.meta(_("Company"), filters.company)
	sheet.meta(
		_("Period"),
		"%s - %s" % (format_date(filters.from_date), format_date(filters.to_date)),
	)
	if filters.account:
		sheet.meta(_("Account"), filters.account)
	if filters.staff:
		sheet.meta(_("Staff"), filters.staff)
	sheet.blank()
	sheet.header(labels)

	totals = {"debit": 0.0, "credit": 0.0}
	for row in data:
		for field in totals:
			totals[field] += flt(row.get(field))
		sheet.row([_cell_value(row, column) for column in columns])

	_append_total(sheet, columns, totals)
	return sheet.content()


def _append_total(sheet, columns, totals):
	values = []
	for column in columns:
		if column["fieldname"] in totals:
			values.append(totals[column["fieldname"]])
		elif column["fieldname"] == "remarks":
			values.append(_("Total"))
		else:
			values.append(None)

	sheet.row(values, fill=HEADER_FILL, bold=True)


def _cell_value(row, column):
	value = row.get(column["fieldname"])
	if column["fieldtype"] == "Date" and value:
		return format_date(value)
	if column["fieldtype"] == "Currency":
		return flt(value)
	return value
