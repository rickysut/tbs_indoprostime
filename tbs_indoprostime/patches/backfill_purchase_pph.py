"""Tandai baris PPh 23 di Purchase Invoice lama.

Sekali jalan, memakai aturan teks FoxPro apa adanya (`vinvoice.scx`: deskripsi
mengandung 'PPH 23' atau 'PPH23'), karena itulah satu-satunya penanda yang ada
di data lama. Invoice baru memakai checkbox `custom_pph` per baris.

Aturan teks ini memang tidak bersih — di `VLINE.DBF` ada 'PPHN23' dan '(IPPH 23)'
yang tidak akan ikut tertandai di sini. Sisanya dibetulkan manual lewat checkbox.
"""

import frappe

PPH_LIKE = "(UPPER({field}) LIKE '%PPH 23%' OR UPPER({field}) LIKE '%PPH23%')"


def execute():
	frappe.reload_doctype("Purchase Invoice")
	frappe.reload_doctype("Purchase Invoice Item")

	frappe.db.sql(
		"""
		UPDATE `tabPurchase Invoice Item`
		SET custom_pph = 1
		WHERE IFNULL(custom_pph, 0) = 0
		  AND ({description} OR {item_name})
		""".format(
			description=PPH_LIKE.format(field="description"),
			item_name=PPH_LIKE.format(field="item_name"),
		)
	)

	# Header hanya disentuh kalau ada barisnya, supaya invoice lain tidak ikut berubah.
	frappe.db.sql(
		"""
		UPDATE `tabPurchase Invoice` pi
		SET pi.custom_pph_amount = (
			SELECT IFNULL(SUM(pi_item.amount), 0)
			FROM `tabPurchase Invoice Item` pi_item
			WHERE pi_item.parent = pi.name AND pi_item.custom_pph = 1
		)
		WHERE EXISTS (
			SELECT 1 FROM `tabPurchase Invoice Item` pi_item
			WHERE pi_item.parent = pi.name AND pi_item.custom_pph = 1
		)
		"""
	)
