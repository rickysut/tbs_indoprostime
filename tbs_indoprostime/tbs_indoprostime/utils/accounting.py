"""Shared helpers for the documents in this app that post to the general ledger."""

import frappe
from erpnext.accounts.general_ledger import make_gl_entries, make_reverse_gl_entries
from frappe import _
from frappe.utils import flt


def get_company_currency(company):
	return frappe.get_cached_value("Company", company, "default_currency")


def get_default_cost_center(company):
	return frappe.get_cached_value("Company", company, "cost_center")


def get_default_expense_account(company):
	"""Akun biaya default perusahaan, padanan _glcogs di FoxPro."""
	return frappe.get_cached_value("Company", company, "default_expense_account")


def validate_exchange_rate(doc, rate_field="conversion_rate"):
	"""Force rate 1 in company currency and require one otherwise."""
	if doc.currency == get_company_currency(doc.company):
		doc.set(rate_field, 1)
	elif flt(doc.get(rate_field)) <= 0:
		frappe.throw(_("Exchange Rate is required for currency {0}").format(doc.currency))

	# get_gl_dict() converts to company currency with conversion_rate, so keep it in step
	# with the document's own rate field instead of storing a second field
	doc.conversion_rate = flt(doc.get(rate_field))


def validate_account(doc, account, label):
	"""The account must belong to the company, not be a group, and hold a currency we can post in."""
	if not account:
		frappe.throw(_("{0} is required").format(label))

	details = frappe.db.get_value(
		"Account", account, ["company", "is_group", "account_currency", "freeze_account"], as_dict=True
	)
	if not details:
		frappe.throw(_("{0} {1} not found").format(label, account))
	if details.company != doc.company:
		frappe.throw(_("{0} {1} does not belong to company {2}").format(label, account, doc.company))
	if details.is_group:
		frappe.throw(_("{0} {1} is a group account").format(label, account))
	if details.freeze_account == "Yes":
		frappe.throw(_("{0} {1} is frozen").format(label, account))

	company_currency = get_company_currency(doc.company)
	if details.account_currency not in (company_currency, doc.currency):
		frappe.throw(
			_("{0} {1} is in {2}, it must be in {3} or {4}").format(
				label, account, details.account_currency, company_currency, doc.currency
			)
		)


def base_amount(doc, amount, precision=2):
	"""Amount in company currency."""
	return flt(flt(amount) * flt(doc.conversion_rate), precision)


def gl_pair(doc, debit_account, credit_account, amount, posting_date=None, cost_center=None, remarks=None):
	"""Two balanced lines in company currency: one debit, one credit."""
	common = {"cost_center": cost_center or doc.get("cost_center"), "remarks": remarks}
	if posting_date:
		common["posting_date"] = posting_date

	return [
		doc.get_gl_dict({**common, "account": debit_account, "debit": amount, "against": credit_account}),
		doc.get_gl_dict({**common, "account": credit_account, "credit": amount, "against": debit_account}),
	]


def post_gl_entries(doc, entries, **kwargs):
	"""make_gl_entries dengan Staff dokumennya dicap ke tiap baris.

	Padanan `journal.staff` FoxPro, yang terisi di hampir semua baris kas/bank
	(1.236.409 dari 2.000.505 baris). Dipakai filter dan kolom Staff di
	`IPT - View Daily Ledger`. Lihat `foxpro/gl-trial-ledger.md` §3.

	Semua dokumen app ini yang menjurnal lewat sini, supaya dokumen baru ikut
	tercap tanpa perlu diingat satu per satu. Cash Advance memakai `employee`,
	sisanya `staff`.
	"""
	staff = doc.get("staff") or doc.get("employee")
	if staff:
		for entry in entries:
			entry["custom_staff"] = staff

	make_gl_entries(entries, **kwargs)


def reverse_gl_entries(doc):
	make_reverse_gl_entries(voucher_type=doc.doctype, voucher_no=doc.name)


def get_asset_cost_items(item_codes, company):
	"""Item yang akun biayanya bertipe Aset, bukan beban.

	Padanan `left(glcogs,1) == '1'` di FoxPro: baris container deposit dibuang dari
	perhitungan laba rugi karena uangnya akan kembali, jadi bukan biaya.
	Akun biaya per baris diambil dari Item Default, sama seperti
	get_item_expense_account() di Payment Voucher.
	"""
	item_codes = sorted({d for d in (item_codes or []) if d})
	if not item_codes or not company:
		return set()

	rows = frappe.db.sql(
		"""
		SELECT idf.parent
		FROM `tabItem Default` idf
		INNER JOIN `tabAccount` acc ON acc.name = idf.expense_account
		WHERE idf.parenttype = 'Item'
			AND idf.parent IN %(item_codes)s
			AND idf.company = %(company)s
			AND acc.root_type = 'Asset'
		""",
		{"item_codes": item_codes, "company": company},
	)
	return {d[0] for d in rows}
