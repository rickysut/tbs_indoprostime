// Copyright (c) 2026, Team ERP and Contributors
// For license information, please see license.txt

// Suppress cost-center update message for Sales Invoice only
(function () {
	const original_msgprint = frappe.msgprint;
	frappe.msgprint = function (msg, ...args) {
		let text = typeof msg === "string" ? msg : (msg && msg.message) || "";
		if (
			cur_frm &&
			cur_frm.doc.doctype === "Sales Invoice" &&
			text.includes("Cost Center for Item rows has been updated")
		) {
			return;
		}
		return original_msgprint.call(this, msg, ...args);
	};
})();

frappe.ui.form.on("Sales Invoice", {
	onload(frm) {
		setup_get_items_from(frm);
	},

	refresh(frm) {
		hide_add_multiple_button(frm);
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},
});

// Grup "Get Items From" dirombak:
//   - Timesheet dan Delivery Note dibuang, tidak dipakai di app ini.
//   - Tombol Sales Order diganti milik sendiri: yang standar hanya mau SO yang
//     sudah submit (get_query_filters docstatus: 1) dan mapper-nya menolak SO
//     draft, padahal di sini Customer Invoice justru dibuat SEBELUM SO di-POST.
//
// Tidak bisa dikerjakan dari refresh: handler frappe.ui.form.on dijalankan
// SEBELUM cscript (script_manager.js trigger -- new_style dulu, baru old_style),
// padahal tombolnya baru dipasang di cscript refresh ERPNext lewat
// toggle_get_items(). Jadi toggle_get_items() yang dibungkus, bukan ditunggu
// pakai setTimeout.
//
// Label __("Sales Order") dipakai apa adanya supaya ikut terjemahan yang membuat
// tombolnya tampil sebagai "Customer Order".
function setup_get_items_from(frm) {
	if (frm.__tbs_get_items_patched) return;
	if (!frm.cscript || typeof frm.cscript.toggle_get_items !== "function") return;
	frm.__tbs_get_items_patched = true;

	const toggle_get_items = frm.cscript.toggle_get_items;
	frm.cscript.toggle_get_items = function (...args) {
		const result = toggle_get_items.apply(this, args);

		for (const label of [__("Timesheet"), __("Delivery Note"), __("Sales Order")]) {
			frm.remove_custom_button(label, __("Get Items From"));
		}

		// toggle_get_items() juga dipakai untuk menyembunyikan grup ini di SI yang
		// sudah submit atau di tampilan POS; ikuti saja keputusannya.
		if (cint(frm.doc.docstatus) === 0 && frm.page.current_view_name !== "pos" && !frm.doc.is_return) {
			frm.add_custom_button(
				__("Sales Order"),
				() => pick_sales_order(frm),
				__("Get Items From")
			);
		}

		return result;
	};
}

// Hanya SO yang belum POST dan belum VOID yang boleh ditarik: SO yang sudah
// POST pasti semua barisnya sudah terinvoice (lihat validate_post_conditions di
// overrides/sales_order.py), jadi tidak ada yang bisa ditagih lagi.
//
// Kalau invoice ini sudah terikat ke satu Customer Order, hanya SO itu yang bisa
// dipilih. Satu Customer Invoice memang milik satu SO: di FoxPro header
// invoice.DBF menyimpan satu field ORDER, dan tstinv.prg menolak dengan
// "Nomor order tidak sama" kalau item dari SO lain ditempelkan ke faktur yang ada.
function pick_sales_order(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Get Items From {0}", [__("Sales Order")]),
		fields: [
			{
				fieldname: "sales_order",
				fieldtype: "Link",
				options: "Sales Order",
				label: __("Sales Order"),
				reqd: 1,
				default: frm.doc.custom_customer_order,
				get_query: () => ({
					filters: frm.doc.custom_customer_order
						? { name: frm.doc.custom_customer_order }
						: {
								docstatus: 0,
								custom_posted: ["is", "not set"],
								custom_voided: ["is", "not set"],
								company: frm.doc.company,
								...(frm.doc.customer ? { customer: frm.doc.customer } : {}),
						  },
				}),
			},
		],
		primary_action_label: __("Get Items"),
		primary_action({ sales_order }) {
			dialog.hide();
			load_sales_order(frm, sales_order);
		},
	});
	dialog.show();
}

// Menambah, tidak mengganti. Di FoxPro (fbuatfaktur.scx, field "Faktur Lama")
// satu SO memang bisa ditagih bertahap ke faktur yang sama; yang dilarang adalah
// mencampur SO yang berbeda dalam satu faktur.
function load_sales_order(frm, sales_order) {
	const linked = frm.doc.custom_customer_order;
	if (linked && linked !== sales_order) {
		frappe.msgprint({
			message: __("This invoice already belongs to {0}. Items from another order cannot be mixed in.", [linked]),
			title: __("Different Order"),
			indicator: "red",
		});
		return;
	}

	frappe.model.with_doc("Sales Order", sales_order, () => {
		const so = frappe.get_doc("Sales Order", sales_order);
		if (!so) return;

		const existing = new Set((frm.doc.items || []).map((row) => row.so_detail).filter(Boolean));
		const new_rows = (so.items || []).filter((row) => !existing.has(row.name));

		if (!new_rows.length) {
			frappe.msgprint({
				message: __("Every item of {0} is already on this invoice.", [sales_order]),
				title: __("Nothing to Add"),
				indicator: "orange",
			});
			return;
		}

		tbs_indoprostime.customer_invoice
			.get_income_accounts(so.company, new_rows)
			.then((income_accounts) => {
				drop_blank_item_rows(frm);
				if (!linked) {
					tbs_indoprostime.customer_invoice.set_header(frm.doc, so);
				}
				tbs_indoprostime.customer_invoice.add_items(frm.doc, so, new_rows, income_accounts);
				frm.cscript?.calculate_taxes_and_totals?.();
				frm.refresh();
				frm.dirty();
			});
	});
}

// Grid selalu menyiapkan satu baris kosong di dokumen baru; kalau dibiarkan ia
// akan nyangkut di antara baris yang ditambahkan.
function drop_blank_item_rows(frm) {
	const kept = (frm.doc.items || []).filter((row) => row.item_code);
	if (kept.length === (frm.doc.items || []).length) return;

	frm.doc.items = kept;
	frm.doc.items.forEach((row, index) => {
		row.idx = index + 1;
	});
}

function hide_add_multiple_button(frm) {
	if (frm._add_multiple_hidden) return;
	frm._add_multiple_hidden = true;

	$(frm.wrapper).addClass("pi-hide-add-multiple");

	if ($("#pi-hide-add-multiple-style").length) return;

	$("<style id='pi-hide-add-multiple-style'>")
		.text(".pi-hide-add-multiple .grid-add-multiple-rows { display: none !important; }")
		.appendTo("head");
}
