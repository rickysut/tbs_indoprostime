import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

# User itu core DocType, jadi Customize Form menolaknya
# ("Core DocTypes cannot be customized." — frappe/custom/doctype/customize_form/customize_form.py).
# Satu-satunya cara yang upgrade-safe adalah Property Setter lewat patch.


def execute():
	"""Jadikan field Username di User wajib diisi."""
	make_property_setter(
		"User",
		"username",
		"reqd",
		1,
		"Check",
		validate_fields_for_doctype=False,
	)

	frappe.clear_cache(doctype="User")
