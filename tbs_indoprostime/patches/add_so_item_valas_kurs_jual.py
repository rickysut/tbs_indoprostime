from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	"""Per-line currency and selling rate on the SO, mirroring AELINE.VALAS and AELINE.ARATE.

	FoxPro stores one VALAS per line (taken from the Item master) with two rates:
	ARATE (selling) and RATE (buying), both from the RATE.DBF lookup. The FoxPro SO
	header has VALAS/VALRATE but no program ever reads them - they are defaults only.

	Used for per-order profit: Revenue = amount * custom_kurs_jual,
	COGS = custom_total_cost * custom_kurs. ERPNext standard totals are unaffected.

	Note: this patch only guarantees the columns exist before the backfill patch runs.
	The field definitions (label, order, read_only, read_only_depends_on) live in
	fixtures/custom_field.json - sync_fixtures runs AFTER patches (frappe/migrate.py),
	so fixtures win. Change them there, not here.
	"""
	create_custom_fields(
		{
			"Sales Order Item": [
				{
					"fieldname": "custom_valas",
					"fieldtype": "Link",
					"options": "Currency",
					"label": "Valas",
					"no_copy": 1,
					"insert_after": "custom_total_cost",
				},
				{
					"fieldname": "custom_kurs_jual",
					"fieldtype": "Float",
					"label": "Kurs Jual",
					"no_copy": 1,
					"insert_after": "custom_kurs",
				},
			]
		}
	)
