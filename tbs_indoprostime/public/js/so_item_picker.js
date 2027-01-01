// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

// Picker baris Sales Order, padanan fDaftarTr.scx / fSoitem_ap.scx / fBuatFaktur.scx
// di FoxPro. Dipakai empat tempat:
//   - sales_order.js   : Create -> Temporary Receipt
//   - sales_order.js   : Create -> Vendor Invoice
//   - sales_order.js   : Create -> Customer Invoice
//   - sales_invoice.js : Get Items From -> Sales Order
//
// Ditaruh di bundle supaya keempatnya memakai aturan yang sama: daftar kandidat
// datang dari server (draft hilir ikut dihitung sebagai "sudah dipakai"), satu
// dokumen hanya boleh satu valas, dan baris yang tercentang saat dialog dibuka
// mengikuti valas dokumen -- padanan qval = ae_order.valas di FoxPro.

frappe.provide("tbs_indoprostime.so_item_picker");

(function () {
	"use strict";

	// Mode pajak FoxPro: qtax T/D/C/H di fBuatFaktur.scx menentukan baris mana
	// yang ikut tercentang.
	// Tipe invoice FoxPro (fbuatfaktur.scx). Tipe C -- Credit Note dengan nilai
	// dibalik tanda -- tidak dibuat: 3 dokumen dalam 2 tahun, dan ERPNext sudah
	// punya is_return.
	const TAX_MODES = {
		T: (row) => !!row.taxable,
		D: (row) => !!row.reimbust,
		H: () => true,
	};

	// Toast "n rows selected" bawaan DataTable menimpa baris karena tabelnya pendek
	function hide_datatable_toast() {
		if ($("#so-picker-hide-dt-toast-style").length) return;

		$("<style id='so-picker-hide-dt-toast-style'>")
			.text(".so-picker-hide-dt-toast .dt-toast { display: none !important; }")
			.appendTo("head");
	}

	function apply_checks(datatable, candidates, is_checked) {
		candidates.forEach((row, index) => {
			datatable.rowmanager.checkRow(index, !!is_checked(row));
		});
	}

	function build_table(dialog, columns, data, is_checked, candidates, on_ready) {
		hide_datatable_toast();
		$(dialog.get_field("items").wrapper).addClass("so-picker-hide-dt-toast");

		// Lebar kolom baru bisa dihitung setelah dialog tampil
		setTimeout(() => {
			const datatable = new frappe.DataTable(dialog.get_field("items").wrapper, {
				columns,
				data,
				layout: "fluid",
				serialNoColumn: false,
				checkboxColumn: true,
				dynamicRowHeight: true,
				disableReorderColumn: true,
				noDataMessage: __("No Data"),
			});

			apply_checks(datatable, candidates, is_checked);
			on_ready(datatable);
		}, 200);
	}

	// Baris tercentang harus satu valas. Mengembalikan valasnya, atau null kalau
	// tidak sah (dan pesannya sudah ditampilkan).
	function single_currency(picked) {
		if (!picked.length) {
			frappe.msgprint(__("No item is selected."));
			return null;
		}

		const currencies = [...new Set(picked.map((row) => row.currency))];
		if (currencies.length > 1) {
			frappe.msgprint(
				__("Select items with the same currency. Selected: {0}", [currencies.join(", ")])
			);
			return null;
		}

		return currencies[0];
	}

	// Ambil kandidat dari server lalu tampilkan dialognya.
	// opts: { sales_order, method, title, empty_message, currency, on_pick,
	//         tax_mode (opsional), action_label (opsional), exclude (opsional) }
	//
	// `exclude` untuk dokumen hilir yang belum disimpan: server hanya tahu baris
	// yang sudah masuk DB, jadi baris yang baru ditambahkan di form harus dibuang
	// di sini supaya tidak bisa diambil dua kali.
	function pick(opts) {
		frappe.call({
			method: opts.method,
			args: { sales_order: opts.sales_order },
			freeze: true,
			callback({ message }) {
				const exclude = new Set(opts.exclude || []);
				const candidates = (message || []).filter((row) => !exclude.has(row.so_detail));

				if (!candidates.length) {
					frappe.msgprint(opts.empty_message);
					return;
				}
				show_dialog(candidates, opts);
			},
		});
	}

	function show_dialog(candidates, opts) {
		let datatable = null;

		// Default tercentang: baris yang valasnya sama dengan valas dokumen.
		// Kalau dialog punya mode pajak, mode itu ikut menyaring.
		const checker = () => {
			if (!opts.tax_mode) return (row) => row.currency === opts.currency;

			const mode = TAX_MODES[dialog.get_value("tax_mode")] || TAX_MODES.H;
			return (row) => row.currency === opts.currency && mode(row);
		};

		const fields = [];
		if (opts.tax_mode) {
			fields.push({
				fieldname: "tax_mode",
				fieldtype: "Select",
				label: __("Tax Mode"),
				default: "T",
				options: [
					{ value: "T", label: __("Taxable") },
					{ value: "D", label: __("Reimbursement") },
					{ value: "H", label: __("All") },
				],
				onchange() {
					if (datatable) apply_checks(datatable, candidates, checker());
				},
			});
		}
		if (opts.tax_mode) {
			// Padanan VAL_JOB/RATE_JOB FoxPro: tagihan boleh bervalas lain dari
			// harga job-nya. Dibiarkan kosong berarti menagih dalam valas job.
			fields.push({ fieldtype: "Column Break" });
			fields.push({
				fieldname: "invoice_currency",
				fieldtype: "Link",
				options: "Currency",
				label: __("Invoice Currency"),
				description: __("Leave empty to invoice in the job currency"),
			});
			fields.push({
				fieldname: "job_rate",
				fieldtype: "Float",
				label: __("Job Rate"),
				precision: 9,
				depends_on: "invoice_currency",
			});
		}
		fields.push({ fieldtype: "HTML", fieldname: "items" });

		const dialog = new frappe.ui.Dialog({
			title: opts.title,
			size: "extra-large",
			fields,
			primary_action_label: opts.action_label || __("Create"),
			primary_action() {
				const indexes = datatable ? datatable.rowmanager.getCheckedRows() : [];
				const picked = indexes.map((index) => candidates[index]).filter(Boolean);

				const currency = single_currency(picked);
				if (!currency) return;

				const billed = opts.tax_mode ? dialog.get_value("invoice_currency") : null;
				const job_rate = opts.tax_mode ? flt(dialog.get_value("job_rate")) : 0;
				if (billed && billed !== currency && job_rate <= 0) {
					frappe.msgprint({
						message: __("Fill in the Job Rate to invoice {0} items in {1}.", [
							currency,
							billed,
						]),
						title: __("Job Rate Required"),
						indicator: "red",
					});
					return;
				}

				dialog.hide();
				// Tipe ikut diteruskan: ia menentukan seri nomor dan baris mana
				// yang boleh ikut, bukan cuma centang awal di dialog
				opts.on_pick(picked, currency, opts.tax_mode ? dialog.get_value("tax_mode") : null, {
					invoice_currency: billed || currency,
					job_rate: billed && billed !== currency ? job_rate : 1,
				});
			},
		});

		dialog.show();
		build_table(dialog, opts.columns, opts.columns_data(candidates), checker(), candidates, (dt) => {
			datatable = dt;
		});
	}

	// Kolom untuk picker berbasis cost (Temporary Receipt, Vendor Invoice).
	function cost_columns() {
		return [
			{ name: __("Item"), editable: false, width: 110 },
			{ name: __("Description"), editable: false, width: 380 },
			{ name: __("Currency"), editable: false, width: 90 },
			{
				name: __("Cost"),
				editable: false,
				width: 130,
				align: "right",
				format: (value) => format_number(value, null, 2),
			},
		];
	}

	function cost_rows(candidates) {
		return candidates.map((row) => [
			row.item_code || "",
			row.description || "",
			row.currency || "",
			flt(row.cost),
		]);
	}

	// Kolom untuk picker Customer Invoice: ada flag pajak dan nilai jual.
	function invoice_columns() {
		const yes_no = (value) => (cint(value) ? __("Yes") : "");

		return [
			{ name: __("Item"), editable: false, width: 110 },
			{ name: __("Description"), editable: false, width: 300 },
			{ name: __("Currency"), editable: false, width: 90 },
			{ name: __("Taxable"), editable: false, width: 80, format: yes_no },
			{ name: __("Reimburse"), editable: false, width: 90, format: yes_no },
			{
				name: __("Amount"),
				editable: false,
				width: 130,
				align: "right",
				format: (value) => format_number(value, null, 2),
			},
		];
	}

	function invoice_rows(candidates) {
		return candidates.map((row) => [
			row.item_code || "",
			row.description || "",
			row.currency || "",
			cint(row.taxable),
			cint(row.reimbust),
			flt(row.amount),
		]);
	}

	// Picker cost: Temporary Receipt dan Vendor Invoice.
	// opts: { sales_order, method, title, empty_message, currency, on_pick }
	function pick_cost_items(opts) {
		pick({ ...opts, columns: cost_columns(), columns_data: cost_rows });
	}

	// Picker Customer Invoice, dengan mode pajak.
	// opts: { sales_order, title, empty_message, currency, on_pick, action_label }
	function pick_invoice_items(opts) {
		pick({
			method:
				"tbs_indoprostime.tbs_indoprostime.overrides.sales_invoice.get_customer_invoice_candidates",
			title: __("Select Items for Customer Invoice"),
			empty_message: __("No detail cost available to be invoiced."),
			...opts,
			tax_mode: true,
			columns: invoice_columns(),
			columns_data: invoice_rows,
		});
	}

	Object.assign(tbs_indoprostime.so_item_picker, {
		pick_cost_items,
		pick_invoice_items,
	});
})();
