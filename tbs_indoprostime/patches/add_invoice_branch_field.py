"""Cabang di Customer Invoice.

`invoice.BRANCH` di FoxPro: 24.145 JHO dan 196 SUB dari 24.343 invoice 2025+.
Field ini sudah ada di Sales Order dan Purchase Invoice, tapi terlewat di Sales
Invoice -- padahal `public/js/customer_invoice.js` sudah menyalinnya dari Sales
Order sejak awal, jadi nilainya hilang diam-diam.

Disamakan dengan Purchase Invoice: Link ke Branch, setelah custom_division,
dan tampil di list view.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	create_custom_fields(
		{
			"Sales Invoice": [
				{
					"fieldname": "custom_branch",
					"label": "Branch",
					"fieldtype": "Link",
					"options": "Branch",
					"insert_after": "custom_division",
					"no_copy": 1,
					# Pola yang sama dengan custom_division di Sales Invoice: diambil
					# dari Sales Order lewat fetch_from, tanpa kode server. Purchase
					# Invoice butuh set_division() karena link SO-nya ada di baris,
					# bukan di header.
					"fetch_from": "custom_customer_order.custom_branch",
					"fetch_if_empty": 1,
					"read_only": 1,
				}
			]
		}
	)
	frappe.make_property_setter(
		{
			"doctype": "Sales Invoice",
			"fieldname": "custom_branch",
			"property": "in_list_view",
			"value": 1,
			"property_type": "Check",
		},
		is_system_generated=False,
	)
	backfill()


def backfill():
	"""Isi cabang invoice yang sudah ada dari Sales Order-nya."""
	rows = frappe.get_all(
		"Sales Invoice",
		filters={"custom_customer_order": ("is", "set"), "custom_branch": ("is", "not set")},
		fields=["name", "custom_customer_order"],
	)
	branches = {}
	for row in rows:
		if row.custom_customer_order not in branches:
			branches[row.custom_customer_order] = frappe.db.get_value(
				"Sales Order", row.custom_customer_order, "custom_branch"
			)
		branch = branches[row.custom_customer_order]
		if branch:
			frappe.db.set_value("Sales Invoice", row.name, "custom_branch", branch,
				update_modified=False)
	print(f"  cabang diisi pada {sum(1 for r in rows if branches.get(r.custom_customer_order))} invoice")
