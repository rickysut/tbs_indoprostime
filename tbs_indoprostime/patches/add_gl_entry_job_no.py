from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	"""Custom field Job No di GL Entry, padanan journal.job_no FoxPro.

	FoxPro mengisinya dengan divisi + nomor SO; di sini dipakai Job No (po_no
	Sales Order) supaya jurnal bisa ditelusuri per job.
	"""
	create_custom_fields(
		{
			"GL Entry": [
				{
					"fieldname": "custom_job_no",
					"label": "Job No",
					"fieldtype": "Data",
					"insert_after": "project",
					"read_only": 1,
					"no_copy": 1,
					"search_index": 1,
				},
			],
		},
		ignore_validate=True,
	)
