// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

const CONFIG_METHOD =
	"tbs_indoprostime.tbs_indoprostime.doctype.freight_quotation.freight_quotation.get_division_config";

frappe.ui.form.on("Freight Quotation", {
	setup(frm) {
		frm.set_query("item", "charges", () => {
			return { filters: frm.doc.division ? { custom_division: frm.doc.division } : {} };
		});
	},

	refresh(frm) {
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);

		apply_division_config(frm);
		set_read_only(frm);

		if (frm.is_new() || frm.doc.status !== "Draft") return;

		frm.add_custom_button(__("Approve by Customer"), () => approve(frm)).addClass(
			"btn-primary"
		);
		frm.add_custom_button(__("Reject"), () => reject(frm));
	},

	division(frm) {
		apply_division_config(frm, true);
	},
});

// Charge Type isinya beda per divisi, jadi option-nya diisi dari server.
// Remarks hanya ditimpa kalau masih kosong atau masih berisi teks bawaan,
// supaya hasil editan user tidak hilang saat divisi diganti.
function apply_division_config(frm, reset_remarks = false) {
	if (!frm.doc.division) {
		set_charge_type_options(frm, []);
		return;
	}

	frappe.call({
		method: CONFIG_METHOD,
		args: { division: frm.doc.division },
		callback(r) {
			const config = r.message || {};
			set_charge_type_options(frm, config.charge_types || []);

			if (!reset_remarks) return;

			const current = (frm.doc.remarks || "").trim();
			const is_default = (config.all_default_remarks || []).some(
				(text) => text.trim() === current
			);
			if (!current || is_default) {
				frm.set_value("remarks", config.default_remarks || "");
			}
		},
	});
}

function set_charge_type_options(frm, charge_types) {
	frm.fields_dict.charges.grid.update_docfield_property(
		"charge_type",
		"options",
		[""].concat(charge_types).join("\n")
	);
}

function set_read_only(frm) {
	if (frm.is_new() || frm.doc.status === "Draft") return;

	frm.set_read_only();
	frm.disable_save();
}

function approve(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Approve by Customer"),
		fields: [
			{
				fieldtype: "Check",
				fieldname: "update_settings",
				label: __("Update Freight Settings untuk customer ini"),
				default: 1,
				description: __(
					"Kalau tidak dicentang, tarif hanya tersimpan di quotation ini dan Freight Settings tidak diubah."
				),
			},
		],
		primary_action_label: __("Approve"),
		primary_action(values) {
			dialog.hide();
			frappe.call({
				method: "tbs_indoprostime.tbs_indoprostime.doctype.freight_quotation.freight_quotation.approve",
				args: { name: frm.doc.name, update_settings: values.update_settings ? 1 : 0 },
				freeze: true,
				freeze_message: __("Approving..."),
				callback(r) {
					const res = r.message || {};
					if (res.settings_name) {
						frappe.show_alert({
							message: __("Freight Settings {0} diperbarui", [res.settings_name]),
							indicator: "green",
						});
					}
					frm.reload_doc();
				},
			});
		},
	});

	dialog.show();
}

function reject(frm) {
	frappe.confirm(__("Tandai quotation ini sebagai Rejected?"), () => {
		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.doctype.freight_quotation.freight_quotation.reject",
			args: { name: frm.doc.name },
			freeze: true,
			callback() {
				frm.reload_doc();
			},
		});
	});
}
