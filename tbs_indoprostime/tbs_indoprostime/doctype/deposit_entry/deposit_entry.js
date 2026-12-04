// Form Deposit Entry. Tombol Clear / Apply / Un-apply / Refund mengikuti alur FoxPro.

frappe.ui.form.on("Deposit Entry", {
	setup(frm) {
		["bank_account", "suspense_account", "charge_account", "other_account", "refund_account"].forEach((field) => {
			frm.set_query(field, () => ({
				filters: { company: frm.doc.company, is_group: 0 },
			}));
		});
		frm.set_query("reference_name", "references", () => ({
			filters: {
				company: frm.doc.company,
				currency: frm.doc.currency,
				docstatus: 1,
				outstanding_amount: [">", 0],
			},
		}));
	},

	refresh(frm) {
		set_defaults(frm);
		add_stage_buttons(frm);
		window.tbs_indoprostime?.gl_buttons?.apply(frm, {
			method: "tbs_indoprostime.tbs_indoprostime.doctype.deposit_entry.deposit_entry.get_gl_preview",
			date_field: "posting_date",
			// jurnal baru terbentuk saat Clear, jadi preview masih berguna setelah submit
			preview_docstatus: frm.doc.cleared_date ? [] : [0, 1],
			note: __("Preview only, nothing is posted until the document is cleared."),
		});
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},

	entry_type(frm) {
		set_defaults(frm);
		frm.set_value("party", null);
		frm.clear_table("references");
		frm.refresh_field("references");
	},

	party(frm) {
		frm.clear_table("references");
		frm.refresh_field("references");
	},
});

function set_defaults(frm) {
	const receive = frm.doc.entry_type !== "Pay";
	if (frm.doc.party_type !== (receive ? "Customer" : "Supplier")) {
		frm.set_value("party_type", receive ? "Customer" : "Supplier");
	}
	if (frm.is_new()) {
		const series = receive ? "DEP-R-.YYYY.-.#####" : "DEP-P-.YYYY.-.#####";
		if (frm.doc.naming_series !== series) {
			frm.set_value("naming_series", series);
		}
	}
}

function add_stage_buttons(frm) {
	if (frm.doc.docstatus !== 1) {
		return;
	}

	if (!frm.doc.cleared_date) {
		frm.add_custom_button(__("Clear"), () =>
			ask_date(frm, "cleared_date", __("Cleared Date"), __("Clear"))
		);
		return;
	}

	if (!frm.doc.applied_date) {
		frm.add_custom_button(__("Un-clear"), () => {
			frm.clear_table("references");
			apply_values(frm, { cleared_date: null });
		});
	}

	if (frm.doc.balance > 0) {
		frm.add_custom_button(__("Get Outstanding Invoices"), () => get_outstanding_invoices(frm));
	}

	if ((frm.doc.references || []).length && !frm.doc.applied_date) {
		frm.add_custom_button(__("Apply"), () =>
			ask_date(frm, "applied_date", __("Applied Date"), __("Apply"))
		);
	}

	if (frm.doc.applied_date) {
		frm.add_custom_button(__("Un-apply"), () => {
			frappe.confirm(__("Reverse the journal and remove the invoice allocation?"), () => {
				frm.clear_table("references");
				apply_values(frm, { applied_date: null });
			});
		});
	}

	if (!frm.doc.refund_date && frm.doc.balance > 0) {
		frm.add_custom_button(__("Refund"), () => ask_refund(frm));
	} else if (frm.doc.refund_date) {
		frm.add_custom_button(__("Cancel Refund"), () =>
			apply_values(frm, { refund_date: null, refund_amount: 0 })
		);
	}
}

function ask_date(frm, fieldname, label, title) {
	frappe.prompt(
		{
			fieldname: "stage_date",
			fieldtype: "Date",
			label: label,
			reqd: 1,
			default: frappe.datetime.get_today(),
		},
		(values) => apply_values(frm, { [fieldname]: values.stage_date }),
		title,
		title
	);
}

function apply_values(frm, values) {
	frm.set_value(values).then(() => frm.save("Update"));
}

function get_outstanding_invoices(frm) {
	if (!frm.doc.party) {
		frappe.msgprint(__("Select the party first"));
		return;
	}

	frappe.call({
		method: "tbs_indoprostime.tbs_indoprostime.utils.clearing.get_outstanding_invoices",
		args: {
			entry_type: frm.doc.entry_type,
			party: frm.doc.party,
			company: frm.doc.company,
			currency: frm.doc.currency,
		},
		freeze: true,
	}).then((r) => {
		const invoices = r.message || [];
		const listed = (frm.doc.references || []).map((row) => row.reference_name);
		let remaining = flt(frm.doc.balance);
		let added = 0;

		invoices.forEach((invoice) => {
			if (listed.includes(invoice.name) || remaining <= 0) {
				return;
			}
			const allocated = Math.min(flt(invoice.outstanding_amount), remaining);
			frm.add_child("references", {
				reference_doctype: invoice.reference_doctype,
				reference_name: invoice.name,
				total_amount: invoice.grand_total,
				outstanding_amount: invoice.outstanding_amount,
				exchange_rate: invoice.conversion_rate || 1,
				allocated_amount: allocated,
			});
			remaining -= allocated;
			added += 1;
		});

		if (!added) {
			frappe.msgprint(__("No outstanding invoice left to allocate"));
			return;
		}
		frm.refresh_field("references");
		frappe.show_alert({ message: __("{0} invoices added", [added]), indicator: "green" });
	});
}

function ask_refund(frm) {
	frappe.prompt(
		[
			{
				fieldname: "refund_amount",
				fieldtype: "Currency",
				label: __("Refund Amount"),
				reqd: 1,
				default: frm.doc.balance,
			},
			{
				fieldname: "refund_date",
				fieldtype: "Date",
				label: __("Refund Date"),
				reqd: 1,
				default: frappe.datetime.get_today(),
			},
			{
				fieldname: "refund_account",
				fieldtype: "Link",
				options: "Account",
				label: __("GL Refund"),
				reqd: 1,
				get_query: () => ({ filters: { company: frm.doc.company, is_group: 0 } }),
			},
		],
		(values) => apply_values(frm, values),
		__("Refund"),
		__("Refund")
	);
}
