from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	"""Taxable and reimbursement flags per SO line, mirroring AILINE.TAXABLE / REIMBUST.

	FoxPro copies both from the Item master when a line is added
	(getsoitem.prg: `taxable with item.taxable`) and lets the user override them;
	1-18% of historical lines differ from their master, so the value is a snapshot
	on the line, not a live lookup.

	They drive how a Customer Invoice is split: faiordentry.scx TmbItem.Click picks
	lines by `valas = qval and taxable` (T), `and reimbust` (D), `and not taxable` (C)
	or everything (H), always excluding lines already invoiced.

	Note: field definitions live in fixtures/custom_field.json; sync_fixtures runs
	AFTER patches (frappe/migrate.py), so fixtures win. Change them there.
	"""
	create_custom_fields(
		{
			"Sales Order Item": [
				{
					"fieldname": "custom_taxable",
					"fieldtype": "Check",
					"label": "Taxable",
					"insert_after": "custom_kurs_jual",
				},
				{
					"fieldname": "custom_reimbust",
					"fieldtype": "Check",
					"label": "Reimbust",
					"insert_after": "custom_taxable",
				},
			]
		}
	)
