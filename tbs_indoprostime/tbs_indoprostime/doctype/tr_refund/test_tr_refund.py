# Copyright (c) 2026, Team ERP and Contributors
# See license.txt

"""Uji TR Refund.

Padanan FoxPro `Form/tr_recap.scx`. Yang diuji terutama empat syarat
grdTr.colNtr.Valid (TR sudah PAID, staff sama, valas sama, divisi sama) dan
penjumlahan total header dari baris.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, nowdate

from tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt import (
	get_sales_order_data,
)


class TestTRRefund(FrappeTestCase):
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
		cls.gl_cash, cls.gl_tr = cash[0], cash[1]
		cls.staffs = frappe.get_all(
			"Employee", filters={"status": "Active"}, pluck="name", limit=2
		)
		cls.staff = cls.staffs[0]
		# Billing currency harus kosong atau serupiah: Customer ber-default_currency
		# valas asing menolak dokumen Rupiah (accounts_controller.validate_currency).
		cls.customer = frappe.get_all(
			"Customer",
			filters={"default_currency": ("in", ["", None, cls.currency])},
			pluck="name",
			limit=1,
		)[0]
		cls.item_code = frappe.get_all("Item", filters={"disabled": 0}, pluck="name", limit=1)[0]
		cls.division = frappe.get_all(
			"Division", filters={"division_code": ["is", "set"]}, pluck="name", limit=1
		)[0]
		# Division.max_open_so membatasi SO terbuka per divisi+cabang; fixture di
		# sini membuat lebih banyak dari itu, jadi batasnya dilepas selama tes.
		cls._max_open_so = frappe.db.get_value("Division", cls.division, "max_open_so")
		frappe.db.set_value("Division", cls.division, "max_open_so", 0, update_modified=False)
		cls.branch = "_Test Branch TRR"
		if not frappe.db.exists("Branch", cls.branch):
			frappe.get_doc({"doctype": "Branch", "branch": cls.branch}).insert(
				ignore_permissions=True
			)

	@classmethod
	def tearDownClass(cls):
		frappe.db.set_value(
			"Division", cls.division, "max_open_so", cls._max_open_so, update_modified=False
		)
		super().tearDownClass()

	# ---------- helpers ----------

	def make_sales_order(self, cost, currency=None, kurs=1):
		so = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": self.company,
				"customer": self.customer,
				"currency": currency or self.currency,
				"conversion_rate": kurs,
				"transaction_date": nowdate(),
				"delivery_date": nowdate(),
				"custom_division": self.division,
				"custom_branch": self.branch,
				"items": [
					{
						"item_code": self.item_code,
						"qty": 1,
						"rate": cost * 2,
						"delivery_date": nowdate(),
					}
				],
			}
		).insert()
		frappe.db.set_value(
			"Sales Order Item", so.items[0].name, "custom_total_cost", cost, update_modified=False
		)
		return so

	def make_paid_tr(self, cost=450000, currency=None, kurs=1, paid=True):
		so = self.make_sales_order(cost * 2, currency=currency, kurs=kurs)
		items = get_sales_order_data(so.name)["items"]
		for row in items:
			row["tr_cost"] = cost

		tr = frappe.get_doc(
			{
				"doctype": "Temporary Receipt",
				"company": self.company,
				"staff": self.staff,
				"sales_order": so.name,
				"currency": currency or self.currency,
				"exchange_rate": kurs,
				"gl_cash": self.gl_cash,
				"gl_tr": self.gl_tr,
				"transaction_date": nowdate(),
				"items": items,
			}
		).insert()
		tr.submit()

		if paid:
			tr.paid_date = nowdate()
			tr.save()

		return tr.reload()

	def make_refund(self, receipts, **overrides):
		doc = {
			"doctype": "TR Refund",
			"company": self.company,
			"staff": self.staff,
			"currency": self.currency,
			"exchange_rate": 1,
			"transaction_date": nowdate(),
			"items": [{"temporary_receipt": tr.name} for tr in receipts],
		}
		doc.update(overrides)
		return frappe.get_doc(doc)

	# ---------- totals ----------

	def test_totals_sum_receipt_values(self):
		"""Total header = jumlah baris; balance = Total TR - Total PV."""
		first = self.make_paid_tr(400000)
		second = self.make_paid_tr(250000)

		refund = self.make_refund([first, second]).insert()

		self.assertEqual(flt(refund.total_tr), 650000.0)
		self.assertEqual(flt(refund.total_pv), 0.0)
		self.assertEqual(flt(refund.balance), 650000.0)

	def test_row_values_are_read_from_receipt(self):
		"""Nilai baris tidak diketik: apa pun yang dikirim ditimpa dari TR."""
		tr = self.make_paid_tr(300000)

		refund = self.make_refund([tr])
		refund.items[0].total_tr = 999
		refund.items[0].balance = 999
		refund.insert()

		self.assertEqual(flt(refund.items[0].total_tr), 300000.0)
		self.assertEqual(flt(refund.items[0].balance), 300000.0)

	# ---------- empat syarat colNtr.Valid ----------

	def test_rejects_unpaid_receipt(self):
		tr = self.make_paid_tr(300000, paid=False)

		refund = self.make_refund([tr])
		self.assertRaisesRegex(
			frappe.ValidationError, "has not been paid", refund.insert
		)

	def test_rejects_currency_mismatch(self):
		tr = self.make_paid_tr(300000)

		refund = self.make_refund([tr], currency="USD", exchange_rate=16000)
		self.assertRaisesRegex(frappe.ValidationError, "is in", refund.insert)

	def test_rejects_other_staff(self):
		if len(self.staffs) < 2:
			self.skipTest("butuh dua Employee aktif")

		tr = self.make_paid_tr(300000)

		refund = self.make_refund([tr], staff=self.staffs[1])
		self.assertRaisesRegex(
			frappe.ValidationError, "belongs to staff", refund.insert
		)

	def test_rejects_division_mismatch(self):
		tr = self.make_paid_tr(300000)
		other = frappe.get_all(
			"Division", filters={"name": ["!=", tr.division]}, pluck="name", limit=1
		)
		if not other:
			self.skipTest("butuh dua Division")

		refund = self.make_refund([tr], division=other[0])
		self.assertRaisesRegex(
			frappe.ValidationError, "belongs to division", refund.insert
		)

	def test_rejects_duplicate_row(self):
		"""Tidak ada di FoxPro, tapi baris kembar membuat total dobel."""
		tr = self.make_paid_tr(300000)

		refund = self.make_refund([tr, tr])
		self.assertRaisesRegex(
			frappe.ValidationError, "already entered in row", refund.insert
		)

	# ---------- cetakan ----------

	def test_statement_rows_without_pv(self):
		"""Tanpa PV, tiap TR hanya menghasilkan satu baris kode R."""
		tr = self.make_paid_tr(300000)

		refund = self.make_refund([tr]).insert()
		rows = refund.get_statement_rows()

		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["code"], "R")
		self.assertEqual(rows[0]["number"], tr.name)
		self.assertEqual(flt(rows[0]["amount"]), 300000.0)
