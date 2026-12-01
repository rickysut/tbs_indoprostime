import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	coretax = {"allow_on_submit": 1, "no_copy": 1}
	idr = {"fieldtype": "Currency", "options": "Company:company:default_currency"}

	fields = {
		"Company": [
			{
				"fieldname": "custom_pph23_account",
				"label": "PPh 23 Prepaid Account",
				"fieldtype": "Link",
				"options": "Account",
				"insert_after": "default_income_account",
			},
			{
				"fieldname": "custom_non_ppn_tax_template",
				"label": "Non PPN Item Tax Template",
				"fieldtype": "Link",
				"options": "Item Tax Template",
				"insert_after": "custom_pph23_account",
			},
			{
				"fieldname": "custom_materai_account",
				"label": "Materai Account",
				"fieldtype": "Link",
				"options": "Account",
				"insert_after": "custom_non_ppn_tax_template",
			},
		],
		"Customer": [
			{"fieldname": "custom_materai", "label": "Materai", "fieldtype": "Check", "insert_after": "tax_id"}
		],
		"Sales Invoice": [
			{
				"fieldname": "custom_tax_section",
				"label": "Faktur Pajak (Coretax)",
				"fieldtype": "Section Break",
				"insert_after": "other_charges_calculation",
			},
			{
				**coretax,
				"fieldname": "custom_tax_invoice_no",
				"label": "Tax Invoice No",
				"fieldtype": "Data",
				"search_index": 1,
				"in_standard_filter": 1,
				"insert_after": "custom_tax_section",
			},
			{
				**coretax,
				"fieldname": "custom_tax_invoice_date",
				"label": "Tax Invoice Date",
				"fieldtype": "Date",
				"insert_after": "custom_tax_invoice_no",
			},
			{
				"fieldname": "custom_tax_column",
				"fieldtype": "Column Break",
				"insert_after": "custom_tax_invoice_date",
			},
			{
				**coretax,
				**idr,
				"fieldname": "custom_tax_dpp",
				"label": "DPP (Coretax)",
				"insert_after": "custom_tax_column",
			},
			{
				**coretax,
				**idr,
				"fieldname": "custom_tax_vat",
				"label": "PPN (Coretax)",
				"insert_after": "custom_tax_dpp",
			},
			{
				"fieldname": "custom_pph_amount",
				"label": "PPh 23",
				"fieldtype": "Currency",
				"options": "currency",
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "custom_tax_vat",
			},
			{
				"fieldname": "custom_materai",
				"label": "Materai",
				"fieldtype": "Select",
				"options": "\nYes\nNo",
				"description": "Leave empty to follow the Customer",
				"no_copy": 1,
				"insert_after": "custom_pph_amount",
			},
			{
				"fieldname": "custom_materai_amount",
				"label": "Materai Amount",
				"fieldtype": "Currency",
				"options": "currency",
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "custom_materai",
			},
		],
	}

	# The Item flags were created on the site by hand, add them only where they do not exist yet
	for fieldname, label in (("custom_taxable", "Taxable"), ("custom_pph", "PPH")):
		if not frappe.db.exists("Custom Field", {"dt": "Item", "fieldname": fieldname}):
			fields.setdefault("Item", []).append(
				{"fieldname": fieldname, "label": label, "fieldtype": "Check", "insert_after": "item_group"}
			)

	create_custom_fields(fields)
