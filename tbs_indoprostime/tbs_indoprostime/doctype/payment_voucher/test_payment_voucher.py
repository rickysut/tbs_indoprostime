# Copyright (c) 2026, Team ERP and Contributors
# See license.txt

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, nowdate

from tbs_indoprostime.tbs_indoprostime.doctype.payment_voucher.payment_voucher import (
	get_tr_items,
	validate_print,
)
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
		# Billing currency harus kosong atau serupiah: Customer ber-default_currency
		# valas asing menolak dokumen Rupiah (accounts_controller.validate_currency).
		cls.customer = frappe.get_all(
			"Customer",
			filters={"default_currency": ("in", ["", None, cls.currency])},
			pluck="name",
			limit=1,
		)[0]
		cls.item_code = frappe.get_all("Item", filters={"disabled": 0}, pluck="name", limit=1)[0]
		cls.divisions = frappe.get_all(
			"Division", filters={"division_code": ["is", "set"]}, pluck="name", limit=2
		)
		# Division.max_open_so caps open SO per division+branch; the fixtures here
		# create more than that, so lift the cap for the run and put it back after.
		cls._max_open_so = {
			d: frappe.db.get_value("Division", d, "max_open_so") for d in cls.divisions
		}
		for d in cls.divisions:
			frappe.db.set_value("Division", d, "max_open_so", 0, update_modified=False)
		# A dedicated branch: the live branches are already at their ceiling.
		cls.branch = "_Test Branch PV"
		if not frappe.db.exists("Branch", cls.branch):
			frappe.get_doc({"doctype": "Branch", "branch": cls.branch}).insert(
				ignore_permissions=True
			)

	@classmethod
	def tearDownClass(cls):
		for division, limit in cls._max_open_so.items():
			frappe.db.set_value("Division", division, "max_open_so", limit, update_modified=False)
		super().tearDownClass()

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
		# Biaya diisi langsung supaya tidak bergantung pada alur harga Sales Order.
		# custom_kurs_jual ikut diisi: warn_cost_above_order_line membandingkan biaya
		# dan nilai jual dalam Rupiah, jadi kedua sisi harus pakai kurs yang sama.
		frappe.db.set_value(
			"Sales Order Item",
			so.items[0].name,
			{"custom_cost": cost, "custom_kurs_jual": kurs},
		)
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

		rows = get_tr_items(self.staff, self.currency, self.company)
		rows = [d for d in rows if d["temporary_receipt"] == tr.name]
		self.assertEqual(len(rows), 1)
		self.assertEqual(flt(rows[0]["cost"]), 500000.0)

	def test_one_pv_per_tr_item(self):
		"""PV kedua atas item TR yang sudah lunas ditolak.

		Bukan karena plafon biaya -- FoxPro tidak punya plafon dan app ini juga
		tidak lagi. PV pertama di sini melunasi seluruhnya, TR-nya ikut ditutup,
		dan PV kedua tertolak di guard status TR.
		"""
		so = self.make_sales_order(self.divisions[0], 400000)
		tr = self.make_paid_tr(so)
		rows = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]

		self.make_pv(rows).insert().submit()

		with self.assertRaises(frappe.ValidationError) as caught:
			self.make_pv(rows).insert()
		self.assertIn("must be paid and not cancelled or posted", str(caught.exception))

	def test_get_tr_items_hides_item_with_pv(self):
		"""Item yang sudah ber-PV tidak ditawarkan lagi.

		Bukan karena disaring dari sisa biaya, melainkan karena TR-nya sudah
		tertutup dan get_tr_items hanya menawarkan TR yang belum posted.
		"""
		so = self.make_sales_order(self.divisions[0], 300000)
		tr = self.make_paid_tr(so)
		rows = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]

		self.make_pv(rows).insert().submit()

		left = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]
		self.assertEqual(left, [])

	def test_division_follows_tr(self):
		so = self.make_sales_order(self.divisions[0], 250000)
		tr = self.make_paid_tr(so)
		rows = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]

		pv = self.make_pv(rows).insert()
		self.assertEqual(pv.division, self.divisions[0])

	def test_mixed_division_rejected(self):
		if len(self.divisions) < 2:
			self.skipTest("Butuh dua Division untuk menguji campuran divisi")

		trs = [self.make_paid_tr(self.make_sales_order(d, 100000)) for d in self.divisions[:2]]
		names = {tr.name for tr in trs}
		rows = [d for d in get_tr_items(self.staff, self.currency, self.company) if d["temporary_receipt"] in names]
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

		rows = [d for d in get_tr_items(self.staff, valas, self.company) if d["temporary_receipt"] == tr.name]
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

	def test_full_pv_closes_tr_and_can_still_be_cancelled(self):
		"""PV pelunas menutup TR, dan pembatalannya membuka TR itu lagi.

		close_tr() mengisi posted_date begitu saldo TR nol; tanpa jejak
		closed_by_pv, before_cancel akan menganggap TR itu di-post orang lain
		dan PV-nya terkunci selamanya.
		"""
		so = self.make_sales_order(self.divisions[0], 250000)
		tr = self.make_paid_tr(so)

		rows = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]
		pv = self.make_pv(rows).insert()
		pv.submit()

		tr.reload()
		self.assertEqual(tr.status, "Posted")
		self.assertEqual(tr.closed_by_pv, pv.name)
		self.assertEqual(flt(tr.balance), 0.0)

		pv.cancel()

		tr.reload()
		self.assertEqual(tr.status, "Paid")
		self.assertIsNone(tr.posted_date)
		self.assertFalse(tr.closed_by_pv)
		self.assertEqual(flt(tr.total_pv), 0.0)

	def test_pv_date_cannot_precede_tr_payment(self):
		"""PV tidak boleh bertanggal sebelum uang mukanya keluar."""
		so = self.make_sales_order(self.divisions[0], 150000)
		tr = self.make_paid_tr(so)
		rows = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]

		pv = self.make_pv(rows)
		pv.transaction_date = add_days(nowdate(), -1)
		with self.assertRaises(frappe.ValidationError) as caught:
			pv.insert()
		self.assertIn("PV date should be later than the payment date", str(caught.exception))

	def test_tr_closed_on_pv_date(self):
		"""Tanggal tutup TR mengikuti tanggal PV, bukan hari penginputan."""
		so = self.make_sales_order(self.divisions[0], 175000)
		tr = self.make_paid_tr(so)
		rows = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]

		pv_date = add_days(nowdate(), 2)
		pv = self.make_pv(rows)
		pv.transaction_date = pv_date
		pv.insert()
		pv.submit()

		tr.reload()
		self.assertEqual(str(tr.posted_date), pv_date)

	def other_user(self):
		"""User tanpa role PV Manager, untuk menguji guard."""
		user = "_test_pv_operator@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": user,
					"first_name": "PV Operator",
					"roles": [{"role": "System Manager"}],
				}
			).insert(ignore_permissions=True)
		return user

	def submitted_pv(self, cost=150000):
		so = self.make_sales_order(self.divisions[0], cost)
		tr = self.make_paid_tr(so)
		rows = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]
		pv = self.make_pv(rows)
		pv.insert()
		pv.submit()
		return pv

	def test_other_operator_cannot_edit(self):
		"""check_operator: PV orang lain ditolak tanpa role PV Manager."""
		so = self.make_sales_order(self.divisions[0], 250000)
		tr = self.make_paid_tr(so)
		rows = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]
		pv = self.make_pv(rows)
		pv.insert()

		frappe.set_user(self.other_user())
		try:
			other = frappe.get_doc("Payment Voucher", pv.name)
			other.items[0].cost = 100000
			with self.assertRaises(frappe.ValidationError) as caught:
				other.save()
			self.assertIn("You are not", str(caught.exception))
		finally:
			frappe.set_user("Administrator")

	def test_print_blocked_after_post(self):
		"""cmdprint: PV yang sudah POST hanya boleh dicetak PV Manager."""
		pv = self.submitted_pv()

		frappe.set_user(self.other_user())
		try:
			with self.assertRaises(frappe.ValidationError) as caught:
				validate_print(pv.name)
			self.assertIn("it has been posted", str(caught.exception))
		finally:
			frappe.set_user("Administrator")

		# Administrator / PV Manager tetap boleh
		validate_print(pv.name)

	def test_gl_entries_carry_job_no(self):
		"""journal.job_no FoxPro: tiap baris jurnal membawa Job No barisnya."""
		pv = self.submitted_pv(175000)
		job_no = pv.items[0].job_no
		self.assertTrue(job_no)

		entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Payment Voucher", "voucher_no": pv.name, "is_cancelled": 0},
			fields=["account", "debit", "credit", "custom_job_no"],
		)
		self.assertEqual(len(entries), 2)
		for entry in entries:
			self.assertEqual(entry.custom_job_no, job_no)

	def test_pv_cost_may_exceed_tr_cost(self):
		"""FoxPro colCost tidak punya Valid: staf boleh menalangi lebih dulu."""
		so = self.make_sales_order(self.divisions[0], 500000)
		tr = self.make_paid_tr(so)
		rows = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]
		rows[0]["cost"] = 1250000

		pv = self.make_pv(rows).insert()
		pv.submit()

		tr.reload()
		self.assertEqual(flt(tr.total_pv), 1250000.0)
		self.assertEqual(flt(tr.balance), -750000.0)
		# Saldo negatif tetap menutup TR: jurnal penutupnya sudah bisa membalik selisih
		self.assertTrue(tr.posted_date)
		self.assertEqual(tr.closed_by_pv, pv.name)

	def test_one_tr_line_split_across_two_so_items(self):
		"""Satu uang muka dibelanjakan ke dua pos biaya, seperti so_post FoxPro."""
		other_item = frappe.get_all(
			"Item", filters={"disabled": 0, "name": ["!=", self.item_code]}, pluck="name", limit=1
		)[0]
		so = self.make_sales_order(self.divisions[0], 500000)
		# Baris kedua ditambahkan setelah TR dibuat, supaya baris itu memang tidak
		# punya TR sama sekali -- persis kasus FoxPro AC106/AC073 pada PV 051205
		tr = self.make_paid_tr(so)
		so.reload()
		so.append(
			"items",
			{
				"item_code": other_item,
				"qty": 1,
				"rate": 400000,
				"delivery_date": nowdate(),
			},
		)
		so.save()
		second_row = so.items[1].name

		rows = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]
		self.assertEqual(len(rows), 1)
		split = [dict(rows[0], cost=300000), dict(rows[0], cost=200000)]

		pv = self.make_pv(split)
		pv.items[1].item_code = other_item
		pv.insert()

		# Baris TR yang sama dipakai dua kali, baris SO-nya yang harus berbeda
		self.assertEqual(pv.items[0].tr_detail, pv.items[1].tr_detail)
		self.assertNotEqual(pv.items[0].so_detail, pv.items[1].so_detail)
		self.assertEqual(pv.items[1].so_detail, second_row)

		pv.submit()
		self.assertEqual(
			flt(frappe.db.get_value("Sales Order Item", second_row, "custom_cost")), 200000.0
		)

	def test_so_item_cannot_be_in_two_pvs(self):
		"""Padanan FoxPro: "<order> <item> exist in PV #<number>"."""
		so = self.make_sales_order(self.divisions[0], 500000)
		tr = self.make_paid_tr(so)
		rows = [
			d
			for d in get_tr_items(self.staff, self.currency, self.company)
			if d["temporary_receipt"] == tr.name
		]
		self.make_pv([dict(rows[0], cost=100000)]).insert()

		with self.assertRaises(frappe.ValidationError) as caught:
			self.make_pv([dict(rows[0], cost=100000)]).insert()
		self.assertIn("already exists in PV", str(caught.exception))
