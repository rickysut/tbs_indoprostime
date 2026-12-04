import frappe


def execute():
	"""Ganti status Cash Advance 'Closed' jadi 'Completed'.

	Nilai lama tidak ada lagi di option field, jadi dokumen lama perlu diubah supaya
	status-nya tetap terbaca dan indicator-nya muncul.
	"""
	frappe.reload_doctype("Cash Advance", force=True)

	frappe.db.sql(
		"""
		update `tabCash Advance`
		set status = 'Completed'
		where status = 'Closed'
		"""
	)
