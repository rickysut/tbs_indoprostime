"""Sembunyikan In Words di Vendor Invoice dan Customer Invoice.

Menyetel `hidden` lewat Customize Form tidak bertahan: `set_dynamic_labels()` di
`erpnext/public/js/controllers/transaction.js` memanggil
`toggle_display("base_in_words", currency != company_currency)` setiap kali valas
atau kurs berubah, dan itu menimpa `hidden`.

`depends_on` disimpan terpisah oleh frappe sebagai `hidden_due_to_dependency`
(`form/layout.js`), jadi `toggle_display` tidak bisa membatalkannya.
"""

import frappe

FIELDS = ("in_words", "base_in_words")
DOCTYPES = ("Purchase Invoice", "Sales Invoice")


def execute():
	for doctype, fieldname in ((d, f) for d in DOCTYPES for f in FIELDS):
		frappe.make_property_setter(
			{
				"doctype": doctype,
				"fieldname": fieldname,
				"property": "depends_on",
				"value": "eval: false",
				"property_type": "Code",
			},
			is_system_generated=False,
		)
