# Copyright (c) 2027, Team ERP and Contributors
# See license.txt

"""Tipe Customer Invoice T/D/H: seri nomor per tipe dan penyaringan barisnya.

Padanan FoxPro fbuatfaktur.scx, lihat foxpro/so-foxpro-vs-erpnext.md Gap 2.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, nowdate


class TestSalesInvoiceType(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = frappe.get_all("Company", pluck="name", limit=1)[0]
		cls.currency = frappe.get_cached_value("Company", cls.company, "default_currency")
		# Billing currency harus kosong atau serupiah: Customer ber-default_currency
		# valas asing menolak dokumen Rupiah (accounts_controller.validate_currency).
		cls.customer = frappe.get_all(
			"Customer",
			filters={"default_currency": ("in", ["", None, cls.currency])},
			pluck="name",
			limit=1,
		)[0]
		cls.items = frappe.get_all("Item", filters={"disabled": 0}, pluck="name", limit=2)
		cls.division = frappe.get_all(
			"Division", filters={"division_code": ["is", "set"]}, pluck="name", limit=1
		)[0]
		cls._max_open_so = frappe.db.get_value("Division", cls.division, "max_open_so")
		frappe.db.set_value("Division", cls.division, "max_open_so", 0, update_modified=False)
		cls.branch = "_Test Branch SI Type"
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

	def make_sales_order(self):
		"""SO dengan dua baris: yang pertama taxable, yang kedua reimbursement."""
		so = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": self.company,
				"customer": self.customer,
				"custom_division": self.division,
				"custom_branch": self.branch,
				"custom_freight": "Prepaid",
				"custom_valas": self.currency,
				"custom_kurs": 1,
				"currency": self.currency,
				"conversion_rate": 1,
				"transaction_date": nowdate(),
				"delivery_date": nowdate(),
				"items": [
					{"item_code": code, "qty": 1, "rate": 100000, "delivery_date": nowdate()}
					for code in self.items
				],
			}
		).insert()
		# Flag pajak diset langsung: di form ia diturunkan dari Item master, dan
		# Item bawaan site belum tentu punya kombinasi yang dibutuhkan di sini.
		frappe.db.set_value(
			"Sales Order Item",
			so.items[0].name,
			{"custom_taxable": 1, "custom_reimbust": 0, "custom_kurs_jual": 1},
		)
		frappe.db.set_value(
			"Sales Order Item",
			so.items[1].name,
			{"custom_taxable": 0, "custom_reimbust": 1, "custom_kurs_jual": 1},
		)
		return so.reload()

	def make_invoice(self, so, rows, invoice_type):
		return frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": self.company,
				"customer": self.customer,
				"currency": self.currency,
				"conversion_rate": 1,
				"posting_date": nowdate(),
				"custom_customer_order": so.name,
				"custom_invoice_type": invoice_type,
				"items": [
					{
						"item_code": so.items[idx].item_code,
						"qty": 1,
						"rate": 100000,
						"sales_order": so.name,
						"so_detail": so.items[idx].name,
					}
					for idx in rows
				],
			}
		)

	def messages(self):
		return " ".join(str(m.get("message", "")) for m in frappe.get_message_log())

	# ---------- tests ----------

	def test_type_picks_its_own_naming_series(self):
		"""Padanan INVOICE TN/DN/HN NUMBER: tiap tipe punya penghitung sendiri."""
		so = self.make_sales_order()

		taxable = self.make_invoice(so, [0], "T").insert()
		self.assertTrue(taxable.name.startswith("ACC-SINV-T-"))

		reimbust = self.make_invoice(so, [1], "D").insert()
		self.assertTrue(reimbust.name.startswith("ACC-SINV-D-"))

	def test_type_h_takes_every_row(self):
		so = self.make_sales_order()

		invoice = self.make_invoice(so, [0, 1], "H").insert()

		self.assertTrue(invoice.name.startswith("ACC-SINV-H-"))
		self.assertEqual(len(invoice.items), 2)

	def test_row_not_matching_type_only_warns(self):
		"""FoxPro menyaring hanya saat memilih, tidak memeriksa ulang saat simpan.

		Data produksi memuatnya: INV 140831 tipe D berisi baris SC008 yang
		reimbust-nya kosong.
		"""
		so = self.make_sales_order()
		frappe.clear_messages()

		invoice = self.make_invoice(so, [1], "T").insert()

		self.assertTrue(invoice.name.startswith("ACC-SINV-T-"))
		self.assertIn("type T invoice", self.messages())

	def test_type_warning_is_not_repeated_when_rows_unchanged(self):
		so = self.make_sales_order()
		invoice = self.make_invoice(so, [0], "D").insert()

		frappe.clear_messages()
		invoice.save()

		self.assertNotIn("type D invoice", self.messages())

	def test_job_currency_converts_row_values(self):
		"""Padanan VAL_JOB/RATE_JOB: job USD ditagih IDR, seperti INV 153509."""
		so = self.make_sales_order()
		invoice = self.make_invoice(so, [0], "T")
		invoice.custom_job_currency = "USD"
		invoice.custom_job_rate = 18400
		invoice.items[0].rate = 552000
		invoice.items[0].amount = 552000
		invoice.insert()

		self.assertEqual(invoice.custom_job_rate, 18400)
		self.assertEqual(invoice.items[0].custom_valas, "USD")
		self.assertEqual(flt(invoice.items[0].custom_job_amount), 30.0)

	def test_job_rate_required_when_currency_differs(self):
		so = self.make_sales_order()
		invoice = self.make_invoice(so, [0], "T")
		invoice.custom_job_currency = "USD"
		invoice.custom_job_rate = 0

		with self.assertRaises(frappe.ValidationError) as caught:
			invoice.insert()
		self.assertIn("Job Rate is required", str(caught.exception))

	def test_invoice_without_type_keeps_default_series(self):
		"""Invoice manual di luar alur Customer Order tidak punya tipe."""
		so = self.make_sales_order()

		invoice = self.make_invoice(so, [0], None).insert()

		self.assertTrue(invoice.name.startswith("ACC-SINV-2"))
