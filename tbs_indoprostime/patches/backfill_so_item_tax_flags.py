import frappe


def execute():
	"""Backfill taxable / reimbursement flags on existing SO lines from the Item master."""
	frappe.db.sql(
		"""
		update `tabSales Order Item` soi
		inner join tabItem it on it.name = soi.item_code
		set soi.custom_taxable = ifnull(it.custom_taxable, 0),
			soi.custom_reimbust = ifnull(it.custom_reimbust, 0)
		"""
	)
