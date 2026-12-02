frappe.ui.form.on("Cash Advance Settlement", {
	setup(frm) {
		frm.set_query("cash_advance", () => ({
			filters: {
				docstatus: 1,
				company: frm.doc.company,
				status: ["!=", "Closed"],
			},
		}));
		frm.set_query("cash_account", () => ({
			filters: {
				company: frm.doc.company,
				is_group: 0,
				account_type: ["in", ["Cash", "Bank"]],
			},
		}));
		frm.set_query("expense_account", "items", () => ({
			filters: { company: frm.doc.company, is_group: 0 },
		}));
		for (const field of ["cost_center"]) {
			frm.set_query(field, () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
			frm.set_query(field, "items", () => ({
				filters: { company: frm.doc.company, is_group: 0 },
			}));
		}
	},

	onload(frm) {
		if (frm.is_new() && !frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
	},

	cash_advance(frm) {
		frm.clear_table("items");
		frm.refresh_field("items");
		if (!frm.doc.cash_advance) return;

		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.doctype.cash_advance_settlement.cash_advance_settlement.get_expected_expenses",
			args: { cash_advance: frm.doc.cash_advance },
			callback({ message }) {
				(message || []).forEach((row) => frm.add_child("items", row));
				frm.refresh_field("items");
			},
		});
	},

	refresh(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.cash_advance) {
			frm.add_custom_button(__("Cash Advance"), () => {
				frappe.set_route("Form", "Cash Advance", frm.doc.cash_advance);
			});
		}
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},
});
