frappe.ui.form.on("Temporary Receipt", {
	setup(frm) {
		frm.set_query("sales_order", () => {
			const filters = { docstatus: 0 };
			if (frm.doc.division) filters.custom_division = frm.doc.division;
			return { filters };
		});
		for (const fieldname of ["gl_cash", "gl_tr"]) {
			frm.set_query(fieldname, () => ({
				filters: { is_group: 0, company: frm.doc.company, account_type: ["in", ["Cash", "Bank"]] },
			}));
		}
		frm.set_query("cost_center", () => ({
			filters: { is_group: 0, company: frm.doc.company },
		}));
	},

	refresh(frm) {
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},

	onload(frm) {
		frm.ignore_doctypes_on_cancel_all = ["Sales Order"];
		if (frm.is_new() && !frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
	},

	sales_order(frm) {
		frm.clear_table("items");
		frm.refresh_field("items");
		if (!frm.doc.sales_order) return;

		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.get_sales_order_data",
			args: { sales_order: frm.doc.sales_order, temporary_receipt: frm.doc.name },
			callback({ message }) {
				if (!message) return;
				frm.set_value(message.header);
				message.items.forEach((item) => frm.add_child("items", item));
				frm.refresh_field("items");
			},
		});
	},
});
