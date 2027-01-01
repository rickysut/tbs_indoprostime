"""Sembunyikan In Words di Vendor Invoice.

Menyetel `hidden` lewat Customize Form tidak bertahan: `set_dynamic_labels()` di
`erpnext/public/js/controllers/transaction.js` memanggil
`toggle_display("base_in_words", currency != company_currency)` setiap kali valas
atau kurs berubah, dan itu menimpa `hidden`.

`depends_on` disimpan terpisah oleh frappe sebagai `hidden_due_to_dependency`
(`form/layout.js`), jadi `toggle_display` tidak bisa membatalkannya.
"""

import frappe

FIELDS = ("in_words", "base_in_words")


def execute():
	for fieldname in FIELDS:
		frappe.make_property_setter(
			{
				"doctype": "Purchase Invoice",
				"fieldname": fieldname,
				"property": "depends_on",
				"value": "eval: false",
				"property_type": "Code",
			},
			is_system_generated=False,
		)
