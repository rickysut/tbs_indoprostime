"""Valas job dan kurs job di Customer Invoice.

FoxPro menagih dalam valas yang boleh berbeda dari valas harga job-nya.
`invoice.VAL_JOB` + `invoice.RATE_JOB` menyimpan valas dan kurs job, sementara
`invoice.VALAS` adalah valas tagihannya. Di baris, `LINEITEM.AMT_ORIG` adalah
nilai dalam valas job dan `LINEITEM.AMOUNT` nilai tertagih, dengan
`AMOUNT = AMT_ORIG * RATE_JOB`.

Contoh INV 153509: job USD, ditagih IDR pada kurs 18.400 -- baris SI508
AMT_ORIG USD 30 menjadi AMOUNT IDR 552.000.

Dari 24.343 invoice 2025+ yang tidak voided, 2.322 (9,5 %) bervalas job USD
tetapi ditagih IDR. Lihat `foxpro/so-foxpro-vs-erpnext.md` Gap 2.

`custom_valas` dan `custom_kurs` di Sales Invoice Item sudah lebih dulu ditulis
oleh `public/js/customer_invoice.js`, tetapi field-nya tidak pernah ada -- jadi
nilainya hilang diam-diam. Patch ini membuatnya, sekalian memberinya arti yang
sama dengan FoxPro: valas job dan kurs job per baris.
"""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	create_custom_fields(
		{
			"Sales Invoice": [
				{
					"fieldname": "custom_job_currency",
					"label": "Job Currency",
					"fieldtype": "Link",
					"options": "Currency",
					"insert_after": "custom_invoice_type",
					"no_copy": 1,
					"description": (
						"Valas harga job. Kalau berbeda dari valas invoice, "
						"nilai baris dikonversi dengan Job Rate."
					),
				},
				{
					"fieldname": "custom_job_rate",
					"label": "Job Rate",
					"fieldtype": "Float",
					"precision": "9",
					"default": "1",
					"insert_after": "custom_job_currency",
					"no_copy": 1,
				},
			],
			"Sales Invoice Item": [
				{
					"fieldname": "custom_valas",
					"label": "Job Currency",
					"fieldtype": "Link",
					"options": "Currency",
					"insert_after": "rate",
					"read_only": 1,
					"print_hide": 1,
				},
				{
					"fieldname": "custom_kurs",
					"label": "Job Rate",
					"fieldtype": "Float",
					"precision": "9",
					"insert_after": "custom_valas",
					"read_only": 1,
					"print_hide": 1,
				},
				{
					"fieldname": "custom_job_amount",
					"label": "Job Amount",
					"fieldtype": "Currency",
					"options": "custom_valas",
					"insert_after": "custom_kurs",
					"read_only": 1,
					"print_hide": 1,
					"description": "Padanan LINEITEM.AMT_ORIG: nilai baris dalam valas job.",
				},
			],
		}
	)
