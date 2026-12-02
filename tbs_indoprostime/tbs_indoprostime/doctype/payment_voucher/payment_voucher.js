frappe.ui.form.on("Payment Voucher", {
	setup(frm) {
		frm.set_query("expense_account", "items", () => ({
			filters: { is_group: 0, company: frm.doc.company },
		}));
		frm.set_query("cost_center", "items", () => ({
			filters: { is_group: 0, company: frm.doc.company },
		}));
		frm.set_query("temporary_receipt", "items", () => ({
			filters: {
				docstatus: 1,
				company: frm.doc.company,
				staff: frm.doc.staff,
				currency: frm.doc.currency,
			},
		}));
	},

	onload(frm) {
		frm.ignore_doctypes_on_cancel_all = ["Sales Order", "Temporary Receipt"];
		if (frm.is_new() && !frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
	},

	refresh(frm) {
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);

		if (frm.doc.docstatus !== 0) return;

		frm.add_custom_button(__("Get TR Items"), () => {
			if (!frm.doc.staff || !frm.doc.currency) {
				frappe.msgprint(__("Select Staff and Currency first"));
				return;
			}
			frappe.call({
				method: "tbs_indoprostime.tbs_indoprostime.doctype.payment_voucher.payment_voucher.get_tr_items",
				args: { staff: frm.doc.staff, currency: frm.doc.currency },
				callback({ message }) {
					if (!message || !message.length) {
						frappe.msgprint(__("No outstanding TR items"));
						return;
					}
					frm.clear_table("items");
					message.forEach((item) => frm.add_child("items", item));
					frm.refresh_field("items");
				},
			});
		});
	},
});
