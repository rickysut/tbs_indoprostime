frappe.ui.form.on("Temporary Receipt", {
	setup(frm) {
		frm.set_query("sales_order", () => ({
			query: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.sales_order_query",
			// Tanpa filter division: ganti Customer Order tidak boleh terkunci divisi
			// Customer Order sebelumnya -- division/branch diisi ulang dari SO yang baru.
			filters: { temporary_receipt: frm.doc.name },
		}));
		for (const fieldname of ["gl_cash", "gl_tr"]) {
			frm.set_query(fieldname, () => ({
				filters: { is_group: 0, company: frm.doc.company, account_type: ["in", ["Cash", "Bank"]] },
			}));
		}
		frm.set_query("cost_center", () => ({
			filters: { is_group: 0, company: frm.doc.company },
		}));
		frm.set_query("item_code", "items", () => {
			if (!frm.doc.sales_order) return {};
			return {
				query: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.sales_order_item_query",
				filters: {
					sales_order: frm.doc.sales_order,
					temporary_receipt: frm.doc.name,
					currency: frm.doc.currency,
					exclude: (frm.doc.items || []).map((row) => row.item_code).filter(Boolean),
				},
			};
		});
	},

	refresh(frm) {
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
		show_gl_preview(frm);
		show_accounting_ledger(frm);
		show_status_actions(frm);
		show_closing_actions(frm);
		show_void(frm);
		setup_print(frm);
		show_tr_log(frm);
		hide_menu_items(frm);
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

		// Dipasang oleh tombol Create -> Temporary Receipt di form Sales Order:
		// hanya item yang dicentang user yang ditarik, dengan currency pilihannya.
		const picked = frm.__tr_so_details;
		const picked_currency = frm.__tr_currency;
		delete frm.__tr_so_details;
		delete frm.__tr_currency;

		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.get_sales_order_data",
			args: {
				sales_order: frm.doc.sales_order,
				temporary_receipt: frm.doc.name,
				so_details: picked,
				currency: picked_currency,
			},
			callback({ message }) {
				if (!message) return;
				// Kurs ikut Sales Order, jadi auto-fetch dimatikan selama header di-set
				frm.__skip_exchange_rate = true;
				frm.set_value(message.header).finally(() => {
					frm.__skip_exchange_rate = false;
				});
				message.items.forEach((item) => frm.add_child("items", item));
				frm.refresh_field("items");
				calculate_totals(frm);
			},
		});
	},

	items_add: calculate_totals,
	items_remove: calculate_totals,
	items_delete: calculate_totals,
	currency: set_exchange_rate,
	transaction_date: set_exchange_rate,
});

// Totalnya dihitung ulang di server saat save (validate); ini supaya angkanya
// sudah benar di layar sebelum disimpan.
function calculate_totals(frm) {
	if (frm.doc.docstatus !== 0) return;

	const total_tr = (frm.doc.items || []).reduce((sum, row) => sum + flt(row.tr_cost), 0);
	frm.set_value("total_tr", total_tr);
	frm.set_value("balance", total_tr - flt(frm.doc.total_pv));
}

function set_exchange_rate(frm) {
	if (frm.__skip_exchange_rate) return;
	if (!frm.doc.company || !frm.doc.currency) return;

	frappe.db.get_value("Company", frm.doc.company, "default_currency").then(({ message }) => {
		const company_currency = message && message.default_currency;
		if (!company_currency) return;
		if (frm.doc.currency === company_currency) {
			frm.set_value("exchange_rate", 1);
			return;
		}
		frappe.call({
			method: "erpnext.setup.utils.get_exchange_rate",
			args: {
				from_currency: frm.doc.currency,
				to_currency: company_currency,
				transaction_date: frm.doc.transaction_date,
			},
			callback({ message: rate }) {
				if (rate && !frm.__skip_exchange_rate) frm.set_value("exchange_rate", rate);
			},
		});
	});
}

frappe.ui.form.on("Temporary Receipt Item", {
	tr_cost(frm) {
		calculate_totals(frm);
	},

	item_code(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!frm.doc.sales_order) return;
		// Item diganti: pasangan line SO lama tidak berlaku lagi
		row.so_detail = null;
		if (!row.item_code) return;

		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.get_so_item",
			args: {
				sales_order: frm.doc.sales_order,
				item_code: row.item_code,
				temporary_receipt: frm.doc.name,
				currency: frm.doc.currency,
				exclude: (frm.doc.items || [])
					.filter((d) => d.name !== cdn)
					.map((d) => d.so_detail)
					.filter(Boolean),
			},
			callback({ message }) {
				if (!message) return;
				for (const [field, value] of Object.entries(message)) {
					frappe.model.set_value(cdt, cdn, field, value);
				}
			},
			error() {
				frappe.model.set_value(cdt, cdn, "item_code", null);
			},
		});
	},
});

// Draft: jurnal yang akan terbentuk saat TR dibayar
function show_gl_preview(frm) {
	if (frm.is_new() || frm.doc.docstatus !== 0) return;

	frm.add_custom_button(
		__("GL Preview"),
		() => {
			frappe.call({
				method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.get_gl_preview",
				args: { name: frm.doc.name },
				freeze: true,
				callback({ message }) {
					if (!message?.length) {
						frappe.msgprint(__("No journal entry for this TR yet"));
						return;
					}
					render_gl_preview(frm, message);
				},
			});
		},
		__("View")
	);
}

function render_gl_preview(frm, entries) {
	const currency = erpnext.get_currency(frm.doc.company);
	const money = (value) => format_currency(value, currency);
	const columns = [
		{ name: __("Posting Date"), editable: false, width: 110 },
		{ name: __("Account"), editable: false, width: 260 },
		{ name: __("Against"), editable: false, width: 260 },
		{ name: __("Debit"), editable: false, width: 130, align: "right", format: money },
		{ name: __("Credit"), editable: false, width: 130, align: "right", format: money },
	];
	const data = entries.map((row) => [
		frappe.datetime.str_to_user(row.posting_date) || "",
		row.account || "",
		row.against || "",
		flt(row.debit),
		flt(row.credit),
	]);

	const dialog = new frappe.ui.Dialog({
		title: __("GL Preview"),
		size: "extra-large",
		fields: [
			{ fieldtype: "HTML", fieldname: "preview" },
			{
				fieldtype: "HTML",
				fieldname: "note",
				options: `<p class="text-muted small">${__(
					"Preview only, nothing is posted until the TR is paid."
				)}</p>`,
			},
		],
	});

	dialog.show();
	// Lebar kolom baru bisa dihitung setelah dialog tampil
	setTimeout(() => {
		new frappe.DataTable(dialog.get_field("preview").wrapper, {
			columns,
			data,
			layout: "fluid",
			serialNoColumn: false,
			checkboxColumn: false,
			dynamicRowHeight: true,
			showTotalRow: true,
			disableReorderColumn: true,
			noDataMessage: __("No Data"),
		});
	}, 200);
}

// Submitted: jurnal yang benar-benar tercatat
function show_accounting_ledger(frm) {
	if (frm.doc.docstatus === 0) return;

	frm.add_custom_button(
		__("Accounting Ledger"),
		() => {
			frappe.route_options = {
				company: frm.doc.company,
				voucher_no: frm.doc.name,
				from_date: frm.doc.transaction_date,
				to_date: frappe.datetime.now_date(),
				show_cancelled_entries: frm.doc.docstatus === 2,
			};
			frappe.set_route("query-report", "General Ledger");
		},
		__("View")
	);
}

// Tanggal status read-only, diisi lewat aksi (tanggal hari ini)
const STATUS_ACTIONS = [
	{ action: "pay", label: "Pay", show: (d) => !d.paid_date },
	{
		action: "unpay",
		label: "Undo Pay",
		show: (d) => d.paid_date && !d.posted_date && !d.cancel_date && !flt(d.total_pv),
	},
	{
		action: "cancel",
		label: "Cancel Payment",
		show: (d) => d.paid_date && !d.cancel_date && !d.posted_date && !flt(d.total_pv),
	},
	{ action: "uncancel", label: "Undo Cancel Payment", show: (d) => d.cancel_date },
];

// Pembatalan status butuh alasan, seperti Note wajib di Authorize_ex FoxPro
const REVERSAL_ACTIONS = ["unpay", "uncancel", "unpost"];

function run_status_action(frm, action, label, reason) {
	frappe.call({
		method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.set_status_date",
		args: { name: frm.doc.name, action, reason },
		freeze: true,
		callback({ message }) {
			frm.reload_doc().then(() => {
				frappe.show_alert({
					message: __("{0} done. TR is now {1}", [__(label), __(message)]),
					indicator: "green",
				});
			});
		},
	});
}

function ask_reason(title, primary_label, callback) {
	frappe.prompt(
		[
			{
				fieldname: "reason",
				label: __("Reason"),
				fieldtype: "Small Text",
				reqd: 1,
			},
		],
		({ reason }) => callback(reason),
		title,
		primary_label
	);
}

function show_status_actions(frm) {
	if (frm.doc.docstatus !== 1) return;

	for (const { action, label, show } of STATUS_ACTIONS) {
		if (!show(frm.doc)) continue;
		frm.add_custom_button(
			__(label),
			() => {
				if (REVERSAL_ACTIONS.includes(action)) {
					ask_reason(__(label), __("Authorize"), (reason) =>
						run_status_action(frm, action, label, reason)
					);
				} else {
					run_status_action(frm, action, label);
				}
			},
			__("Status")
		);
	}
}

// Closing dari form: TR tunggal, nomornya tetap lewat post_temporary_receipts
// supaya closing_no selalu terisi dan bisa di-undo seperti closing dari List.
const CLOSING_METHOD = "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt";

function show_closing_actions(frm) {
	if (frm.doc.docstatus !== 1) return;

	if (!frm.doc.posted_date) {
		// Syarat sama dengan before_update_after_submit: sudah dibayar dan ada PV
		if (!frm.doc.paid_date || !flt(frm.doc.total_pv)) return;

		frm.add_custom_button(
			__("Close"),
			() => {
				frappe.call({
					method: `${CLOSING_METHOD}.post_temporary_receipts`,
					args: { names: [frm.doc.name] },
					freeze: true,
					callback({ message }) {
						frm.reload_doc().then(() => {
							frappe.show_alert({
								message: __("TR posted in closing {0}", [message.closing_no]),
								indicator: "green",
							});
						});
					},
				});
			},
			__("Status")
		);
		return;
	}

	if (!frm.doc.closing_no) return;

	frm.add_custom_button(
		__("Undo Close"),
		() => {
			// UN-POST selalu per closing utuh; kalau closing-nya berisi TR lain,
			// user harus tahu dulu berapa dokumen yang ikut terbuka.
			frappe.db
				.count("Temporary Receipt", {
					filters: { closing_no: frm.doc.closing_no, docstatus: 1 },
				})
				.then((count) => {
					const title =
						count > 1
							? __("Undo Close {0} ({1} TR)", [frm.doc.closing_no, count])
							: __("Undo Close {0}", [frm.doc.closing_no]);
					ask_reason(title, __("Authorize"), (reason) => {
						frappe.call({
							method: `${CLOSING_METHOD}.unpost_temporary_receipts`,
							args: { closing_no: frm.doc.closing_no, reason },
							freeze: true,
							callback({ message }) {
								frm.reload_doc().then(() => {
									frappe.show_alert({
										message: __("{0} TR un-posted", [message.length]),
										indicator: "orange",
									});
								});
							},
						});
					});
				});
		},
		__("Status")
	);
}

function show_void(frm) {
	if (frm.doc.docstatus !== 1 || frm.doc.paid_date) return;

	frm.add_custom_button(__("Void"), () => {
		ask_reason(__("Void TR"), __("Authorize"), (reason) => {
			frappe.call({
				method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.void_temporary_receipt",
				args: { name: frm.doc.name, reason },
				freeze: true,
				callback() {
					frm.reload_doc().then(() => {
						frappe.show_alert({
							message: __("TR has been voided."),
							indicator: "orange",
						});
					});
				},
			});
		});
	});
}

// cmdupd FoxPro: "View TR Log" -- di sini jejaknya ada di Activity Log
function show_tr_log(frm) {
	if (frm.is_new()) return;

	frm.add_custom_button(
		__("Print Log"),
		() => {
			frappe.set_route("List", "Activity Log", {
				reference_doctype: frm.doc.doctype,
				reference_name: frm.doc.name,
			});
		},
		__("Print")
	);
}

// Menu bawaan yang tidak dipakai di TR. Print/PDF dibuang supaya guard cetak
// tidak bisa ditembus lewat menu; cetak hanya lewat tombol Print.
const HIDDEN_MENU_ITEMS = ["Print", "PDF", "Email", "Jump to field", "Remind Me"];

function hide_menu_items(frm) {
	// Menu dibangun ulang tiap toolbar refresh, jadi dibuang lagi setiap kali
	setTimeout(() => {
		const labels = HIDDEN_MENU_ITEMS.map((label) => __(label));
		frm.page.menu
			?.find(".menu-item-label")
			.filter((i, el) => labels.includes($(el).text().trim()))
			.closest("li")
			.remove();
	}, 0);
}

function has_reprint_right() {
	return (
		frappe.session.user === "Administrator" ||
		(frappe.user_roles || []).includes("TR Reversal Manager")
	);
}

// cmdprint FoxPro: TR yang sudah dicetak hanya boleh dicetak ulang oleh hak 12
function setup_print(frm) {
	// Ikon printer bawaan disembunyikan; cetak hanya lewat tombol Print
	frm.toolbar?.print_icon?.addClass("hide");

	if (frm.is_new()) return;

	const locked = frm.doc.printed_date && !has_reprint_right();

	frm.add_custom_button(
		__("Print"),
		() => {
			if (locked) {
				frappe.msgprint({
					title: __("Command Warning"),
					message: __("Can't Print: TR has been printed. Contact your manager!"),
					indicator: "red",
				});
				return;
			}
			frappe.call({
				method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.mark_printed",
				args: { name: frm.doc.name },
				freeze: true,
				callback() {
					frm.reload_doc().then(() => frm.print_doc());
				},
			});
		},
		__("Print")
	);
}
