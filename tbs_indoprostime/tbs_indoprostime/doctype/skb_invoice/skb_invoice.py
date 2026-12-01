import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.utils.sales_tax import get_ppn

INVOICE_FIELDS = [
	"name",
	"docstatus",
	"company",
	"customer",
	"currency",
	"conversion_rate",
	"posting_date",
	"is_opening",
	"base_net_total",
	"grand_total",
	"base_grand_total",
	"total_taxes_and_charges",
	"custom_pph_amount",
	"custom_materai_amount",
	"custom_tax_invoice_no",
	"custom_tax_invoice_date",
	"custom_tax_dpp",
	"custom_tax_vat",
	"custom_skb_no",
]


class SKBInvoice(Document):
	"""All amounts are in company currency. DPP and PPN are the Coretax values of the invoice."""

	def validate(self):
		if not frappe.db.get_value("Customer", self.customer, "custom_use_skb"):
			frappe.throw(_("Customer {0} does not use SKB").format(self.customer))
		self.currency = frappe.get_cached_value("Company", self.company, "default_currency")
		self.set_invoice_details()
		self.set_totals()
		if not self.ref_no:
			self.ref_no = self.name

	def on_submit(self):
		names = [row.sales_invoice for row in self.items]
		frappe.db.set_value("Sales Invoice", {"name": ("in", names)}, "custom_skb_no", self.name)

	def on_cancel(self):
		frappe.db.set_value("Sales Invoice", {"custom_skb_no": self.name}, "custom_skb_no", None)

	def set_invoice_details(self):
		names = [row.sales_invoice for row in self.items]
		# Row lock so two SKB cannot claim the same invoice at the same time
		invoices = {
			invoice.name: invoice
			for invoice in frappe.db.get_values(
				"Sales Invoice", {"name": ("in", names)}, INVOICE_FIELDS, as_dict=True, for_update=True
			)
		}
		other_skb = get_invoices_in_other_skb(names, self.name)
		used = set()

		for row in self.items:
			invoice = invoices[row.sales_invoice]
			if invoice.name in used:
				frappe.throw(_("Row {0}: Sales Invoice {1} is duplicated").format(row.idx, invoice.name))
			used.add(invoice.name)

			if invoice.docstatus != 1:
				frappe.throw(_("Row {0}: Sales Invoice {1} is not submitted").format(row.idx, invoice.name))
			if (invoice.company, invoice.customer) != (self.company, self.customer):
				frappe.throw(
					_("Row {0}: Company or Customer does not match Sales Invoice {1}").format(
						row.idx, invoice.name
					)
				)
			if invoice.is_opening == "Yes" or get_ppn(invoice) <= 0:
				frappe.throw(_("Row {0}: Sales Invoice {1} has no PPN").format(row.idx, invoice.name))
			if not has_coretax_data(invoice):
				frappe.throw(
					_(
						"Row {0}: Fill Tax Invoice No, DPP and PPN (Coretax) in Sales Invoice {1} first"
					).format(row.idx, invoice.name)
				)

			existing = other_skb.get(invoice.name)
			if not existing and invoice.custom_skb_no != self.name:
				existing = invoice.custom_skb_no
			if existing:
				frappe.throw(
					_("Row {0}: Sales Invoice {1} is already in {2}").format(row.idx, invoice.name, existing)
				)

			row.update(get_row_values(invoice))

	def set_totals(self):
		self.total_invoices = len(self.items)
		for total, fieldname in (
			("subtotal", "subtotal"),
			("dpp_total", "dpp"),
			("ppn_total", "ppn"),
			("pph_total", "pph_amount"),
			("materai_total", "materai_amount"),
			("grand_total", "grand_total"),
		):
			self.set(total, sum(flt(row.get(fieldname)) for row in self.items))


def has_coretax_data(invoice):
	return bool(
		invoice.custom_tax_invoice_no and flt(invoice.custom_tax_dpp) and flt(invoice.custom_tax_vat)
	)


def get_invoices_in_other_skb(names, current_skb):
	"""Return {sales_invoice: skb} for invoices used by another draft or submitted SKB Invoice."""
	rows = frappe.get_all(
		"SKB Invoice Item",
		filters={
			"sales_invoice": ("in", names),
			"docstatus": ("<", 2),
			"parent": ("!=", current_skb or ""),
		},
		fields=["sales_invoice", "parent"],
	)
	return {row.sales_invoice: row.parent for row in rows}


def get_row_values(invoice):
	rate = flt(invoice.conversion_rate)
	return {
		"sales_invoice": invoice.name,
		"posting_date": invoice.posting_date,
		"tax_invoice_no": invoice.custom_tax_invoice_no,
		"tax_invoice_date": invoice.custom_tax_invoice_date,
		"invoice_currency": invoice.currency,
		"invoice_amount": invoice.grand_total,
		"subtotal": invoice.base_net_total,
		"dpp": invoice.custom_tax_dpp,
		"ppn": invoice.custom_tax_vat,
		"pph_amount": flt(flt(invoice.custom_pph_amount) * rate, 2),
		"materai_amount": flt(flt(invoice.custom_materai_amount) * rate, 2),
		"grand_total": invoice.base_grand_total,
	}


@frappe.whitelist()
def get_invoices(company, customer, skb=None):
	frappe.has_permission("SKB Invoice", "write", throw=True)

	invoices = frappe.get_list(
		"Sales Invoice",
		filters={
			"docstatus": 1,
			"company": company,
			"customer": customer,
			"is_opening": "No",
			"custom_skb_no": ("is", "not set"),
		},
		fields=INVOICE_FIELDS,
		order_by="posting_date asc, name asc",
		limit_page_length=0,
	)
	if not invoices:
		return []

	other_skb = get_invoices_in_other_skb([invoice.name for invoice in invoices], skb)
	candidates = [
		invoice for invoice in invoices if invoice.name not in other_skb and get_ppn(invoice) > 0
	]

	incomplete = [invoice.name for invoice in candidates if not has_coretax_data(invoice)]
	if incomplete:
		frappe.msgprint(
			_("Skipped, Coretax data (Tax Invoice No, DPP, PPN) is incomplete: {0}").format(
				", ".join(incomplete)
			)
		)

	return [get_row_values(invoice) for invoice in candidates if has_coretax_data(invoice)]
