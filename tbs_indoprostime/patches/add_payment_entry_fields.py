from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	"""Custom field Payment Entry agar sepadan dengan AR/AP Payment FoxPro.

	Sisa field FoxPro sudah ada di Payment Entry standar: ref_no -> reference_no,
	bank clearing -> clearance_date, discount -> tabel Deductions or Loss,
	remark -> remarks. Point adjustment tidak dipakai.
	"""
	create_custom_fields(
		{
			"Payment Entry": [
				{
					"fieldname": "custom_staff",
					"label": "Staff",
					"fieldtype": "Link",
					"options": "Employee",
					"insert_after": "mode_of_payment",
				},
				{
					"fieldname": "custom_staff_name",
					"label": "Staff Name",
					"fieldtype": "Data",
					"fetch_from": "custom_staff.employee_name",
					"insert_after": "custom_staff",
					"read_only": 1,
					"depends_on": "custom_staff",
				},
				{
					"fieldname": "custom_bank_name",
					"label": "Bank Name",
					"fieldtype": "Data",
					"insert_after": "reference_no",
					"description": "Nama bank penerbit cek/giro",
				},
			],
			"Payment Entry Reference": [
				{
					"fieldname": "custom_adjustment",
					"label": "Adjustment",
					"fieldtype": "Currency",
					"insert_after": "allocated_amount",
					"description": "Catatan selisih per invoice, tidak mempengaruhi alokasi maupun GL",
				},
				{
					"fieldname": "custom_refs",
					"label": "Refs",
					"fieldtype": "Data",
					"insert_after": "custom_adjustment",
				},
			],
		}
	)
