import frappe


def execute():
	"""Backfill per-line currency and selling rate on existing SOs from the header."""
	frappe.db.sql(
		"""
		update `tabSales Order Item` soi
		inner join `tabSales Order` so on so.name = soi.parent
		set soi.custom_valas = ifnull(nullif(so.custom_valas, ''), so.currency)
		where ifnull(soi.custom_valas, '') = ''
		"""
	)

	frappe.db.sql(
		"""
		update `tabSales Order Item` soi
		inner join `tabSales Order` so on so.name = soi.parent
		set soi.custom_kurs_jual = so.conversion_rate
		where ifnull(soi.custom_kurs_jual, 0) = 0
			and ifnull(so.conversion_rate, 0) > 0
		"""
	)
