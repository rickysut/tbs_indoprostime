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

		if (frm.is_new()) {
			add_duplicate_from(frm);
		}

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

// Salin isi quotation lama ke dokumen baru ini. Dibatasi sesama division karena
// Charge Type dan daftar Item-nya beda per divisi.
function add_duplicate_from(frm) {
	frm.add_custom_button(__("Duplicate From"), () => {
		if (!frm.doc.division) {
			frappe.msgprint({
				title: __("Warning"),
				indicator: "orange",
				message: __("Please select Division before Duplicate From."),
			});
			return;
		}

		const d = new frappe.ui.Dialog({
			title: __("Duplicate From Freight Quotation"),
			fields: [
				{
					fieldname: "source",
					fieldtype: "Link",
					label: __("Freight Quotation"),
					options: "Freight Quotation",
					reqd: 1,
					get_query: () => ({ filters: { division: frm.doc.division } }),
				},
			],
			primary_action_label: __("Duplicate"),
			primary_action({ source }) {
				d.hide();
				frappe.model.with_doc("Freight Quotation", source, () => {
					const src = frappe.model.get_doc("Freight Quotation", source);
					const copy = frappe.model.copy_doc(src);
					// status, approved_by/on dan settings_* sudah no_copy di DocType.
					copy.quotation_date = frappe.datetime.get_today();
					frappe.set_route("Form", "Freight Quotation", copy.name);
				});
			},
		});
		d.show();
	});
}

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
			frm._charge_currency = config.charge_currency || {};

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

// Freight Settings menyimpan tarif dalam valas tetap per charge (lihat
// SETTINGS_CURRENCY di freight_quotation.py). Valasnya diisikan di sini supaya
// user tidak kena throw saat menyimpan.
frappe.ui.form.on("Freight Quotation Charge", {
	charge_type(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		const currency = (frm._charge_currency || {})[row.charge_type];
		if (currency && row.currency !== currency) {
			frappe.model.set_value(cdt, cdn, "currency", currency);
		}
	},
});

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
