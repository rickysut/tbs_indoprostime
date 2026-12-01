import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, date_diff, flt

from tbs_indoprostime.tbs_indoprostime.utils.sales_tax import get_ppn

INVOICE_FIELDS = [
	"name",
	"docstatus",
	"company",
	"customer",
	"currency",
	"outstanding_amount",
	"posting_date",
	"due_date",
	"net_total",
	"total_taxes_and_charges",
	"custom_pph_amount",
	"custom_materai_amount",
	"grand_total",
	"custom_customer_order",
	"custom_ttf_no",
]


class TandaTerimaFaktur(Document):
	def validate(self):
		self.set_invoice_details()
		self.total_invoices = len(self.items)
		self.net_total = sum(flt(row.net_total) for row in self.items)
		self.tax_total = sum(flt(row.tax_amount) for row in self.items)
		self.pph_total = sum(flt(row.pph_amount) for row in self.items)
		self.materai_total = sum(flt(row.materai_amount) for row in self.items)
		self.grand_total = sum(flt(row.grand_total) for row in self.items)
		if not self.ref_no:
			self.ref_no = f"IPT-{self.name[-4:]}"

	def before_update_after_submit(self):
		invoices = get_invoice_map([row.sales_invoice for row in self.items])
		for row in self.items:
			row.due_date = get_ttf_due_date(invoices[row.sales_invoice], self.received_date)

	def on_submit(self):
		names = [row.sales_invoice for row in self.items]
		frappe.db.set_value("Sales Invoice", {"name": ("in", names)}, "custom_ttf_no", self.name)

	def on_cancel(self):
		frappe.db.set_value("Sales Invoice", {"custom_ttf_no": self.name}, "custom_ttf_no", None)

	def set_invoice_details(self):
		names = [row.sales_invoice for row in self.items]
		# Row lock so two TTF cannot claim the same invoice at the same time
		invoices = get_invoice_map(names, for_update=True)
		other_ttf = get_invoices_in_other_ttf(names, self.name)
		hawb = get_hawb_map(invoices.values())
		used = set()

		for row in self.items:
			invoice = invoices[row.sales_invoice]
			if invoice.name in used:
				frappe.throw(_("Row {0}: Sales Invoice {1} is duplicated").format(row.idx, invoice.name))
			used.add(invoice.name)

			if invoice.docstatus != 1:
				frappe.throw(_("Row {0}: Sales Invoice {1} is not submitted").format(row.idx, invoice.name))
			if (invoice.company, invoice.customer, invoice.currency) != (
				self.company,
				self.customer,
				self.currency,
			):
				frappe.throw(
					_("Row {0}: Company, Customer or Currency does not match Sales Invoice {1}").format(
						row.idx, invoice.name
					)
				)
			if flt(invoice.outstanding_amount) <= 0:
				frappe.throw(
					_("Row {0}: Sales Invoice {1} has no outstanding amount").format(row.idx, invoice.name)
				)

			existing = other_ttf.get(invoice.name)
			if not existing and invoice.custom_ttf_no != self.name:
				existing = invoice.custom_ttf_no
			if existing:
				frappe.throw(
					_("Row {0}: Sales Invoice {1} is already in {2}").format(row.idx, invoice.name, existing)
				)

			row.update(get_row_values(invoice, self.received_date))
			row.hawb = row.hawb or hawb.get(invoice.custom_customer_order)


def get_invoice_map(names, for_update=False):
	invoices = frappe.db.get_values(
		"Sales Invoice", {"name": ("in", names)}, INVOICE_FIELDS, as_dict=True, for_update=for_update
	)
	return {invoice.name: invoice for invoice in invoices}


def get_invoices_in_other_ttf(names, current_ttf):
	"""Return {sales_invoice: ttf} for invoices used by another draft or submitted TTF."""
	rows = frappe.get_all(
		"Tanda Terima Faktur Item",
		filters={
			"sales_invoice": ("in", names),
			"docstatus": ("<", 2),
			"parent": ("!=", current_ttf or ""),
		},
		fields=["sales_invoice", "parent"],
	)
	return {row.sales_invoice: row.parent for row in rows}


def get_hawb_map(invoices):
	orders = [invoice.custom_customer_order for invoice in invoices if invoice.custom_customer_order]
	if not orders:
		return {}
	rows = frappe.get_all(
		"Sales Order", filters={"name": ("in", orders)}, fields=["name", "custom_hawb", "custom_hbl"]
	)
	return {row.name: row.custom_hawb or row.custom_hbl for row in rows}


def get_ttf_due_date(invoice, received_date=None):
	"""Term of payment of the invoice, counted from the received date (invoice date if not received)."""
	term_days = date_diff(invoice.due_date, invoice.posting_date) if invoice.due_date else 0
	return add_days(received_date or invoice.posting_date, term_days)


def get_row_values(invoice, received_date=None):
	return {
		"sales_invoice": invoice.name,
		"posting_date": invoice.posting_date,
		"due_date": get_ttf_due_date(invoice, received_date),
		"sales_order": invoice.custom_customer_order,
		"net_total": invoice.net_total,
		"tax_amount": get_ppn(invoice),
		"pph_amount": invoice.custom_pph_amount,
		"materai_amount": invoice.custom_materai_amount,
		"grand_total": invoice.grand_total,
	}


@frappe.whitelist()
def get_outstanding_invoices(company, customer, currency, received_date=None, ttf=None):
	frappe.has_permission("Tanda Terima Faktur", "write", throw=True)

	invoices = frappe.get_list(
		"Sales Invoice",
		filters={
			"docstatus": 1,
			"company": company,
			"customer": customer,
			"currency": currency,
			"outstanding_amount": (">", 0),
			"custom_ttf_no": ("is", "not set"),
		},
		fields=INVOICE_FIELDS,
		order_by="posting_date asc, name asc",
		limit_page_length=0,
	)
	if not invoices:
		return []

	other_ttf = get_invoices_in_other_ttf([invoice.name for invoice in invoices], ttf)
	hawb = get_hawb_map(invoices)

	return [
		{**get_row_values(invoice, received_date), "hawb": hawb.get(invoice.custom_customer_order)}
		for invoice in invoices
		if invoice.name not in other_ttf
	]
