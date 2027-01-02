# Copyright (c) 2027, Team ERP and Contributors
# See license.txt

"""Uji Cash Advance.

Padanan FoxPro `Form/cash_advance.scx`: uang muka staff dijurnal sebagai
piutang di Advance Account lawan Cash Account (pasangan GL Advance / GL Cash),
POST lewat Post2Gl3("POST CASH ADVANCE") dan UN-POST lewat
("REVERSE CASH ADVANCE"). Di ERPNext itu jadi submit dan cancel.

Tabel `adv_hdr.DBF` tidak ada di Data_IPT, jadi tidak ada data asal untuk
dibandingkan; yang diuji di sini perilaku controller-nya.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, nowdate


class TestCashAdvance(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = frappe.get_all("Company", pluck="name", limit=1)[0]
		cls.currency = frappe.get_cached_value("Company", cls.company, "default_currency")

		cash = frappe.get_all(
			"Account",
			filters={
				"company": cls.company,
				"is_group": 0,
				"account_type": ["in", ["Cash", "Bank"]],
				"account_currency": cls.currency,
				"freeze_account": ["!=", "Yes"],
			},
			pluck="name",
			limit=2,
		)
		cls.cash_account, cls.advance_account = cash[0], cash[1]
		# Company.default_expense_account kosong di site ini, jadi akun biaya
		# settlement harus diisi sendiri, bukan mengandalkan fallback.
		cls.expense_account = frappe.get_all(
			"Account",
			filters={
				"company": cls.company,
				"is_group": 0,
				"root_type": "Expense",
				"freeze_account": ["!=", "Yes"],
			},
			pluck="name",
			limit=1,
		)[0]
		cls.employee = frappe.get_all("Employee", filters={"status": "Active"}, pluck="name", limit=1)[0]

	# ---------- helpers ----------

	def make_advance(self, items=None, submit=False, **kwargs):
		advance = frappe.get_doc(
			{
				"doctype": "Cash Advance",
				"posting_date": nowdate(),
				"company": self.company,
				"purpose": "_Test uang muka",
				"employee": self.employee,
				"currency": self.currency,
				"conversion_rate": 1,
				"advance_account": self.advance_account,
				"cash_account": self.cash_account,
				"items": items or [{"description": "_Test biaya", "amount": 500000}],
				**kwargs,
			}
		)
		advance.insert()
		if submit:
			advance.submit()
		return advance

	def gl_entries(self, voucher_no):
		return frappe.get_all(
			"GL Entry",
			filters={"voucher_no": voucher_no, "is_cancelled": 0},
			fields=["account", "debit", "credit"],
		)

	# ---------- tests ----------

	def test_draft_totals_and_status(self):
		advance = self.make_advance(
			items=[
				{"description": "_Test baris 1", "amount": 300000},
				{"description": "_Test baris 2", "amount": 200000},
			]
		)

		self.assertEqual(flt(advance.total_amount), 500000)
		self.assertEqual(flt(advance.balance_amount), 500000)
		self.assertEqual(flt(advance.settled_amount), 0)
		self.assertEqual(advance.status, "Draft")
		# Draft belum mungkin punya settlement
		self.assertEqual([flt(row.balance_amount) for row in advance.items], [300000, 200000])

	def test_amount_must_be_positive(self):
		self.assertRaises(
			frappe.ValidationError,
			self.make_advance,
			items=[{"description": "_Test nol", "amount": 0}],
		)

	def test_submit_posts_advance_against_cash(self):
		advance = self.make_advance(submit=True)

		self.assertEqual(advance.status, "Unsettled")
		entries = {row.account: row for row in self.gl_entries(advance.name)}
		self.assertEqual(len(entries), 2)
		self.assertEqual(flt(entries[self.advance_account].debit), 500000)
		self.assertEqual(flt(entries[self.cash_account].credit), 500000)

	def test_cancel_reverses_gl_and_sets_status(self):
		advance = self.make_advance(submit=True)
		advance.cancel()

		self.assertEqual(advance.status, "Cancelled")
		self.assertFalse(self.gl_entries(advance.name))

	def test_cancel_blocked_while_settlement_submitted(self):
		advance = self.make_advance(submit=True)
		settlement = frappe.get_doc(
			{
				"doctype": "Cash Advance Settlement",
				"posting_date": nowdate(),
				"cash_advance": advance.name,
				"conversion_rate": 1,
				"items": [
					{
						"expense_account": self.expense_account,
						"description": "_Test realisasi",
						"amount": 100000,
					}
				],
			}
		)
		settlement.insert()
		settlement.submit()

		advance.reload()
		self.assertRaises(frappe.ValidationError, advance.cancel)

	def test_gl_preview_matches_posted_entries(self):
		from tbs_indoprostime.tbs_indoprostime.doctype.cash_advance.cash_advance import get_gl_preview

		advance = self.make_advance(submit=True)
		preview = get_gl_preview(advance.name)

		self.assertEqual(
			sorted((row["account"], flt(row["debit"]), flt(row["credit"])) for row in preview),
			sorted(
				(row.account, flt(row.debit), flt(row.credit)) for row in self.gl_entries(advance.name)
			),
		)
