import frappe

def set_custom_name(doc, method):
    if frappe.flags.in_setup_wizard or frappe.flags.in_install or frappe.flags.in_migrate:
        return
    if not doc.custom_code:
        frappe.throw(frappe._("Custom Code is required to create a Warehouse"))
    doc.name = doc.custom_code
