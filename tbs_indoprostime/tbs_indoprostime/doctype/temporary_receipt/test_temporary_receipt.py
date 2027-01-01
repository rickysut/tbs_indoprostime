# Copyright (c) 2026, Team ERP and Contributors
# See license.txt

"""Siklus Save dan Cancel pada Temporary Receipt.

Padanan FoxPro (`Form/trentry.scx`):

| Tombol ERPNext | FoxPro | Isi |
|---|---|---|
| Save (draft)   | `cmdok.Click` | `dbf_update` + `so_match` -- stamp `ntr`/`cost` ke line SO |
| Submit         | tidak ada     | tambahan ERPNext: mengunci item, status Unpaid |
| Cancel         | `cmdvoid.Click` | tolak kalau sudah PAID, lepas `ntr`/`cost` di line SO |
| Delete         | tidak ada     | FoxPro tidak pernah menghapus header TR |

Catatan: tombol **CANCEL** di FoxPro bukan Cancel-nya ERPNext. Itu "cancel payment"
(`c_paid`), di sini jadi field `cancel_date`. Cancel bawaan ERPNext = VOID.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, nowdate

from tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt import (
	get_sales_order_data,
	mark_printed,
	post_temporary_receipts,
	set_status_date,
	unpost_temporary_receipts,
)


class TestTemporaryReceipt(FrappeTestCase):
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
		cls.staff = frappe.get_all("Employee", filters={"status": "Active"}, pluck="name", limit=1)[0]
		# Billing currency harus kosong atau serupiah: Customer ber-default_currency
		# valas asing menolak dokumen Rupiah (accounts_controller.validate_currency).
		cls.customer = frappe.get_all(
			"Customer",
			filters={"default_currency": ("in", ["", None, cls.currency])},
			pluck="name",
			limit=1,
		)[0]
		# An SO may not carry the same item twice, so multi-row fixtures need
		# distinct codes.
		cls.item_codes = frappe.get_all("Item", filters={"disabled": 0}, pluck="name", limit=4)
		cls.item_code = cls.item_codes[0]
		cls.division = frappe.get_all(
			"Division", filters={"division_code": ["is", "set"]}, pluck="name", limit=1
		)[0]
		# Division.max_open_so caps open SO per division+branch; the fixtures here
		# create more than that, so lift the cap for the run and put it back after.
		cls._max_open_so = frappe.db.get_value("Division", cls.division, "max_open_so")
		frappe.db.set_value("Division", cls.division, "max_open_so", 0, update_modified=False)
		# A dedicated branch: Division.max_open_so caps open SO per division+branch,
		# and the live branches are at their ceiling.
		cls.branch = "_Test Branch TR"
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

	def make_sales_order(self, cost, kurs=1, valas=None, items=1):
		so = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": self.company,
				"customer": self.customer,
				"custom_division": self.division,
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
						"item_code": self.item_codes[i],
						"qty": 1,
						"rate": cost,
						"delivery_date": nowdate(),
					}
					for i in range(items)
				],
			}
		).insert()
		# Biaya diisi langsung supaya tidak bergantung pada alur harga Sales Order
		for row in so.items:
			frappe.db.set_value("Sales Order Item", row.name, "custom_cost", cost)
		return so

	def make_tr(self, sales_order, tr_cost=None, currency=None, kurs=1, items=None):
		if items is None:
			items = get_sales_order_data(sales_order.name)["items"]
			if tr_cost is not None:
				for row in items:
					row["tr_cost"] = tr_cost
		return frappe.get_doc(
			{
				"doctype": "Temporary Receipt",
				"company": self.company,
				"staff": self.staff,
				"sales_order": sales_order.name,
				"currency": currency or self.currency,
				"exchange_rate": kurs,
				"gl_cash": self.gl_cash,
				"gl_tr": self.gl_tr,
				"transaction_date": nowdate(),
				"items": items,
			}
		)

	def so_item(self, so_detail, *fields):
		return frappe.db.get_value("Sales Order Item", so_detail, list(fields), as_dict=True)

	def gl_entries(self, tr_name):
		return frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Temporary Receipt", "voucher_no": tr_name, "is_cancelled": 0},
			fields=["account", "debit", "credit"],
		)

	# ---------- Save: stamp ke Sales Order (so_match) ----------

	def test_save_stamps_so_item(self):
		"""Save mencap ntr, cost, dan kurs ke line Sales Order, seperti so_match."""
		so = self.make_sales_order(500000)
		so_detail = so.items[0].name

		tr = self.make_tr(so, tr_cost=450000).insert()

		row = self.so_item(so_detail, "custom_ntr", "custom_cost", "custom_total_cost", "custom_kurs")
		self.assertEqual(row.custom_ntr, tr.name)
		self.assertEqual(flt(row.custom_cost), 450000.0)
		self.assertEqual(flt(row.custom_total_cost), 450000.0)
		self.assertEqual(flt(row.custom_kurs), 1.0)

	def test_save_copies_so_header(self):
		"""Header TR disalin dari Sales Order, seperti txtSo_no.Valid."""
		so = self.make_sales_order(100000)
		tr = self.make_tr(so).insert()

		self.assertEqual(tr.division, self.division)
		self.assertEqual(tr.branch, self.branch)
		self.assertEqual(tr.job_no, so.po_no)

	def test_save_recomputes_totals(self):
		so = self.make_sales_order(300000)
		tr = self.make_tr(so, tr_cost=250000).insert()

		self.assertEqual(flt(tr.total_tr), 250000.0)
		self.assertEqual(flt(tr.total_pv), 0.0)
		self.assertEqual(flt(tr.balance), 250000.0)
		self.assertEqual(tr.status, "Draft")
		self.assertEqual(tr.docstatus, 0)

	def test_resave_is_idempotent(self):
		"""so_match pola 'hapus semua lalu tulis ulang': save berulang tidak merusak."""
		so = self.make_sales_order(200000)
		so_detail = so.items[0].name
		tr = self.make_tr(so, tr_cost=180000).insert()

		tr.save()
		tr.save()

		row = self.so_item(so_detail, "custom_ntr", "custom_cost")
		self.assertEqual(row.custom_ntr, tr.name)
		self.assertEqual(flt(row.custom_cost), 180000.0)

	def test_save_with_changed_cost_updates_so_item(self):
		so = self.make_sales_order(200000)
		so_detail = so.items[0].name
		tr = self.make_tr(so, tr_cost=180000).insert()

		tr.items[0].tr_cost = 195000
		tr.save()

		self.assertEqual(flt(self.so_item(so_detail, "custom_cost").custom_cost), 195000.0)
		self.assertEqual(flt(tr.total_tr), 195000.0)

	def test_save_after_removing_row_restores_previous_cost(self):
		"""Baris dilepas: ntr dikosongkan dan cost kembali ke nilai semula, bukan nol.

		Selisih yang disengaja dari FoxPro (`cost with 0`) -- lihat tr-temporary-receipt.md §7.1.
		"""
		so = self.make_sales_order(500000, items=2)
		kept, removed = so.items[0].name, so.items[1].name
		tr = self.make_tr(so, tr_cost=400000).insert()
		self.assertEqual(len(tr.items), 2)

		tr.items = [row for row in tr.items if row.so_detail == kept]
		tr.save()

		gone = self.so_item(removed, "custom_ntr", "custom_cost", "custom_total_cost")
		self.assertIsNone(gone.custom_ntr)
		self.assertEqual(flt(gone.custom_cost), 500000.0)
		self.assertEqual(flt(gone.custom_total_cost), 500000.0)

		still = self.so_item(kept, "custom_ntr", "custom_cost")
		self.assertEqual(still.custom_ntr, tr.name)
		self.assertEqual(flt(still.custom_cost), 400000.0)

	# ---------- Save: guard ----------

	def test_save_rejects_zero_cost(self):
		"""FoxPro dbf_update membuang baris ber-cost kosong; di sini ditolak terang-terangan."""
		so = self.make_sales_order(100000)
		with self.assertRaises(frappe.ValidationError) as caught:
			self.make_tr(so, tr_cost=0).insert()
		self.assertIn("TR Cost must be greater than 0", str(caught.exception))

	def test_save_rejects_duplicate_so_item(self):
		so = self.make_sales_order(100000)
		so_detail = so.items[0].name
		rows = [
			{"so_detail": so_detail, "item_code": self.item_code, "tr_cost": 50000},
			{"so_detail": so_detail, "item_code": self.item_code, "tr_cost": 50000},
		]
		with self.assertRaises(frappe.ValidationError) as caught:
			self.make_tr(so, items=rows).insert()
		self.assertIn("unique item", str(caught.exception))

	def test_save_rejects_item_already_in_another_tr(self):
		"""Guard #34 colItem.Valid: 'Item exists in TR #...'."""
		so = self.make_sales_order(100000)
		so_detail = so.items[0].name
		first = self.make_tr(so, tr_cost=90000).insert()

		rows = [{"so_detail": so_detail, "item_code": self.item_code, "tr_cost": 90000}]
		with self.assertRaises(frappe.ValidationError) as caught:
			self.make_tr(so, items=rows).insert()
		self.assertIn(f"exists in TR {first.name}", str(caught.exception))

	def test_save_rejects_posted_sales_order(self):
		"""Guard #46 so_open: hanya SO yang belum posted/voided yang boleh dipakai."""
		so = self.make_sales_order(100000)
		items = get_sales_order_data(so.name)["items"]
		frappe.db.set_value("Sales Order", so.name, "custom_posted", nowdate(), update_modified=False)

		with self.assertRaises(frappe.ValidationError) as caught:
			self.make_tr(so, items=items).insert()
		self.assertIn("already posted or voided", str(caught.exception))

	def test_save_rejects_currency_mismatch(self):
		"""Guard #31: satu TR satu valas."""
		valas = "USD"
		if valas == self.currency:
			self.skipTest("Mata uang perusahaan sama dengan mata uang uji")

		so = self.make_sales_order(100000)
		items = get_sales_order_data(so.name)["items"]

		with self.assertRaises(frappe.ValidationError) as caught:
			self.make_tr(so, items=items, currency=valas, kurs=15000).insert()
		self.assertIn("Item currency is not", str(caught.exception))

	def test_save_rejects_so_detail_without_sales_order(self):
		so = self.make_sales_order(100000)
		tr = self.make_tr(so, tr_cost=90000)
		tr.sales_order = None
		with self.assertRaises(frappe.ValidationError) as caught:
			tr.insert()
		self.assertIn("select the Sales Order", str(caught.exception))

	# ---------- Submit ----------

	def test_submit_sets_unpaid_and_keeps_stamp(self):
		so = self.make_sales_order(400000)
		so_detail = so.items[0].name
		tr = self.make_tr(so, tr_cost=350000).insert()
		tr.submit()

		self.assertEqual(tr.docstatus, 1)
		self.assertEqual(tr.status, "Unpaid")
		self.assertIsNone(tr.paid_date)
		self.assertEqual(self.so_item(so_detail, "custom_ntr").custom_ntr, tr.name)
		self.assertEqual(self.gl_entries(tr.name), [])

	def test_items_locked_after_submit(self):
		"""Padanan check_editable: TR tidak bisa diubah lagi setelah submit."""
		so = self.make_sales_order(400000)
		tr = self.make_tr(so, tr_cost=350000).insert()
		tr.submit()

		tr.items[0].tr_cost = 1000
		with self.assertRaises(frappe.UpdateAfterSubmitError):
			tr.save()

	def other_user(self):
		"""User tanpa role otorisasi TR, untuk menguji guard."""
		user = "_test_tr_operator@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": user,
					"first_name": "TR Operator",
					"roles": [{"role": "System Manager"}],
				}
			).insert(ignore_permissions=True)
		return user

	def void(self, tr, reason="Test void"):
		"""VOID lewat alasan wajib, seperti Authorize_ex."""
		tr.flags.authorize_reason = reason
		tr.cancel()
		return tr

	def unpay(self, tr, reason="Test un-pay"):
		tr.flags.authorize_reason = reason
		tr.paid_date = None
		tr.save()
		return tr

	# ---------- Cancel (= VOID di FoxPro) ----------

	def test_cancel_releases_so_item(self):
		"""cmdvoid: ntr dilepas, cost kembali, status Void."""
		so = self.make_sales_order(500000)
		so_detail = so.items[0].name
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.submit()
		self.void(tr)

		self.assertEqual(tr.docstatus, 2)
		self.assertEqual(tr.status, "Void")
		row = self.so_item(so_detail, "custom_ntr", "custom_cost")
		self.assertIsNone(row.custom_ntr)
		self.assertEqual(flt(row.custom_cost), 500000.0)

	def test_cancel_rejected_when_paid(self):
		"""Guard #6: 'Can't void TR: it has been paid.'"""
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.submit()
		tr.paid_date = nowdate()
		tr.save()

		with self.assertRaises(frappe.ValidationError) as caught:
			tr.cancel()
		self.assertIn("it has been paid", str(caught.exception))
		self.assertEqual(tr.reload().docstatus, 1)

	def test_so_item_released_only_after_unpay_then_cancel(self):
		"""Urutan yang sah: UN-PAY dulu (jurnal dibalik), baru Cancel."""
		so = self.make_sales_order(500000)
		so_detail = so.items[0].name
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.submit()

		tr.paid_date = nowdate()
		tr.save()
		self.assertEqual(tr.reload().status, "Paid")
		self.assertEqual(len(self.gl_entries(tr.name)), 2)

		self.unpay(tr)
		self.assertEqual(tr.reload().status, "Unpaid")
		self.assertEqual(self.gl_entries(tr.name), [])

		self.void(tr)
		self.assertEqual(flt(self.so_item(so_detail, "custom_cost").custom_cost), 500000.0)

	def test_cancel_after_tr_released_leaves_other_tr_stamp_alone(self):
		"""release_so_items hanya melepas baris yang masih menunjuk TR ini."""
		so = self.make_sales_order(500000)
		so_detail = so.items[0].name
		first = self.make_tr(so, tr_cost=400000).insert()
		first.submit()
		self.void(first)

		second = self.make_tr(so, tr_cost=420000).insert()
		self.assertEqual(self.so_item(so_detail, "custom_ntr").custom_ntr, second.name)

		first.reload()
		first.release_so_items(first.items)
		self.assertEqual(self.so_item(so_detail, "custom_ntr").custom_ntr, second.name)

	# ---------- Delete (tidak ada di FoxPro) ----------

	def test_delete_draft_releases_so_item(self):
		so = self.make_sales_order(500000)
		so_detail = so.items[0].name
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.delete()

		row = self.so_item(so_detail, "custom_ntr", "custom_cost")
		self.assertIsNone(row.custom_ntr)
		self.assertEqual(flt(row.custom_cost), 500000.0)

	# ---------- Jurnal saat PAY ----------

	def test_pay_posts_cash_to_tr(self):
		"""Post2Gl1 makro PAY: debit GL TR, kredit GL Cash."""
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.submit()
		tr.paid_date = nowdate()
		tr.save()

		entries = {d.account: d for d in self.gl_entries(tr.name)}
		self.assertEqual(flt(entries[self.gl_tr].debit), 450000.0)
		self.assertEqual(flt(entries[self.gl_cash].credit), 450000.0)
		self.assertEqual(tr.reload().gl_state, "paid")

	# ---------- Otorisasi (hak 1/10/12 FoxPro) ----------

	def test_void_requires_reason(self):
		"""cmdvoid lewat Authorize_ex: tanpa alasan, VOID ditolak."""
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.submit()

		with self.assertRaises(frappe.ValidationError) as caught:
			tr.cancel()
		self.assertIn("VOID button", str(caught.exception))
		self.assertEqual(tr.reload().docstatus, 1)

	def test_unpay_requires_reason(self):
		"""UN-PAY butuh Note seperti Authorize_ex hak 12."""
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.submit()
		tr.paid_date = nowdate()
		tr.save()

		tr.paid_date = None
		with self.assertRaises(frappe.ValidationError) as caught:
			tr.save()
		self.assertIn("reason", str(caught.exception).lower())
		self.assertEqual(tr.reload().status, "Paid")

	def test_unpay_rejected_when_paid_date_has_passed(self):
		"""FoxPro: 'Can't un-pay TR: date should be later than ( today )'."""
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.submit()
		tr.paid_date = add_days(nowdate(), -1)
		tr.save()

		with self.assertRaises(frappe.ValidationError) as caught:
			self.unpay(tr)
		self.assertIn("date should be later than", str(caught.exception))
		self.assertEqual(tr.reload().status, "Paid")

	def test_other_operator_cannot_edit(self):
		"""check_editable: TR orang lain ditolak tanpa role TR Supervisor."""
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=450000).insert()

		frappe.set_user(self.other_user())
		try:
			other = frappe.get_doc("Temporary Receipt", tr.name)
			other.items[0].tr_cost = 400000
			with self.assertRaises(frappe.ValidationError) as caught:
				other.save()
			self.assertIn("You are not", str(caught.exception))
		finally:
			frappe.set_user("Administrator")

	# ---------- Log dan Printed (trlog / cmdprint FoxPro) ----------

	def audit_logs(self, name, action=None):
		filters = {"reference_doctype": "Temporary Receipt", "reference_name": name}
		rows = frappe.get_all("Activity Log", filters=filters, pluck="subject")
		return [r for r in rows if not action or f": {action} " in r]

	def test_save_writes_add_then_edit_log(self):
		"""fLogs_add 'ADD' di cmdadd, 'EDIT' di cmdedit."""
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=450000).insert()
		self.assertEqual(len(self.audit_logs(tr.name, "ADD")), 1)

		tr.items[0].tr_cost = 440000
		tr.save()
		self.assertEqual(len(self.audit_logs(tr.name, "EDIT")), 1)

	def test_cancel_payment_is_logged(self):
		"""FoxPro mencatat CANCEL; PAY dan POST tidak dicatat."""
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.submit()
		set_status_date(tr.name, "pay")
		set_status_date(tr.name, "cancel")

		self.assertEqual(len(self.audit_logs(tr.name, "CANCEL")), 1)
		self.assertEqual(self.audit_logs(tr.name, "PAY"), [])

	def test_print_stamps_date_and_logs(self):
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.submit()

		mark_printed(tr.name)
		self.assertEqual(str(tr.reload().printed_date), nowdate())
		self.assertEqual(len(self.audit_logs(tr.name, "PRINT")), 1)

	def test_reprint_rejected_without_right(self):
		"""cmdprint: 'Can't Print : TR Has been Print. Contact your manager!'"""
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.submit()
		mark_printed(tr.name)

		frappe.set_user(self.other_user())
		try:
			with self.assertRaises(frappe.ValidationError) as caught:
				mark_printed(tr.name)
			self.assertIn("has been printed", str(caught.exception))
		finally:
			frappe.set_user("Administrator")

	def test_void_clears_printed_date(self):
		"""cmdvoid mengosongkan trhdr.printed."""
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=450000).insert()
		tr.submit()
		mark_printed(tr.name)

		self.void(tr.reload())
		self.assertIsNone(tr.reload().printed_date)

	# ---------- Closing (tr_post.scx FoxPro) ----------

	def paid_tr(self, cost=500000, pv_cost=None):
		so = self.make_sales_order(cost)
		tr = self.make_tr(so, tr_cost=cost - 50000).insert()
		tr.submit()
		set_status_date(tr.name, "pay")
		tr.reload()
		tr.db_set("total_pv", pv_cost if pv_cost is not None else cost - 50000)
		return tr

	def test_bulk_post_shares_one_closing_no(self):
		first, second = self.paid_tr(), self.paid_tr(600000)
		result = post_temporary_receipts([first.name, second.name])

		self.assertTrue(result["closing_no"].startswith("TRC-"))
		for tr in (first, second):
			tr.reload()
			self.assertEqual(tr.closing_no, result["closing_no"])
			self.assertEqual(tr.status, "Posted")

	def test_bulk_post_rejects_already_posted(self):
		tr = self.paid_tr()
		post_temporary_receipts([tr.name])

		with self.assertRaises(frappe.ValidationError) as caught:
			post_temporary_receipts([tr.name])
		self.assertIn("has been posted in closing", str(caught.exception))

	def test_unpost_closing_clears_every_member(self):
		first, second = self.paid_tr(), self.paid_tr(600000)
		closing_no = post_temporary_receipts([first.name, second.name])["closing_no"]

		names = unpost_temporary_receipts(closing_no, "Test un-post")
		self.assertEqual(sorted(names), sorted([first.name, second.name]))
		for tr in (first, second):
			tr.reload()
			self.assertIsNone(tr.closing_no)
			self.assertEqual(tr.status, "Paid")

	def test_post_date_must_follow_payment_date(self):
		"""ftr_post.scx: 'Post date should be later than Payment date'."""
		tr = self.paid_tr()
		tr.db_set("paid_date", add_days(nowdate(), 1))

		with self.assertRaises(frappe.ValidationError) as caught:
			post_temporary_receipts([tr.name])
		self.assertIn("later than Payment date", str(caught.exception))

	def test_tr_cost_above_so_line_value_only_warns(self):
		"""Peringatan, bukan penolakan: TR adalah uang muka, dan baris SO boleh rugi.

		Sasarannya tetap salah satuan -- angka rupiah diketik ke TR bervalas asing.
		"""
		so = self.make_sales_order(500000)
		frappe.clear_messages()
		tr = self.make_tr(so, tr_cost=500001).insert()

		self.assertEqual(flt(tr.total_tr), 500001.0)
		messages = " ".join(str(m.get("message", "")) for m in frappe.get_message_log())
		self.assertIn("above the Sales Order line value", messages)

	def test_tr_cost_warning_is_not_repeated_when_cost_unchanged(self):
		"""Seperti Sales Order.warn_duplicate_house_bill: hanya saat nilainya berubah."""
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=500001).insert()

		frappe.clear_messages()
		tr.save()
		messages = " ".join(str(m.get("message", "")) for m in frappe.get_message_log())
		self.assertNotIn("above the Sales Order line value", messages)

	def test_tr_cost_equal_to_so_line_value_is_allowed(self):
		so = self.make_sales_order(500000)
		tr = self.make_tr(so, tr_cost=500000).insert()
		self.assertEqual(flt(tr.total_tr), 500000.0)
