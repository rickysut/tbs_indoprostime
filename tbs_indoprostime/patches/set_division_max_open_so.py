import frappe


# FoxPro MANAGER.DBF, label "MAX <DIV>" (memo in manager.FPT).
# 0 means no limit.
MAX_OPEN_SO = {
	"AE": 10,
	"AI": 200,
	"AC": 520,
	"SE": 60,
	"SI": 130,
	"SC": 250,
	"DE": 10,
	"DI": 10,
}


def execute():
	frappe.reload_doctype("Division", force=True)

	for division_code, limit in MAX_OPEN_SO.items():
		if not frappe.db.exists("Division", division_code):
			continue
		frappe.db.set_value("Division", division_code, "max_open_so", limit, update_modified=False)
