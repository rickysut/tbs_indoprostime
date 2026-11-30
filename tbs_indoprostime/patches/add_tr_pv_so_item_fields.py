from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	common = {"fieldtype": "Link", "read_only": 1, "no_copy": 1}
	create_custom_fields(
		{
			"Sales Order Item": [
				{
					**common,
					"fieldname": "custom_ntr",
					"label": "TR No",
					"options": "Temporary Receipt",
					"insert_after": "custom_purchase_invoice_item",
				},
				{
					**common,
					"fieldname": "custom_pv_no",
					"label": "PV No",
					"options": "Payment Voucher",
					"insert_after": "custom_ntr",
				},
			]
		}
	)
