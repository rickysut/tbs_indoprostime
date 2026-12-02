// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.ui.form.on("Company Group", {
	refresh(frm) {
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},
});
