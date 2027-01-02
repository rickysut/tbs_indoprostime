# Copyright (c) 2027, Team ERP and Contributors
# See license.txt

"""Uji Cash Advance Settlement.

Padanan FoxPro `Form/cash_out_adv.scx` (Total Adv / Total Cost / Balance).
Yang diuji: perhitungan settled_before / remaining, status advance yang ikut
berubah, perilaku Close Advance saat ada sisa atau kekurangan, dan penolakan
baris yang ca_detail-nya milik advance lain.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, nowdate


class TestCashAdvanceSettlement(FrappeTestCase):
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

	def make_advance(self, amounts):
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
				"items": [
					{"description": f"_Test baris {idx}", "amount": amount}
					for idx, amount in enumerate(amounts, start=1)
				],
			}
		)
		advance.insert()
		advance.submit()
		return advance

	def make_settlement(self, advance, rows, close_advance=0, cash_account=None, submit=True):
		"""rows: daftar (indeks baris advance atau None, jumlah)."""
		settlement = frappe.get_doc(
			{
				"doctype": "Cash Advance Settlement",
				"posting_date": nowdate(),
				"cash_advance": advance.name,
				"conversion_rate": 1,
				"close_advance": close_advance,
				"cash_account": cash_account,
				"items": [
					{
						"expense_account": self.expense_account,
						"description": "_Test realisasi",
						"amount": amount,
						"ca_detail": advance.items[idx].name if idx is not None else None,
					}
					for idx, amount in rows
				],
			}
		)
		settlement.insert()
		if submit:
			settlement.submit()
		return settlement

	def advance_state(self, name):
		return frappe.db.get_value(
			"Cash Advance", name, ["status", "settled_amount", "balance_amount"], as_dict=True
		)

	# ---------- tests ----------

	def test_partial_settlement_keeps_advance_open(self):
		advance = self.make_advance([200000, 300000])
		settlement = self.make_settlement(advance, [(0, 150000)])

		self.assertEqual(flt(settlement.total_settled), 150000)
		self.assertEqual(flt(settlement.settled_before), 0)
		self.assertEqual(flt(settlement.remaining_amount), 350000)

		state = self.advance_state(advance.name)
		self.assertEqual(state.status, "Partly Settled")
		self.assertEqual(flt(state.settled_amount), 150000)
		self.assertEqual(flt(state.balance_amount), 350000)

		row = frappe.db.get_value(
			"Cash Advance Item",
			advance.items[0].name,
			["settled_amount", "balance_amount"],
			as_dict=True,
		)
		self.assertEqual(flt(row.settled_amount), 150000)
		self.assertEqual(flt(row.balance_amount), 50000)

	def test_settled_before_accumulates(self):
		advance = self.make_advance([500000])
		self.make_settlement(advance, [(0, 100000)])
		second = self.make_settlement(advance, [(0, 250000)])

		self.assertEqual(flt(second.settled_before), 100000)
		self.assertEqual(flt(second.remaining_amount), 150000)

	def test_close_advance_completes_and_zeroes_balance(self):
		advance = self.make_advance([500000])
		settlement = self.make_settlement(
			advance, [(0, 400000)], close_advance=1, cash_account=self.cash_account
		)

		self.assertEqual(flt(settlement.remaining_amount), 100000)
		state = self.advance_state(advance.name)
		self.assertEqual(state.status, "Completed")
		self.assertEqual(flt(state.balance_amount), 0)

		# sisa 100.000 kembali ke kas, akun advance bersih
		entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": settlement.name, "is_cancelled": 0},
			fields=["account", "debit", "credit"],
		)
		cash = [row for row in entries if row.account == self.cash_account]
		self.assertEqual(len(cash), 1)
		self.assertEqual(flt(cash[0].debit), 100000)
		self.assertEqual(
			flt(sum(row.credit for row in entries if row.account == self.advance_account)), 500000
		)

	def test_overspend_requires_close_advance(self):
		advance = self.make_advance([500000])
		self.assertRaises(
			frappe.ValidationError, self.make_settlement, advance, [(0, 600000)]
		)

	def test_overspend_with_close_advance_pays_from_cash(self):
		advance = self.make_advance([500000])
		settlement = self.make_settlement(
			advance, [(0, 600000)], close_advance=1, cash_account=self.cash_account
		)

		self.assertEqual(flt(settlement.remaining_amount), -100000)
		self.assertEqual(self.advance_state(advance.name).status, "Completed")

		entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": settlement.name, "is_cancelled": 0},
			fields=["account", "debit", "credit"],
		)
		cash = [row for row in entries if row.account == self.cash_account]
		self.assertEqual(len(cash), 1)
		self.assertEqual(flt(cash[0].credit), 100000)
		self.assertEqual(flt(sum(row.debit for row in entries)), flt(sum(row.credit for row in entries)))

	def test_close_advance_needs_cash_account_when_remaining(self):
		advance = self.make_advance([500000])
		self.assertRaises(
			frappe.ValidationError,
			self.make_settlement,
			advance,
			[(0, 400000)],
			close_advance=1,
		)

	def test_detail_from_another_advance_rejected(self):
		advance = self.make_advance([500000])
		other = self.make_advance([400000])

		settlement = frappe.get_doc(
			{
				"doctype": "Cash Advance Settlement",
				"posting_date": nowdate(),
				"cash_advance": advance.name,
				"conversion_rate": 1,
				"items": [
					{
						"expense_account": self.expense_account,
						"description": "_Test salah advance",
						"amount": 100000,
						"ca_detail": other.items[0].name,
					}
				],
			}
		)
		self.assertRaises(frappe.ValidationError, settlement.insert)

	def test_cancel_settlement_restores_advance(self):
		advance = self.make_advance([500000])
		settlement = self.make_settlement(advance, [(0, 150000)])
		settlement.cancel()

		state = self.advance_state(advance.name)
		self.assertEqual(state.status, "Unsettled")
		self.assertEqual(flt(state.settled_amount), 0)
		self.assertEqual(flt(state.balance_amount), 500000)
