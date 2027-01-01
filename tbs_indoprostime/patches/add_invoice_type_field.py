"""Tipe Customer Invoice (T/D/H) berikut seri nomornya sendiri per tipe.

FoxPro `fbuatfaktur.scx` memecah satu Sales Order menjadi beberapa invoice:
baris disaring `valas = qval` dan salah satu dari `taxable` (T) / `reimbust` (D)
/ semua (H), lalu tiap tipe mengambil nomor dari serinya sendiri
(`INVOICE TN/DN/HN NUMBER`). Lihat `foxpro/so-foxpro-vs-erpnext.md` Gap 2.

Dari 16.029 SO di 5 divisi aktif sejak 2025 lahir 22.994 Customer Invoice:
T 56,3 %, D 36,8 %, H 6,9 % (H hanya di AC dan SC). Porsi SO yang melahirkan
lebih dari satu invoice: 39,4 % (SI) sampai 84,8 % (SE).

Tipe C (Credit Note, nilai dibalik tanda) sengaja tidak dibuat: 3 dokumen dalam
2 tahun, dan ERPNext sudah punya `is_return`.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

INVOICE_SERIES = [
	"ACC-SINV-T-.YYYY.-",
	"ACC-SINV-D-.YYYY.-",
	"ACC-SINV-H-.YYYY.-",
]


def execute():
	create_custom_fields(
		{
			"Sales Invoice": [
				{
					"fieldname": "custom_invoice_type",
					"label": "Invoice Type",
					"fieldtype": "Select",
					# Kosong tetap sah: invoice yang dibuat manual, di luar alur
					# Customer Order, tidak punya tipe dan memakai seri bawaan.
					"options": "\nT\nD\nH",
					"insert_after": "custom_division",
					"no_copy": 1,
					"in_standard_filter": 1,
					"description": (
						"T = Taxable, D = Reimbursement, H = Gabungan. "
						"Menentukan seri nomor dan baris mana yang boleh ikut."
					),
				},
			],
		}
	)
	add_naming_series()


def add_naming_series():
	"""Tambahkan seri per tipe ke opsi naming_series Sales Invoice.

	Dipasang lewat Property Setter, bukan dengan mengubah DocType bawaan. Seri
	yang sudah ada dipertahankan, termasuk ACC-SINV-RET-.YYYY.- untuk retur.
	"""
	meta = frappe.get_meta("Sales Invoice")
	field = meta.get_field("naming_series")
	if not field:
		return

	options = [line.strip() for line in (field.options or "").split("\n")]
	missing = [series for series in INVOICE_SERIES if series not in options]
	if not missing:
		return

	frappe.make_property_setter(
		{
			"doctype": "Sales Invoice",
			"fieldname": "naming_series",
			"property": "options",
			"value": "\n".join(options + missing),
			"property_type": "Text",
		},
		is_system_generated=False,
	)
