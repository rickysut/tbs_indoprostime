import frappe

# Audit actions worth their own trail: POST, UN-POST, VOID, and INV are all
# written with db_set / db.set_value(update_modified=False), which bypasses
# Version, so without this the document keeps no record of who did it.
# Padanan FoxPro: ai_log.dbf (TYPES = EDIT/INV/AC/POST/UN-POST/VOID).
AUDIT_PREFIX = "Audit"


def log_audit(doctype, name, action, detail=None, link_doctype=None, link_name=None):
    """Catat satu aksi audit ke Activity Log.

    doctype/name adalah dokumen yang dicatat jejaknya. link_doctype/link_name
    untuk dokumen lain yang memicu aksi itu, misal Sales Invoice yang membuat
    audit INV pada Sales Order-nya; keduanya harus diisi berpasangan.

    Pola sama dengan print_log.log_print_activity, bedanya ini dipanggil dari
    controller (server), bukan dari form.

    Gagal menulis log tidak boleh menggagalkan aksinya, jadi error ditelan dan
    dicatat ke Error Log.
    """
    if not doctype or not name:
        return

    try:
        frappe.get_doc(
            {
                "doctype": "Activity Log",
                "subject": f"{AUDIT_PREFIX}: {action} {doctype} {name}",
                "content": detail or None,
                "reference_doctype": doctype,
                "reference_name": name,
                "link_doctype": link_doctype if (link_doctype and link_name) else None,
                "link_name": link_name if (link_doctype and link_name) else None,
                "user": frappe.session.user,
                "status": "Success",
            }
        ).insert(ignore_permissions=True)
    except Exception:
        frappe.log_error(title="Audit Log Failed", message=frappe.get_traceback())
