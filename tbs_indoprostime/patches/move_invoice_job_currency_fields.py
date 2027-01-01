"""Pindahkan Job Currency dan Job Rate ke bawah Currency.

Versi pertama `add_invoice_job_currency` menaruhnya setelah `custom_invoice_type`,
jadi letaknya di kolom kanan, jauh dari Currency yang jadi pasangannya.

Patch tersendiri karena `add_invoice_job_currency` sudah terlanjur jalan di site
yang ada; di site baru urutannya sudah benar sejak awal.
"""

import frappe

MOVES = (("custom_job_currency", "currency"), ("custom_job_rate", "custom_job_currency"))


def execute():
	for fieldname, insert_after in MOVES:
		name = frappe.db.get_value(
			"Custom Field", {"dt": "Sales Invoice", "fieldname": fieldname}, "name"
		)
		if name:
			frappe.db.set_value("Custom Field", name, "insert_after", insert_after)
	frappe.clear_cache(doctype="Sales Invoice")
