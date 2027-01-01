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
		set_item_query(frm);
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},
});

// Item hanya boleh dari Division yang sama dengan header. ERPNext memasang
// query item_code di onload (sales_common.js setup_queries), jadi pemasangan
// ulang di refresh menang. Filter bawaan (is_sales_item/has_variants)
// dipertahankan, custom_division ditambahkan di atasnya.
function set_item_query(frm) {
	frm.set_query("item_code", "items", function () {
		const filters = { is_sales_item: 1, has_variants: 0 };

		if (frm.doc.custom_division) {
			filters["custom_division"] = frm.doc.custom_division;
		}

		return {
			query: "erpnext.controllers.queries.item_query",
			filters: filters,
		};
	});
}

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
				// Daftar SO disaring di server: selain draft/belum POST/belum VOID,
				// SO yang semua barisnya sudah terinvoice ikut dibuang, supaya
				// nomornya tidak sempat dipilih lalu ditolak dengan
				// "No item of ... is left to invoice".
				get_query: () =>
					frm.doc.custom_customer_order
						? { filters: { name: frm.doc.custom_customer_order } }
						: {
								query:
									"tbs_indoprostime.tbs_indoprostime.overrides.sales_invoice.sales_order_query",
								filters: {
									company: frm.doc.company,
									...(frm.doc.customer ? { customer: frm.doc.customer } : {}),
								},
						  },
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

	// Dialog yang sama dengan Create -> Customer Invoice di form Sales Order:
	// baris yang sudah diinvoice dibuang, ada mode pajak T/D/H, dan satu faktur
	// tetap satu valas. Sebelumnya jalur ini menarik semua baris SO tanpa
	// penyaringan apa pun, jadi dua jalur itu bisa menghasilkan isi yang berbeda.
	const own_rows = (frm.doc.items || []).map((row) => row.so_detail).filter(Boolean);

	tbs_indoprostime.so_item_picker.pick_invoice_items({
		sales_order,
		currency: frm.doc.currency,
		exclude: own_rows,
		action_label: __("Get Items"),
		empty_message: __("No item of {0} is left to invoice.", [sales_order]),
		on_pick(picked, currency, invoice_type, job) {
			// Valas faktur sudah terkunci begitu ia punya baris atau sudah terikat
			// ke satu Customer Order; set_header di bawah hanya jalan kalau belum.
			const billed = (job && job.invoice_currency) || currency;
			if ((own_rows.length || linked) && frm.doc.currency !== billed) {
				frappe.msgprint({
					message: __("This invoice is in {0}. Items in {1} cannot be mixed in.", [
						frm.doc.currency,
						billed,
					]),
					title: __("Currency Does Not Match"),
					indicator: "red",
				});
				return;
			}
			// Tipe faktur terkunci begitu ia punya baris: mencampur baris T ke
			// faktur D akan ditolak server (check_invoice_type_rows)
			if (own_rows.length && frm.doc.custom_invoice_type !== invoice_type) {
				frappe.msgprint({
					message: __("This invoice is type {0}. Items picked as type {1} cannot be mixed in.", [
						frm.doc.custom_invoice_type || __("none"),
						invoice_type,
					]),
					title: __("Invoice Type Does Not Match"),
					indicator: "red",
				});
				return;
			}
			add_so_items(frm, sales_order, picked, currency, linked, invoice_type, job);
		},
	});
}

function add_so_items(frm, sales_order, picked, currency, linked, invoice_type, job) {
	frappe.model.with_doc("Sales Order", sales_order, () => {
		const so = frappe.get_doc("Sales Order", sales_order);
		if (!so) return;

		const wanted = new Set(picked.map((row) => row.so_detail));
		const rows = (so.items || []).filter((row) => wanted.has(row.name));
		if (!rows.length) return;

		tbs_indoprostime.customer_invoice
			.get_income_accounts(so.company, rows)
			.then((income_accounts) => {
				drop_blank_item_rows(frm);
				if (!frm.doc.custom_invoice_type) {
					frm.doc.custom_invoice_type = invoice_type || "H";
				}
				const job_rate = flt(job && job.job_rate) || 1;
				if (!linked) {
					tbs_indoprostime.customer_invoice.set_header(frm.doc, so);
					// Valas ikut baris terpilih, bukan header SO -- app ini menyimpan
					// valas per baris. Sama seperti build_customer_invoice di
					// sales_order.js.
					frm.doc.currency = (job && job.invoice_currency) || currency;
					frm.doc.custom_job_currency = currency;
					frm.doc.custom_job_rate = job_rate;
					frm.doc.conversion_rate =
						flt(rows[0].custom_kurs_jual) || flt(so.conversion_rate) || 1;
				}
				tbs_indoprostime.customer_invoice.add_items(
					frm.doc,
					so,
					rows,
					income_accounts,
					job_rate
				);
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
