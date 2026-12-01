from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	create_custom_fields(
		{
			"Sales Invoice": [
				{
					"fieldname": "custom_ttf_no",
					"label": "TTF No",
					"fieldtype": "Link",
					"options": "Tanda Terima Faktur",
					"insert_after": "custom_customer_order",
					"read_only": 1,
					"no_copy": 1,
					"print_hide": 1,
				}
			]
		}
	)
