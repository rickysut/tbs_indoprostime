from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	create_custom_fields(
		{
			"Sales Invoice": [
				{
					"fieldname": "custom_skb_no",
					"label": "SKB No",
					"fieldtype": "Link",
					"options": "SKB Invoice",
					"insert_after": "custom_ttf_no",
					"read_only": 1,
					"no_copy": 1,
					"print_hide": 1,
				}
			],
			"Customer": [
				{
					"fieldname": "custom_use_skb",
					"label": "Use SKB",
					"fieldtype": "Check",
					"insert_after": "custom_materai",
				}
			],
		}
	)
