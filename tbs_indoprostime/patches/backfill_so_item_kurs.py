import frappe


def execute():
	"""Isi kurs baris SO lama dari kurs header Sales Order.

	Baris yang dibuat sebelum custom_kurs ada punya biaya tapi kurs 0.
	"""
	frappe.db.sql(
		"""
		update `tabSales Order Item` soi
		join `tabSales Order` so on so.name = soi.parent
		set soi.custom_kurs = ifnull(so.custom_kurs, 1)
		where ifnull(soi.custom_cost, 0) > 0
			and ifnull(soi.custom_kurs, 0) = 0
			and ifnull(so.custom_kurs, 0) > 0
		"""
	)
