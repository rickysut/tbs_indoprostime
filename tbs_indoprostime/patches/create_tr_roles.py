"""Role otorisasi Temporary Receipt, padanan hak menu FoxPro.

main.prg memakai angka menu: 10 (edit TR milik operator lain), 12 (UN-PAY /
UN-CANCEL / UN-POST), 1 (VOID). Di sini masing-masing jadi satu Role; Role-nya
hanya penanda otorisasi; permission DocType-nya ada di temporary_receipt.json.
TR Staff adalah role entry biasa: input, simpan, PAY/POST.
"""

import frappe

ROLES = (
	"TR Staff",
	"TR Supervisor",
	"TR Reversal Manager",
	"TR Void Manager",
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
