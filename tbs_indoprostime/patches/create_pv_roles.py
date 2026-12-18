"""Role otorisasi Payment Voucher.

PV Staff: entry, simpan, POST (submit). PV Manager: tambah UN-POST (cancel),
amend, hapus, ubah PV operator lain, dan cetak ulang PV yang sudah POST —
padanan hak menu FoxPro pventry.scx (cmdedit hak 7, cmdprint, cmdPost).
Permission DocType-nya ada di payment_voucher.json.
"""

import frappe

ROLES = (
	"PV Staff",
	"PV Manager",
)


def execute():
	for role in ROLES:
		if frappe.db.exists("Role", role):
			continue
		frappe.get_doc(
			{
				"doctype": "Role",
				"role_name": role,
				"desk_access": 1,
			}
		).insert(ignore_permissions=True)
