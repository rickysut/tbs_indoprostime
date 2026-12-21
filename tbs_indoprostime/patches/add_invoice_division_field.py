"""Field Division di Sales Invoice dan Purchase Invoice.

Dipakai filter Divisi di laporan AR/AP (padanan FoxPro `ar_statement`,
`ar_outstanding`, `ap_outstanding` yang punya pilihan ALL/AE/AI/SE/SI/DE/DI).
Lihat `foxpro/ar-ap-statement.md` §4.

Sales Invoice mengambilnya langsung dari `custom_customer_order` lewat fetch_from.
Purchase Invoice menyimpan link Sales Order di item, bukan di header, jadi
nilainya diisi controller di `utils/purchase_invoice.py`.
"""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	create_custom_fields(
		{
			"Sales Invoice": [
				{
					"fieldname": "custom_division",
					"label": "Division",
					"fieldtype": "Link",
					"options": "Division",
					"insert_after": "custom_customer_order",
					"fetch_from": "custom_customer_order.custom_division",
					"fetch_if_empty": 1,
					"read_only": 1,
					"no_copy": 1,
					"print_hide": 1,
				}
			],
			"Purchase Invoice": [
				{
					"fieldname": "custom_division",
					"label": "Division",
					"fieldtype": "Link",
					"options": "Division",
					"insert_after": "company",
					"read_only": 1,
					"no_copy": 1,
					"print_hide": 1,
				}
			],
		}
	)
