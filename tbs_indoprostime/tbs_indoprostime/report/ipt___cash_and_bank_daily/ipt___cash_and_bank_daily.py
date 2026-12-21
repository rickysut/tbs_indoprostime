# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

"""Cash and Bank Daily.

Namanya memakai "and", bukan "&", karena Frappe menurunkan nama modul Python dari
nama report lewat `frappe.scrub()`, yang hanya mengubah spasi dan `-` jadi `_`.
Tanda `&` akan ikut masuk ke nama modul dan tidak akan pernah cocok dengan nama
folder mana pun.

Padanan FoxPro `Form/trial_daily_acc.scx` ("CASH & BANK DAILY (Office)") dan
`Form/trial_daily_opr.scx` ("(Operational)"). Isi kedua form itu identik, hanya
judulnya beda, dan pembedanya adalah akun yang dipilih user -- jadi di sini
cukup satu report dengan dua filter akun, seperti aslinya: "Account Number USD"
dan "Account Number IDR".

Perhitungan mengikuti CmdPrint.Click di form itu, per akun yang dipilih:

	awal    = jumlah orig_amt untuk date < tanggal laporan
	debets  = jumlah orig_amt > 0 pada tanggal laporan
	credits = jumlah abs(orig_amt) untuk orig_amt < 0 pada tanggal laporan
	akhir   = awal + debets - credits

FoxPro memakai `ORIG_AMT` (nilai valas asli), bukan `AMOUNT` (nilai mata uang
perusahaan), supaya akun USD terbaca dalam USD. Padanannya di sini
`debit_in_account_currency` / `credit_in_account_currency`.

"Show zero value account ?" membuang akun yang awal, debet, dan kreditnya nol.
"""

import frappe
from frappe import _
from frappe.utils import flt, format_date

from tbs_indoprostime.tbs_indoprostime.utils.xlsx_report import HEADER_FILL, XlsxSheet


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		frappe.throw(_("Company is required"))
	if not filters.date:
		frappe.throw(_("Date is required"))

	accounts = [account for account in (filters.account_usd, filters.account_idr) if account]
	if not accounts:
		frappe.throw(_("Pick at least one account"))

	if filters.view == "Detail":
		return _get_detail_columns(), _build_detail_rows(filters, accounts)

	return _get_summary_columns(), _build_summary_rows(filters, accounts)


def _get_balances(filters, account):
	"""Saldo awal, debet, dan kredit satu akun pada tanggal laporan."""
	row = frappe.db.sql(
		"""
		SELECT
			IFNULL(SUM(CASE WHEN gle.posting_date < %(date)s
				THEN gle.debit_in_account_currency - gle.credit_in_account_currency END), 0) AS awal,
			IFNULL(SUM(CASE WHEN gle.posting_date = %(date)s
				THEN gle.debit_in_account_currency END), 0) AS debets,
			IFNULL(SUM(CASE WHEN gle.posting_date = %(date)s
				THEN gle.credit_in_account_currency END), 0) AS credits
		FROM `tabGL Entry` gle
		WHERE gle.company = %(company)s
			AND gle.account = %(account)s
			AND gle.is_cancelled = 0
			AND gle.posting_date <= %(date)s
		""",
		dict(filters, account=account),
		as_dict=True,
	)
	return row[0] if row else frappe._dict({"awal": 0, "debets": 0, "credits": 0})


def _build_summary_rows(filters, accounts):
	rows = []
	for account in accounts:
		balances = _get_balances(filters, account)
		awal, debets, credits = flt(balances.awal), flt(balances.debets), flt(balances.credits)

		if not filters.show_zero and not (awal or debets or credits):
			continue

		rows.append(
			{
				"account": account,
				"currency": frappe.db.get_value("Account", account, "account_currency"),
				"awal": awal,
				"debets": debets,
				"credits": credits,
				"akhir": awal + debets - credits,
			}
		)

	return rows


def _build_detail_rows(filters, accounts):
	"""Daily2_d.frx: tiap akun dibuka dengan saldo awal, lalu baris hari itu."""
	rows = []
	for account in accounts:
		balances = _get_balances(filters, account)
		awal = flt(balances.awal)
		entries = frappe.db.sql(
			"""
			SELECT
				gle.posting_date, gle.voucher_type, gle.voucher_no, gle.against,
				gle.party, gle.party_type, gle.remarks, gle.custom_staff, gle.custom_job_no,
				gle.debit_in_account_currency AS debets,
				gle.credit_in_account_currency AS credits
			FROM `tabGL Entry` gle
			WHERE gle.company = %(company)s
				AND gle.account = %(account)s
				AND gle.is_cancelled = 0
				AND gle.posting_date = %(date)s
			ORDER BY gle.creation
			""",
			dict(filters, account=account),
			as_dict=True,
		)

		if not filters.show_zero and not awal and not entries:
			continue

		balance = awal
		rows.append({"account": account, "remarks": _("Opening"), "akhir": awal, "is_opening": 1})

		for entry in entries:
			balance += flt(entry.debets) - flt(entry.credits)
			rows.append(
				{
					"account": account,
					"posting_date": entry.posting_date,
					"voucher_type": entry.voucher_type,
					"voucher_no": entry.voucher_no,
					"remarks": entry.remarks,
					"against": entry.against,
					"party_type": entry.party_type,
					"party": entry.party,
					"staff": entry.custom_staff,
					"job_no": entry.custom_job_no,
					"debets": flt(entry.debets),
					"credits": flt(entry.credits),
					"akhir": balance,
				}
			)

	return rows


def _get_summary_columns():
	return [
		{"label": _("Account"), "fieldname": "account", "fieldtype": "Link", "options": "Account", "width": 240},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "width": 90},
		{"label": _("Opening"), "fieldname": "awal", "fieldtype": "Float", "precision": 2, "width": 140},
		{"label": _("Debit"), "fieldname": "debets", "fieldtype": "Float", "precision": 2, "width": 140},
		{"label": _("Credit"), "fieldname": "credits", "fieldtype": "Float", "precision": 2, "width": 140},
		{"label": _("Closing"), "fieldname": "akhir", "fieldtype": "Float", "precision": 2, "width": 150},
	]


def _get_detail_columns():
	return [
		{"label": _("Account"), "fieldname": "account", "fieldtype": "Link", "options": "Account", "width": 200},
		{"label": _("Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 100},
		{"label": _("Voucher Type"), "fieldname": "voucher_type", "fieldtype": "Data", "width": 140},
		{"label": _("Reference"), "fieldname": "voucher_no", "fieldtype": "Dynamic Link", "options": "voucher_type", "width": 150},
		{"label": _("Description"), "fieldname": "remarks", "fieldtype": "Small Text", "width": 220},
		{"label": _("Name"), "fieldname": "against", "fieldtype": "Data", "width": 150},
		{"label": _("Staff"), "fieldname": "staff", "fieldtype": "Link", "options": "Employee", "width": 110},
		{"label": _("Job No"), "fieldname": "job_no", "fieldtype": "Data", "width": 110},
		{"label": _("Debit"), "fieldname": "debets", "fieldtype": "Float", "precision": 2, "width": 130},
		{"label": _("Credit"), "fieldname": "credits", "fieldtype": "Float", "precision": 2, "width": 130},
		{"label": _("Balance"), "fieldname": "akhir", "fieldtype": "Float", "precision": 2, "width": 140},
	]


@frappe.whitelist()
def export_xlsx(filters=None):
	"""Pilihan "File" (export to XLS) di trial_daily_acc.scx."""
	from frappe.desk.utils import provide_binary_file

	filters = frappe._dict(frappe.parse_json(filters) or {})
	frappe.has_permission("GL Entry", "read", throw=True)
	frappe.permissions.can_export("GL Entry", raise_exception=True)

	columns, data = execute(filters)
	provide_binary_file(_("Cash and Bank Daily"), "xlsx", _build_workbook(filters, columns, data))


def _build_workbook(filters, columns, data):
	labels = [column["label"] for column in columns]
	sheet = XlsxSheet(_("Cash and Bank Daily"), [column["width"] // 7 for column in columns])
	sheet.heading(_("Cash and Bank Daily"))
	sheet.meta(_("Company"), filters.company)
	sheet.meta(_("Date"), format_date(filters.date))
	sheet.blank()
	sheet.header(labels)

	totals = {"debets": 0.0, "credits": 0.0}
	for row in data:
		if not row.get("is_opening"):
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
		elif column["fieldname"] == "account":
			values.append(_("Total"))
		else:
			values.append(None)

	sheet.row(values, fill=HEADER_FILL, bold=True)


def _cell_value(row, column):
	value = row.get(column["fieldname"])
	if column["fieldtype"] == "Date" and value:
		return format_date(value)
	if column["fieldtype"] == "Float":
		return flt(value)
	return value
