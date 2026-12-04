// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.ui.form.on("Giro Type", {
	setup(frm) {
		["debit_account", "credit_account"].forEach((field) => {
			frm.set_query(field, () => ({
				filters: { company: frm.doc.company, is_group: 0 },
			}));
		});
	},

	refresh(frm) {
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},
});
