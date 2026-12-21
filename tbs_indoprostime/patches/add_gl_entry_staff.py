from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	"""Custom field Staff di GL Entry, padanan journal.staff FoxPro.

	Di FoxPro kolom itu terisi di 1.236.409 dari 2.000.505 baris jurnal, hampir
	semuanya baris kas/bank (source FN). Dipakai filter dan kolom Staff di
	`IPT - View Daily Ledger`. Lihat `foxpro/gl-trial-ledger.md` §3.

	Diisi `utils/accounting.py:post_gl_entries` untuk semua dokumen app ini yang
	menjurnal; data lama diisi `backfill_gl_entry_staff`.
	"""
	create_custom_fields(
		{
			"GL Entry": [
				{
					"fieldname": "custom_staff",
					"label": "Staff",
					"fieldtype": "Link",
					"options": "Employee",
					"insert_after": "custom_job_no",
					"read_only": 1,
					"no_copy": 1,
					"search_index": 1,
				},
			],
		},
		ignore_validate=True,
	)
