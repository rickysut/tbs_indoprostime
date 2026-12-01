import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.utils.sales_tax import get_ppn


class VATOutEntry(Document):
	"""Shortcut to fill the Coretax invoice number on submitted Sales Invoices. Nothing is stored here."""

	@frappe.whitelist()
	def get_invoices(self):
		self.check_permission("write")
		if not self.company:
			frappe.throw(_("Select a Company first"))

		filters = {
			"docstatus": 1,
			"company": self.company,
			"custom_tax_invoice_no": ("is", "not set"),
			"is_opening": "No",
		}
		if self.from_date:
			filters["posting_date"] = (">=", self.from_date)

		invoices = frappe.get_list(
			"Sales Invoice",
			filters=filters,
			fields=[
				"name",
				"posting_date",
				"customer_name",
				"conversion_rate",
				"total_taxes_and_charges",
				"custom_pph_amount",
				"custom_materai_amount",
			],
			order_by="posting_date asc, name asc",
			limit_page_length=0,
		)

		self.set("items", [])
		for invoice in invoices:
			ppn = flt(get_ppn(invoice) * flt(invoice.conversion_rate), 2)
			if ppn:
				self.append(
					"items",
					{
						"sales_invoice": invoice.name,
						"posting_date": invoice.posting_date,
						"customer_name": invoice.customer_name,
						"ppn_amount": ppn,
					},
				)

	@frappe.whitelist()
	def update_invoices(self):
		self.check_permission("write")
		rows = [row for row in self.items if row.tax_invoice_no]
		if not rows:
			frappe.throw(_("Fill in the Tax Invoice No on at least one row"))

		# One request, one transaction: if a row fails, no invoice is changed
		for row in rows:
			invoice = frappe.get_doc("Sales Invoice", row.sales_invoice)
			if invoice.docstatus != 1:
				frappe.throw(_("Row {0}: Sales Invoice {1} is not submitted").format(row.idx, invoice.name))
			if invoice.custom_tax_invoice_no:
				frappe.throw(
					_("Row {0}: Sales Invoice {1} already has a Tax Invoice No").format(row.idx, invoice.name)
				)
			invoice.update(
				{
					"custom_tax_invoice_no": row.tax_invoice_no,
					"custom_tax_invoice_date": row.tax_invoice_date,
					"custom_tax_dpp": row.tax_dpp,
					"custom_tax_vat": row.tax_vat,
				}
			)
			invoice.save()

		self.set("items", [])
		return len(rows)
