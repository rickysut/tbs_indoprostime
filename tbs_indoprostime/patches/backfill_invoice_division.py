"""Isi Division invoice lama dari Sales Order-nya.

Hanya mengisi baris yang `custom_division`-nya masih kosong; invoice tanpa Sales
Order dibiarkan kosong. Pasangan dari add_invoice_division_field.
"""

import frappe


def execute():
	frappe.reload_doctype("Sales Invoice")
	frappe.reload_doctype("Purchase Invoice")

	frappe.db.sql(
		"""
		UPDATE `tabSales Invoice` si
		JOIN `tabSales Order` so ON so.name = si.custom_customer_order
		SET si.custom_division = so.custom_division
		WHERE IFNULL(si.custom_division, '') = ''
		  AND IFNULL(so.custom_division, '') != ''
		"""
	)

	# Purchase Invoice menyimpan link SO di item, jadi divisinya diambil dari
	# baris ber-idx terkecil yang punya custom_customer_order.
	frappe.db.sql(
		"""
		UPDATE `tabPurchase Invoice` pi
		JOIN (
			SELECT pi_item.parent, MIN(pi_item.idx) AS idx
			FROM `tabPurchase Invoice Item` pi_item
			WHERE IFNULL(pi_item.custom_customer_order, '') != ''
			GROUP BY pi_item.parent
		) first_row ON first_row.parent = pi.name
		JOIN `tabPurchase Invoice Item` pi_item
			ON pi_item.parent = first_row.parent AND pi_item.idx = first_row.idx
		JOIN `tabSales Order` so ON so.name = pi_item.custom_customer_order
		SET pi.custom_division = so.custom_division
		WHERE IFNULL(pi.custom_division, '') = ''
		  AND IFNULL(so.custom_division, '') != ''
		"""
	)
