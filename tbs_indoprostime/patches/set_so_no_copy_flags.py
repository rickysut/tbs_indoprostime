import frappe

# Stempel dokumen hilir dan penanda status POST/VOID. Keenamnya tidak boleh ikut
# tersalin saat Duplicate, Duplicate From, atau Generate Air/Sea Clearance:
# frappe.model.copy_doc (frappe/public/js/frappe/model/create_new.js) menyalin
# setiap field ber-no_copy = 0, termasuk baris anak tabel. Tanpa flag ini SO baru
# lahir seolah sudah difakturkan dan sudah di-POST, sehingga:
#   - validate_post_conditions syarat 3 lolos palsu (bisa POST tanpa invoice),
#   - _check_locked_items mengunci baris yang belum punya dokumen apa pun,
#   - _upsert_rate_item melewati baris itu sehingga tarif otomatis tidak terpasang,
#   - validate_void_allowed memblok VOID,
#   - custom_posted yang tersalin membuat SO tidak terhitung sebagai open SO,
#     jadi cap Division.max_open_so bisa dilewati.
# custom_ntr dan custom_pv_no sudah no_copy = 1 sejak add_tr_pv_so_item_fields.
NO_COPY_FIELDS = (
	("Sales Order", "custom_posted"),
	("Sales Order", "custom_voided"),
	("Sales Order Item", "custom_customer_invoice"),
	("Sales Order Item", "custom_customer_invoice_item"),
	("Sales Order Item", "custom_purchase_invoice"),
	("Sales Order Item", "custom_purchase_invoice_item"),
)


def execute():
	"""Set no_copy = 1 pada field stempel invoice dan penanda POST/VOID.

	Idempoten: field yang sudah no_copy = 1 dilewati, begitu juga Custom Field
	yang belum ada di site ini. Keenam field itu dibuat lewat Customize Form,
	bukan oleh patch, jadi tidak dijamin ada di setiap site.

	no_copy hanya mempengaruhi penyalinan dokumen, bukan kolom database, jadi
	cukup bersihkan cache DocType; frappe.db.updatedb tidak diperlukan.
	"""
	touched = set()

	for doctype, fieldname in NO_COPY_FIELDS:
		name = f"{doctype}-{fieldname}"
		if not frappe.db.exists("Custom Field", name):
			continue
		if frappe.db.get_value("Custom Field", name, "no_copy"):
			continue

		frappe.db.set_value("Custom Field", name, "no_copy", 1)
		touched.add(doctype)

	for doctype in touched:
		frappe.clear_cache(doctype=doctype)
