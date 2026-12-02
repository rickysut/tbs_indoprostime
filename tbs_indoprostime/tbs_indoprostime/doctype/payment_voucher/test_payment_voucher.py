# Copyright (c) 2026, Team ERP and Contributors
# See license.txt

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, nowdate

from tbs_indoprostime.tbs_indoprostime.doctype.payment_voucher.payment_voucher import get_tr_items
from tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt import (
	get_sales_order_data,
)


class TestPaymentVoucher(FrappeTestCase):
	"""Alur TR -> PV: satu item TR satu PV, kurs turun ke SO Item, divisi ikut TR."""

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
		cls.expense_account = frappe.get_all(
			"Account",
			filters={
				"company": cls.company,
				"is_group": 0,
				"root_type": "Expense",
				"account_currency": cls.currency,
				"freeze_account": ["!=", "Yes"],
			},
			pluck="name",
			limit=1,
		)[0]
		cls.staff = frappe.get_all("Employee", filters={"status": "Active"}, pluck="name", limit=1)[0]
		cls.customer = frappe.get_all("Customer", pluck="name", limit=1)[0]
		cls.item_code = frappe.get_all("Item", filters={"disabled": 0}, pluck="name", limit=1)[0]
		cls.divisions = frappe.get_all(
			"Division", filters={"division_code": ["is", "set"]}, pluck="name", limit=2
		)
		cls.branch = frappe.get_all("Branch", pluck="name", limit=1)[0]

	# ---------- helpers ----------

	def make_sales_order(self, division, cost, kurs=1, valas=None):
		so = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": self.company,
				"customer": self.customer,
				"custom_division": division,
				"custom_branch": self.branch,
				"custom_freight": "Prepaid",
				"custom_valas": valas or self.currency,
				"custom_kurs": kurs,
				"currency": self.currency,
				"conversion_rate": 1,
				"transaction_date": nowdate(),
				"delivery_date": nowdate(),
				"items": [
					{
						"item_code": self.item_code,
						"qty": 1,
						"rate": cost,
						"delivery_date": nowdate(),
					}
				],
			}
		).insert()
		# Biaya diisi langsung supaya tidak bergantung pada alur harga Sales Order
		frappe.db.set_value("Sales Order Item", so.items[0].name, "custom_cost", cost)
		return so

	def make_paid_tr(self, sales_order, kurs=1, valas=None):
		data = get_sales_order_data(sales_order.name)
		tr = frappe.get_doc(
			{
				"doctype": "Temporary Receipt",
				"company": self.company,
				"staff": self.staff,
				"sales_order": sales_order.name,
				"currency": valas or self.currency,
				"exchange_rate": kurs,
				"gl_cash": self.gl_cash,
				"gl_tr": self.gl_tr,
				"transaction_date": nowdate(),
				"items": data["items"],
			}
		).insert()
		tr.submit()
		tr.paid_date = nowdate()
		tr.save()
		return tr.reload()

	def make_pv(self, tr_items, kurs=1, valas=None):
		return frappe.get_doc(
			{
				"doctype": "Payment Voucher",
				"company": self.company,
				"staff": self.staff,
				"currency": valas or self.currency,
				"exchange_rate": kurs,
				"transaction_date": nowdate(),
				"items": [
					{
						"temporary_receipt": row["temporary_receipt"],
						"tr_detail": row["tr_detail"],
						"expense_account": self.expense_account,
						"cost": row["cost"],
					}
					for row in tr_items
				],
			}
		)

	# ---------- tests ----------

	def test_get_tr_items_returns_full_cost(self):
		"""Nilai yang ditawarkan adalah tr_cost penuh, bukan sisa."""
		so = self.make_sales_order(self.divisions[0], 500000)
		tr = self.make_paid_tr(so)

		rows = get_tr_items(self.staff, self.currency)
		rows = [d for d in rows if d["temporary_receipt"] == tr.name]
		self.assertEqual(len(rows), 1)
		self.assertEqual(flt(rows[0]["cost"]), 500000.0)

	def test_one_pv_per_tr_item(self):
		"""PV kedua atas item TR yang sama ditolak, seperti FoxPro."""
		so = self.make_sales_order(self.divisions[0], 400000)
		tr = self.make_paid_tr(so)
		rows = [d for d in get_tr_items(self.staff, self.currency) if d["temporary_receipt"] == tr.name]

		self.make_pv(rows).insert().submit()

		with self.assertRaises(frappe.ValidationError) as caught:
			self.make_pv(rows).insert()
		self.assertIn("already in PV", str(caught.exception))

	def test_get_tr_items_hides_item_with_pv(self):
		"""Item yang sudah ber-PV tidak ditawarkan lagi."""
		so = self.make_sales_order(self.divisions[0], 300000)
		tr = self.make_paid_tr(so)
		rows = [d for d in get_tr_items(self.staff, self.currency) if d["temporary_receipt"] == tr.name]

		self.make_pv(rows).insert().submit()

		left = [d for d in get_tr_items(self.staff, self.currency) if d["temporary_receipt"] == tr.name]
		self.assertEqual(left, [])

	def test_division_follows_tr(self):
		so = self.make_sales_order(self.divisions[0], 250000)
		tr = self.make_paid_tr(so)
		rows = [d for d in get_tr_items(self.staff, self.currency) if d["temporary_receipt"] == tr.name]

		pv = self.make_pv(rows).insert()
		self.assertEqual(pv.division, self.divisions[0])

	def test_mixed_division_rejected(self):
		if len(self.divisions) < 2:
			self.skipTest("Butuh dua Division untuk menguji campuran divisi")

		trs = [self.make_paid_tr(self.make_sales_order(d, 100000)) for d in self.divisions[:2]]
		names = {tr.name for tr in trs}
		rows = [d for d in get_tr_items(self.staff, self.currency) if d["temporary_receipt"] in names]
		self.assertEqual(len(rows), 2)

		with self.assertRaises(frappe.ValidationError) as caught:
			self.make_pv(rows).insert()
		self.assertIn("different Divisions", str(caught.exception))

	def test_kurs_written_to_so_item(self):
		"""TR mencap kursnya, lalu PV menimpanya dengan kurs PV.

		Pakai mata uang asing: validate_exchange_rate memaksa kurs 1 di mata uang perusahaan.
		"""
		valas = "USD"
		if valas == self.currency:
			self.skipTest("Mata uang perusahaan sama dengan mata uang uji")

		so = self.make_sales_order(self.divisions[0], 200, kurs=15000, valas=valas)
		so_detail = so.items[0].name

		tr = self.make_paid_tr(so, kurs=15000, valas=valas)
		self.assertEqual(
			flt(frappe.db.get_value("Sales Order Item", so_detail, "custom_kurs")), 15000.0
		)

		rows = [d for d in get_tr_items(self.staff, valas) if d["temporary_receipt"] == tr.name]
		pv = self.make_pv(rows, kurs=16000, valas=valas).insert()
		pv.submit()
		self.assertEqual(
			flt(frappe.db.get_value("Sales Order Item", so_detail, "custom_kurs")), 16000.0
		)

		pv.cancel()
		# PV batal: biaya dan kurs kembali ke nilai TR
		self.assertEqual(
			flt(frappe.db.get_value("Sales Order Item", so_detail, "custom_kurs")), 15000.0
		)
