import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

# PPN tidak dihitung di Sales Order, melainkan saat Sales Invoice
# (utils/sales_tax.py, berdasarkan Sales Order Item.custom_taxable). Jadi seluruh
# field pajak bawaan ERPNext di SO disembunyikan supaya tidak terisi tanpa sengaja.
# custom_taxable / custom_reimbust sengaja dibiarkan tampil: keduanya penentu
# pemecahan Customer Invoice (T / D / C).
HIDDEN_FIELDS = (
	"taxes_section",
	"tax_category",
	"taxes_and_charges",
	"taxes",
	"total_taxes_and_charges",
	"base_total_taxes_and_charges",
	"other_charges_calculation",
)


def execute():
	"""Sembunyikan field Taxes and Charges di Sales Order lewat Property Setter."""
	for fieldname in HIDDEN_FIELDS:
		make_property_setter(
			"Sales Order",
			fieldname,
			"hidden",
			1,
			"Check",
			validate_fields_for_doctype=False,
		)

	frappe.clear_cache(doctype="Sales Order")
