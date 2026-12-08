# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

import frappe
from frappe import _
from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

from tbs_indoprostime.tbs_indoprostime.overrides.sales_order import ensure_so_items_usable
from tbs_indoprostime.tbs_indoprostime.utils import sales_tax


class CustomSalesInvoice(SalesInvoice):
	"""Custom Sales Invoice controller for TBS Indoprostime app."""

	def validate(self):
		ensure_so_items_usable([(item.idx, item.so_detail) for item in self.items])
		super().validate()
		sales_tax.validate_tax_invoice_no(self)

	def before_update_after_submit(self):
		sales_tax.validate_tax_invoice_no(self)
		sales_tax.validate_tax_data_not_in_skb(self)

	def calculate_taxes_and_totals(self):
		# Only while a draft is saved or submitted. Opening invoices carry no tax.
		apply = self.get("_action") in ("save", "submit") and self.is_opening != "Yes"
		if apply:
			sales_tax.prepare_taxes(self)
		super().calculate_taxes_and_totals()
		if not apply:
			return
		pph_changed = sales_tax.set_pph23(self)
		materai_changed = sales_tax.set_materai(self)
		if pph_changed or materai_changed:
			super().calculate_taxes_and_totals()

	def check_prev_docstatus(self):
		"""Jangan menuntut Sales Order sudah submit; Delivery Note tetap diperiksa.

		ERPNext menolak submit Customer Invoice kalau Sales Order-nya masih draft
		(SalesInvoice.check_prev_docstatus). Di app ini aturan itu mengunci diri
		sendiri: POST Sales Order justru mensyaratkan setiap baris sudah punya
		Customer Invoice (validate_post_conditions di overrides/sales_order.py),
		jadi invoice tidak akan pernah bisa disubmit.

		FoxPro memang membuat dan mem-POST invoice saat SO masih open:
		fbuatfaktur.scx tidak memeriksa status SO, dan POST ke ledger di
		invoice.scx hanya memeriksa voided, periode, dan otorisasi. SO di-POST
		paling akhir lewat so_post.prg.
		"""
		for d in self.get("items"):
			if (
				d.delivery_note
				and frappe.db.get_value("Delivery Note", d.delivery_note, "docstatus", cache=True) != 1
			):
				frappe.throw(_("Delivery Note {0} is not submitted").format(d.delivery_note))

	def on_submit(self):
		super().on_submit()
		self._update_so_item_links()

	def on_cancel(self):
		self._clear_so_item_links()
		super().on_cancel()

	def _update_so_item_links(self):
		for item in self.items:
			if not item.so_detail:
				continue
			frappe.db.set_value(
				"Sales Order Item",
				item.so_detail,
				{
					"custom_customer_invoice": self.name,
					"custom_customer_invoice_item": item.name,
				},
				update_modified=False,
			)

	def _clear_so_item_links(self):
		for item in self.items:
			if not item.so_detail:
				continue
			frappe.db.set_value(
				"Sales Order Item",
				item.so_detail,
				{
					"custom_customer_invoice": "",
					"custom_customer_invoice_item": "",
				},
				update_modified=False,
			)
