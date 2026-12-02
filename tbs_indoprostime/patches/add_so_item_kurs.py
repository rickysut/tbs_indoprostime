from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	"""Kurs biaya per baris SO, padanan sodtl.rate di FoxPro."""
	create_custom_fields(
		{
			"Sales Order Item": [
				{
					"fieldname": "custom_kurs",
					"fieldtype": "Float",
					"label": "Kurs",
					"read_only": 1,
					"no_copy": 1,
					"insert_after": "custom_total_cost",
				}
			]
		}
	)
