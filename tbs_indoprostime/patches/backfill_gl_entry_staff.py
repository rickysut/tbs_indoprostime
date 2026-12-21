import frappe

# Dokumen app ini yang menjurnal, dan nama field staff-nya masing-masing.
# Cash Advance memakai `employee`, sisanya `staff`.
SOURCES = {
	"Temporary Receipt": "staff",
	"Payment Voucher": "staff",
	"Cash Entry": "staff",
	"Giro": "staff",
	"Deposit Entry": "staff",
	"Cash Advance": "employee",
	"Cash Advance Settlement": "employee",
}


def execute():
	"""Isi GL Entry.custom_staff untuk jurnal yang sudah terlanjur dibuat.

	Hanya baris yang masih kosong yang diisi, supaya aman diulang dan tidak
	menimpa nilai yang sudah benar.
	"""
	frappe.reload_doctype("GL Entry")

	for voucher_type, field in SOURCES.items():
		if not frappe.db.table_exists(voucher_type) or not frappe.db.has_column(voucher_type, field):
			continue

		frappe.db.sql(
			"""
			UPDATE `tabGL Entry` gle
			JOIN `tab{voucher_type}` src ON src.name = gle.voucher_no
			SET gle.custom_staff = src.`{field}`
			WHERE gle.voucher_type = %(voucher_type)s
				AND IFNULL(gle.custom_staff, '') = ''
				AND IFNULL(src.`{field}`, '') != ''
			""".format(voucher_type=voucher_type, field=field),
			{"voucher_type": voucher_type},
		)
