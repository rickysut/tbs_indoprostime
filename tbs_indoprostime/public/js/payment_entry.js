// Copyright (c) 2026, Team ERP and Contributors
// For license information, please see license.txt

// Tambahan untuk Payment Entry milik ERPNext. Form script bawaannya tetap jalan.
frappe.ui.form.on("Payment Entry", {
	refresh(frm) {
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},
});
