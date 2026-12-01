# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

from tbs_indoprostime.tbs_indoprostime.utils import sales_tax


class CustomSalesInvoice(SalesInvoice):
	"""Custom Sales Invoice controller for TBS Indoprostime app."""

	def validate(self):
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

	def on_submit(self):
		super().on_submit()
		self.update_sales_order_posted()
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

	def update_sales_order_posted(self):
		"""Update custom_posted on linked Sales Orders."""
		sales_orders = set()
		for item in self.items:
			if item.sales_order:
				sales_orders.add(item.sales_order)

		for so_name in sales_orders:
			frappe.db.set_value(
				"Sales Order",
				so_name,
				"custom_posted",
				frappe.utils.now(),
				update_modified=False,
			)
