// Copyright (c) 2026, Team ERP and Contributors
// For license information, please see license.txt

// Suppress cost-center update message for Sales Order only
(function () {
	const original_msgprint = frappe.msgprint;
	frappe.msgprint = function (msg, ...args) {
		let text = typeof msg === "string" ? msg : (msg && msg.message) || "";
		if (
			cur_frm &&
			cur_frm.doc.doctype === "Sales Order" &&
			text.includes("Cost Center for Item rows has been updated")
		) {
			return;
		}
		return original_msgprint.call(this, msg, ...args);
	};
})();

// Override Sales Order form events
frappe.ui.form.on("Sales Order", {
	setup(frm) {
		if (frappe.ui.form.Form.prototype.__so_dup_patched) return;
		frappe.ui.form.Form.prototype.__so_dup_patched = true;

		const orig = frappe.ui.form.Form.prototype.copy_doc;
		frappe.ui.form.Form.prototype.copy_doc = function (onload, from_amend) {
			const src = this.doc.name;
			const dt = this.doctype;
			return orig.call(this, (newdoc) => {
				if (dt === "Sales Order" && !from_amend) {
					newdoc.custom_duplicate_from = src;
					newdoc.po_no = "";
				}
				if (onload) onload(newdoc);
			}, from_amend);
		};

		// frm.meta.fields.filter(f => f.fieldtype === 'Table').forEach(t => {
        //     frappe.ui.form.on(t.options, {
        //         [t.fieldname + '_add'](frm, cdt, cdn) {
        //             frappe.model.set_value(cdt, cdn, 'qty', 1);
        //         },
        //         item_code(frm, cdt, cdn) {
        //             setTimeout(() => frappe.model.set_value(cdt, cdn, 'qty', 1), 300);
        //         }
        //     });
        // });
	},
	items_add(frm) {
		apply_item_row_locks(frm);
	},
	items_delete(frm) {
		apply_item_row_locks(frm);
	},
	refresh(frm) {
		hide_form_menu_items(frm);
		hide_add_multiple_button(frm);
		strip_item_currency_labels(frm);

		if (!frm.is_new()) {
			apply_item_row_locks(frm);
			setup_void_button(frm);
			relabel_cancel_as_unpost(frm);
		}

		setTimeout(() => {
			set_item_query(frm);

			const tabLink = $('.form-tabs .nav-link').filter(function () {
				return $(this).text().trim() === 'Connections';
			});

			tabLink.closest('li').hide();

			if (tabLink.hasClass('active')) {
				$('.form-tabs .nav-link').filter(function () {
					return $(this).text().trim() === 'Details';
				}).tab('show');
			}
		}, 200);

		setTimeout(() => {
			// Tombol Create bawaan ERPNext yang tidak dipakai alur forwarding ini.
			// Sales Order di app ini tidak mengirim barang dan tidak memproduksi,
			// dan uang masuk lewat Payment Entry dari Customer Invoice, bukan uang
			// muka dari order -- FoxPro pun tidak punya tombol PV dari SO.
			frm.remove_custom_button(__("Pick List"), __("Create"));
			frm.remove_custom_button(__("Material Request"), __("Create"));
			frm.remove_custom_button(__("Request for Raw Materials"), __("Create"));
			// Dua label: ERPNext memasangnya sebagai __("Purchase Order"), yang di
			// site ini diterjemahkan jadi "Vendor Order". Dibuang lewat keduanya
			// supaya tetap jalan kalau record Translation-nya hilang.
			frm.remove_custom_button(__("Purchase Order"), __("Create"));
			frm.remove_custom_button(__("Vendor Order"), __("Create"));
			frm.remove_custom_button(__("Project"), __("Create"));
			frm.remove_custom_button(__("Delivery Note"), __("Create"));
			frm.remove_custom_button(__("Work Order"), __("Create"));
			frm.remove_custom_button(__("Payment Request"), __("Create"));
			frm.remove_custom_button(__("Payment"), __("Create"));
			frm.remove_custom_button(__("Vendor Invoice"), __("Create"));
			frm.remove_custom_button(__("Temporary Receipt"), __("Create"));

			// Tombol Sales Invoice bawaan ERPNext harus dibuang, bukan sekadar
			// ditimpa. Doctype Sales Invoice di site ini diterjemahkan jadi
			// "Customer Invoice", jadi label tombol bawaan itu sama persis dengan
			// label tombol kita. frappe.ui.Page.add_inner_button menolak menambah
			// tombol kedua dengan label yang sama (page.js: is_in_group_button_dropdown),
			// sehingga yang menang adalah yang dipasang duluan -- yaitu ERPNext,
			// karena refresh-nya sinkron sementara blok ini jalan setelah 1200 ms.
			//
			// Akibatnya di Sales Order yang sudah POST dengan per_billed < 100,
			// klik "Customer Invoice" menjalankan make_sales_invoice() bawaan:
			// semua baris ditarik tanpa picker, tanpa mode pajak, tanpa filter valas.
			// Di draft tidak kelihatan karena tombol bawaan itu hanya ada saat
			// docstatus 1 (erpnext/selling/doctype/sales_order/sales_order.js:693).
			frm.remove_custom_button(__("Sales Invoice"), __("Create"));
			frm.remove_custom_button(__("Customer Invoice"), __("Create"));

			// TR dan Vendor Invoice sama-sama ambil line SO, jadi syaratnya sama:
			// SO draft, belum POST, belum VOID, dan masih punya baris yang belum
			// dipakai TR / PV / Vendor Invoice. Ini padanan editable('ORDER')
			// plus filter empty(ntr) and empty(vinvoice) di FoxPro.
			//
			// Draft Vendor Invoice belum mengisi custom_purchase_invoice, jadi
			// sisanya dijaga server saat tombolnya ditekan.
			const has_free_cost_rows = (frm.doc.items || []).some(
				(row) => !row.custom_purchase_invoice && !row.custom_ntr && !row.custom_pv_no
			);
			const can_take_so_items =
				frm.doc.docstatus === 0 &&
				flt(frm.doc.total_qty) > 0 &&
				!frm.doc.custom_voided &&
				!frm.doc.custom_posted &&
				has_free_cost_rows;

			if (can_take_so_items) {
				frm.add_custom_button(__("Vendor Invoice"), function () {
					make_vendor_invoice(frm);
				}, __("Create"));
			}

			// Sembunyikan kalau semua baris sudah punya Customer Invoice. Draft
			// Customer Invoice belum mengisi custom_customer_invoice, jadi sisanya
			// dijaga server saat tombolnya ditekan.
			const has_uninvoiced = (frm.doc.items || []).some((row) => !row.custom_customer_invoice);

			if (flt(frm.doc.total_qty) > 0 && !frm.doc.custom_voided && has_uninvoiced) {
				frm.add_custom_button(__("Customer Invoice"), function () {
					make_customer_invoice(frm);
				}, __("Create"));
			}

			if (can_take_so_items) {
				frm.add_custom_button(__("Temporary Receipt"), function () {
					make_temporary_receipt(frm);
				}, __("Create"));
			}

			// Coba hapus dengan beberapa varian label group yang umum di Frappe/ERPNext
			frm.remove_custom_button(__('Quotation'), __('Get Items From'));
			frm.remove_custom_button(__('Quotation'), __('Get items from'));
			frm.remove_custom_button(__('Quotation'), __('Get Items from'));

			// Penggantinya: Freight Quotation milik app ini. Harus dipasang
			// setelah penghapusan di atas, karena page.js menolak dua tombol
			// dengan label sama di satu group.
			if (frm.doc.docstatus === 0 && !frm.doc.custom_voided) {
				frm.add_custom_button(
					__("Quotation"),
					() => get_items_from_quotation(frm),
					__("Get Items From")
				);
			}
		}, 1200);

		if (frm.is_new()) {
			frm.add_custom_button(__("Duplicate From"), () => {
				if (!frm.doc.custom_division) {
					frappe.msgprint({
						title: __("Warning"),
						indicator: "orange",
						message: __("Please select Division before Duplicate From."),
					});
					return;
				}

				const d = new frappe.ui.Dialog({
					title: __("Duplicate From Sales Order"),
					fields: [
						{
							fieldname: "source_so",
							fieldtype: "Link",
							label: __("Sales Order"),
							options: "Sales Order",
							reqd: 1,
							get_query: () => ({
								query: "tbs_indoprostime.tbs_indoprostime.overrides.sales_order.sales_order_duplicate_query",
								filters: { custom_division: frm.doc.custom_division },
							}),
						},
					],
					primary_action_label: __("Duplicate"),
					primary_action({ source_so }) {
						d.hide();
						frappe.model.with_doc("Sales Order", source_so, () => {
							const src = frappe.model.get_doc("Sales Order", source_so);
						const copy = frappe.model.copy_doc(src);
							copy.custom_doc_copy = frm.doctype;
							copy.custom_copy_from = source_so;
							copy.custom_air_clearance_no = "";
							copy.custom_sea_clearance_no = "";
							copy.po_no = "";
							frappe.set_route("Form", "Sales Order", copy.name);
						});
					},
				});
				d.show();
			}, __("Duplicate"));
		}
		else
		{
			if (frm.doc.custom_division === "AI" && !frm.doc.custom_air_clearance_no) {
				frm.add_custom_button(__("Generate Air Clearance"), () => {
					frappe.confirm(__("Create Air Clearance Document?"), () => {
						const copy = frappe.model.copy_doc(frm.doc);
						copy.custom_division = "AC";
						copy.custom_doc_copy = "";
						copy.custom_copy_from = "";
						copy.po_no = "";
						copy.custom_air_import_no = frm.doc.name;
						copy.custom_air_clearance_no = "";

						const ac_doc = typeof copy.as_dict === "function" ? copy.as_dict() : { ...copy };
						delete ac_doc.name;
						delete ac_doc.owner;
						delete ac_doc.creation;
						delete ac_doc.modified;
						delete ac_doc.modified_by;
						delete ac_doc.docstatus;
						delete ac_doc.idx;
						delete ac_doc.__islocal;
						delete ac_doc.__unsaved;

						frappe.db.insert(ac_doc)
							.then((saved) => {
								frappe.call({
									method: "tbs_indoprostime.tbs_indoprostime.overrides.sales_order.update_rate_sales_order",
									args: { name: saved.name },
									callback(r_rate) {
										if (r_rate.exc) {
											frappe.msgprint(__("Failed to update Air Clearance rate."));
											return;
										}
										frappe.call({
											method: "frappe.client.set_value",
											args: {
												doctype: "Sales Order",
												name: frm.doc.name,
												fieldname: "custom_air_clearance_no",
												value: saved.name,
											},
											callback(r) {
												if (!r.exc && r.message) {
													frm.reload_doc();
													frappe.show_alert({
														message: __("Air Clearance {0} created and linked to {1}", [saved.name, frm.doc.name]),
														indicator: "green",
													});
												}
											},
										});
									},
								});
							})
							.catch((err) => {
								frappe.msgprint(err.message || __("Failed to create Air Clearance."));
							});
					});
				}, __("Generate"));
			} else if (frm.doc.custom_division === "SI" && !frm.doc.custom_sea_clearance_no) {
				frm.add_custom_button(__("Generate Sea Clearance"), () => {
					frappe.confirm(__("Create Sea Clearance Document?"), () => {
						const copy = frappe.model.copy_doc(frm.doc);
						copy.custom_division = "SC";
						copy.custom_doc_copy = "";
						copy.custom_copy_from = "";
						copy.po_no = "";
						copy.custom_sea_import_no = frm.doc.name;
						copy.custom_sea_clearance_no = "";

						const sc_doc = typeof copy.as_dict === "function" ? copy.as_dict() : { ...copy };
						delete sc_doc.name;
						delete sc_doc.owner;
						delete sc_doc.creation;
						delete sc_doc.modified;
						delete sc_doc.modified_by;
						delete sc_doc.docstatus;
						delete sc_doc.idx;
						delete sc_doc.__islocal;
						delete sc_doc.__unsaved;

						frappe.db.insert(sc_doc)
							.then((saved) => {
								frappe.call({
									method: "tbs_indoprostime.tbs_indoprostime.overrides.sales_order.update_rate_sales_order",
									args: { name: saved.name },
									callback(r_rate) {
										if (r_rate.exc) {
											frappe.msgprint(__("Failed to update Sea Clearance rate."));
											return;
										}
										frappe.call({
											method: "frappe.client.set_value",
											args: {
												doctype: "Sales Order",
												name: frm.doc.name,
												fieldname: "custom_sea_clearance_no",
												value: saved.name,
											},
											callback(r) {
												if (!r.exc && r.message) {
													frm.reload_doc();
													frappe.show_alert({
														message: __("Sea Clearance {0} created and linked to {1}", [saved.name, frm.doc.name]),
														indicator: "green",
													});
												}
											},
										});
									},
								});
							})
							.catch((err) => {
								frappe.msgprint(err.message || __("Failed to create Sea Clearance."));
							});
					});
				}, __("Generate"));
			}
		}

		$(frm.fields_dict.custom_surender.wrapper)
            .find('.checkbox')
            .css('margin-top', '0');
			
		frm.set_df_property(
			"custom_bc_23",
			"label",
			(frm.doc.custom_division === "AC" || frm.doc.custom_division === "SC")  ? "BC 2.3/PIB" : "BC 2.3"
		);

		frm.set_df_property(
			"custom_origin",
			"label",
			frm.doc.custom_division === "SE" ? "Loading Port" : "Origin"
		);

		let fields_to_align = [
			"custom_division",
			"custom_branch",
			"po_no",
			"po_date",
			"customer",
			"customer_name",
			"transaction_date",
			"custom_sales",
			"custom_exporter__shipper",
			"custom_importer__consignee",
			"custom_notify_party",
			"custom_overseas_agent",
			"custom_mawb",
			"custom_hawb",
			"custom_etd",
			"custom_eta",
			"custom_origin",
			"custom_destination",
			"custom_remark",
			"custom_issued",
			"custom_date2con",
			"custom_gross_weight",
			"custom_chgbl_weight",
			"custom_valas",
			"custom_kurs",
			"custom_freight",
			"custom_cost__kg",
			"custom_packing_listed",
			"custom_declared",
			"custom_insurance",
			"custom_carrier",
			"custom_carrier2",
			"custom_carrier3",
			"custom_other",
			"custom_other2",
			"custom_other3",
			"custom_agent_charge",
			"custom_carrier_charge",
			"custom_voided",
			"custom_posted",
			// AI
			"custom_flight_ai",
			
			"custom_bc_invoice",
			"custom_name",
			"custom_goods",
			"custom_air_clearance_no",
			"custom_doc_copy",
			"custom_copy_from",
			// AC
			"custom_air_import_no",
			// SE
			"custom_shipping_line",
			"custom_pbm",
			"custom_mbl",
			"custom_hbl",
			"custom_master_console",
			"custom_net_weight",
			"custom_ctnr__seal",
			"custom_dp_container",
			"custom_feeder_ves_",
			"custom_mother_ves",
			"custom_receipt",
			"custom_discharge",
			"custom_delivery",
			"custom_type_service",
			"custom_no_packages",
			"custom_measurement",
			"custom_say_no_cont",
			"custom_payable_at",
			"custom_no_orig_bl",
			"custom_board_date",
			// SI
			"custom_closed",
			"custom_factory",
			"custom_area",
			"custom_recv_by",
			"custom_sea_clearance_no",
			"custom_disbursmn",
			"custom_rev__ton",
			"custom_prepaid",
			"custom_collect",
			"custom_qty",
			//SC
			"custom_sea_import_no"

		];

		if (frm.doc.custom_division === "SE" || frm.doc.custom_division === "SI" || frm.doc.custom_division === "SC") {
			fields_to_align.push("custom_delivered");
		}
		setTimeout(() => {
			apply_horizontal_alignment(frm, fields_to_align);

			arrange_quantity_fields(frm);

			apply_horizontal_group(frm, [
				{ fieldname: "custom_trucking_no", width: 50 },
				{ fieldname: "custom_trucking2", width: 50, no_label: true }
			]);

			apply_horizontal_group(frm, [
				{ fieldname:"custom_bc_23", width: 50 },
				{ fieldname: "custom_pib", width: 50, no_label: true }
			]);

			

			apply_horizontal_group(frm, [
				{ fieldname: "custom_to", width: 33.3 },
				{ fieldname: "custom_to2", width: 33.3, no_label: true },
				{ fieldname: "custom_to3", width: 33.3, no_label: true }
			]);

			// AI
			apply_horizontal_group(frm, [
				{ fieldname: "custom_whkbpc", width: 50 },
				{ fieldname: "custom_wh_kbpc_2", width: 50, no_label: true }
			]);

			// Fungsi ini tidak ada di file ini; di-guard supaya tidak ReferenceError
			// if (typeof arrange_delivered_width === "function") {
			// 	arrange_delivered_width(frm);
			// }

			apply_horizontal_group(frm, [
				{ fieldname: "custom_air_freight__other_charge", width: 50 },
				{ fieldname: "custom_air_freight__other_charge_2", width: 50, no_label: true }
			]);

			apply_horizontal_group(frm, [
				{ fieldname: "custom_other_cost_notevalue", width: 50 },
				{ fieldname: "custom_other_cost_2", width: 50, no_label: true }
			]);

			apply_horizontal_group(frm, [
				{ fieldname: "custom_collection_agency_fee", width: 50 },
				{ fieldname: "custom_collection_agency_fee_2", width: 50, no_label: true }
			]);

			add_input_suffix(frm, "custom_collection_agency_fee", "%" );
			add_input_suffix(frm, "custom_collection_agency_fee_2", "%" );
			// ["custom_collection_agency_fee", "custom_collection_agency_fee_2"].forEach((fn) => {
			// 	add_percent_suffix(frm, fn);
			// });

			apply_horizontal_group(frm, [
				{ fieldname: "custom_fcl_40_ft20_ft", width: 50 },
				{ fieldname: "custom_fcl_40_ft20_ft_2", width: 50, no_label: true }
			]);

			apply_horizontal_group(frm, [
				{ fieldname: "custom_fcllcl_vol", width: 50 },
				{ fieldname: "custom_fcllcl_vol_2", width: 50, no_label: true }
			]);

			apply_horizontal_group(frm, [
				{ fieldname: "custom_gr_wgt_12", width: 50 },
				{ fieldname: "custom_gr_wgt_12_2", width: 50, no_label: true }
			]);

			
			
			
			fix_delivered_full(frm);
			arrange_valas_fields(frm);
			arrange_issued_fields(frm);
			arrange_notes_fields(frm);
			arrange_freight_fields(frm);
		}, 700);

		frm.set_query("custom_exporter__shipper", function () {
			return {
				query: "tbs_indoprostime.tbs_indoprostime.overrides.sales_order.exporter_shipper_query",
			};
		});

		frm.set_query("custom_importer__consignee", function () {
			return {
				query: "tbs_indoprostime.tbs_indoprostime.overrides.sales_order.importer_consignee_query",
			};
		});

		// frm.meta.fields.filter(f => f.fieldtype === 'Table').forEach(t => {
        //     const grid = frm.fields_dict[t.fieldname].grid;
        //     grid.update_docfield_property('qty', 'hidden', 1);
        //     grid.update_docfield_property('qty', 'in_list_view', 0);
        //     grid.update_docfield_property('item_name', 'read_only', 0);
        //     grid.update_docfield_property('item_name', 'in_list_view', 1);
        //     grid.update_docfield_property('item_name', 'columns', 4);
        //     frm.refresh_field(t.fieldname);
        // });
	},

	transaction_date(frm) {
		if (frm.doc.custom_valas) {
			frm.trigger("custom_valas");
		}
	},

	customer(frm) {
		if (!frm.doc.customer) {
			frm.set_value("custom_sales", "");
			return;
		}
		frappe.db.get_doc("Customer", frm.doc.customer).then((customer_doc) => {
			let sales_team = customer_doc.sales_team || customer_doc.sales_teams || [];
			if (sales_team.length) {
				frm.set_value("custom_sales", sales_team[0].sales_person);
			} else {
				frm.set_value("custom_sales", "");
			}

			// valas header ikut Billing Currency (default_currency) di Customer
			if (customer_doc.default_currency) {
				frm.set_value("custom_valas", customer_doc.default_currency);
			}
		});
	},

	custom_division(frm) {
		setTimeout(() => fix_delivered_full(frm), 300);
		arrange_valas_fields(frm);
		arrange_issued_fields(frm);
		arrange_notes_fields(frm);
		arrange_freight_fields(frm);
		setTimeout(() => arrange_quantity_fields(frm), 300);

		frm.set_df_property(
			"custom_bc_23",
			"label",
			(frm.doc.custom_division === "AC" || frm.doc.custom_division === "SC")  ? "BC 2.3/PIB" : "BC 2.3"
		);

		frm.set_df_property(
			"custom_origin",
			"label",
			frm.doc.custom_division === "SE" ? "Loading Port" : "Origin"
		);

		if (!frm.doc.custom_division) {
			frm.set_value("project", "");
			frm.set_value("cost_center", "");
			return;
		}

		warn_open_so_limit(frm, "custom_division");

		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.overrides.sales_order.get_project_and_cost_center",
			args: { division: frm.doc.custom_division },
			callback(r) {
				if (r.message && r.message.project) {
					frm.set_value("project", r.message.project);
					frm.set_value("cost_center", r.message.cost_center);
				}
			},
		});
	},

	custom_branch(frm) {
		// cap open SO dihitung per branch, jadi ganti branch harus dicek ulang
		warn_open_so_limit(frm, "custom_branch");
	},

	onload(frm) {
		// division & branch sering sudah terisi default saat form dibuka, dan
		// nilai default tidak memicu trigger field-nya
		warn_open_so_limit(frm, null);
		intercept_cancel_button(frm);
	},

	custom_valas(frm) {
		// isi kurs terhadap IDR
		if (!frm.doc.custom_valas) {
			frm.set_value("custom_kurs", 0);
		} else if (frm.doc.custom_valas === "IDR") {
			frm.set_value("custom_kurs", 1);
		} else {
			frappe.call({
				method: "erpnext.setup.utils.get_exchange_rate",
				args: {
					from_currency: frm.doc.custom_valas,
					to_currency: "IDR",
					transaction_date: frm.doc.transaction_date || frappe.datetime.get_today(),
				},
				callback(r) {
					if (r.message) {
						frm.set_value("custom_kurs", flt(r.message));
					} else {
						frappe.show_alert({
							message: __("Exchange rate {0} to IDR not found", [frm.doc.custom_valas]),
							indicator: "orange",
						});
					}
				},
			});
		}

		setTimeout(() => {
			set_item_query(frm);
		}, 200);
	},
});

frappe.ui.form.on("Sales Order Item", {
	items_add(frm, cdt, cdn) {
        frappe.model.set_value(cdt, cdn, 'qty', 1);
        set_row_valas_defaults(frm, cdt, cdn);
    },
    item_code(frm, cdt, cdn) {
        setTimeout(() => frappe.model.set_value(cdt, cdn, 'qty', 1), 300);
        fetch_item_tax_flags(frm, cdt, cdn);
    },
	custom_cost(frm, cdt, cdn) {
		calculate_total_cost(frm, cdt, cdn);
	},
	qty(frm, cdt, cdn) {
		calculate_total_cost(frm, cdt, cdn);
	},
	custom_valas(frm, cdt, cdn) {
		fetch_row_kurs(frm, cdt, cdn);
	}
});

// ERPNext appends "(<document currency>)" to the rate & amount labels in the items grid.
// Here the currency follows custom_valas per row, so that suffix is misleading.
function strip_item_currency_labels(frm) {
	if (frm._item_label_patched) return;
	if (!frm.fields_dict.items || !frm.fields_dict.items.grid) return;

	frm._item_label_patched = true;

	const skip = ["rate", "amount"];
	const orig = frm.set_currency_labels.bind(frm);
	frm.set_currency_labels = function (fields, currency, parentfield) {
		if (parentfield === "items") {
			fields = (fields || []).filter((f) => !skip.includes(f));
		}
		if (!fields || !fields.length) return;
		return orig(fields, currency, parentfield);
	};

	// in case the suffix was already applied before this patch ran
	frm.reset_currency_labels(skip, "items");
}

// item_code filter: use the row currency when set, otherwise fall back to the header
function set_item_query(frm) {
	frm.set_query("item_code", "items", function (doc, cdt, cdn) {
		let filters = {};
		const row = cdt && cdn ? locals[cdt][cdn] : null;
		const valas = (row && row.custom_valas) || frm.doc.custom_valas;

		if (valas) {
			filters["custom_valas"] = valas;
			filters["disabled"] = 0;
			filters["is_sales_item"] = 1;
		}

		if (frm.doc.custom_division) {
			filters["custom_division"] = frm.doc.custom_division;
		}

		// Item yang sudah dipakai baris lain dibuang dari pilihan. Di FoxPro kunci
		// baris SO adalah order + itemcode -- update_detail memetakan dokumen hilir
		// balik ke barisnya lewat `seek lineitem.order + lineitem.itemcode` -- jadi
		// satu order memang tidak mengenal item code ganda.
		//
		// Item milik baris ini sendiri tetap ikut, kalau tidak nilainya sendiri
		// tidak akan ketemu waktu link-nya dibuka ulang.
		const used = (frm.doc.items || [])
			.filter((other) => other.item_code && other.name !== (row && row.name))
			.map((other) => other.item_code);

		if (used.length) {
			filters["name"] = ["not in", [...new Set(used)]];
		}

		return {
			filters: filters,
		};
	});
}

// A new row inherits the header currency; buying & selling rates are filled by the
// custom_valas trigger (from the header when the currency matches, from the API
// otherwise). Existing rows are left untouched when the header changes.
function set_row_valas_defaults(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (!row || row.custom_valas) return;

	frappe.model.set_value(cdt, cdn, "custom_valas", frm.doc.custom_valas || frm.doc.currency);
}

// Taxable & Reimbust are snapshotted from the Item master when the item is picked,
// then stay editable per row (FoxPro getsoitem.prg: `taxable with item.taxable`).
// They decide how the Customer Invoice is split later on.
function fetch_item_tax_flags(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (!row || !row.item_code) return;

	frappe.db.get_value("Item", row.item_code, ["custom_taxable", "custom_reimbust"], (r) => {
		if (!r) return;
		frappe.model.set_value(cdt, cdn, "custom_taxable", cint(r.custom_taxable));
		frappe.model.set_value(cdt, cdn, "custom_reimbust", cint(r.custom_reimbust));
	});
}

// Get Items From > Quotation. Memakai Freight Quotation milik app ini; tombol
// Quotation bawaan ERPNext dibuang di refresh(). Division dan Customer harus
// sudah terisi karena keduanya jadi filter daftar quotation.
function get_items_from_quotation(frm) {
	if (!frm.doc.custom_division || !frm.doc.customer) {
		frappe.msgprint({
			title: __("Warning"),
			indicator: "orange",
			message: __("Please select Division and Customer first."),
		});
		return;
	}

	let candidates = [];
	let loaded_for = null;

	const render_notes = (dialog, skipped) => {
		const wrapper = dialog.fields_dict.notes.$wrapper;
		if (!skipped || !skipped.length) {
			wrapper.empty();
			return;
		}

		const rows = skipped
			.map(
				(row) =>
					`<li>${frappe.utils.escape_html(row.description || "")} &mdash; ${frappe.utils.escape_html(
						row.reason || ""
					)}</li>`
			)
			.join("");
		wrapper.html(
			`<div class="text-muted small"><b>${__("Not available")}:</b><ul>${rows}</ul></div>`
		);
	};

	const render_charges = (dialog, rows) => {
		const wrapper = dialog.fields_dict.charges.$wrapper;
		candidates = rows || [];
		wrapper.empty();

		if (!candidates.length) return;

		const body = candidates
			.map(
				(row) => `<tr>
					<td><input type="checkbox" class="tbs-charge" data-key="${row.key}" checked></td>
					<td>${frappe.utils.escape_html(row.description || "")}</td>
					<td>${frappe.utils.escape_html(row.item_code)}</td>
					<td class="text-right">${row.currency} ${format_number(row.rate, null, 2)}</td>
				</tr>`
			)
			.join("");

		wrapper.html(`<div style="max-height: 50vh; overflow: auto">
			<table class="table table-bordered" style="margin: 0">
				<thead><tr>
					<th style="width: 30px"><input type="checkbox" class="tbs-check-all" checked></th>
					<th>${__("Description")}</th>
					<th style="width: 220px">${__("Item")}</th>
					<th style="width: 130px" class="text-right">${__("Rate")}</th>
				</tr></thead>
				<tbody>${body}</tbody>
			</table>
		</div>`);

		wrapper.find(".tbs-check-all").on("change", function () {
			wrapper.find(".tbs-charge").prop("checked", $(this).prop("checked"));
		});
	};

	const load_charges = (dialog) => {
		const quotation = dialog.get_value("quotation");

		// onchange Link terpanggil dua kali untuk satu pilihan; tanpa penjaga ini
		// daftar charges diambil dua kali dan pesannya ikut dobel.
		if (quotation === loaded_for) return;
		loaded_for = quotation;

		dialog.fields_dict.notes.$wrapper.empty();

		if (!quotation) {
			render_charges(dialog, []);
			return;
		}

		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.doctype.freight_quotation.freight_quotation.get_sales_order_charges",
			args: { quotation: quotation, sales_order: frm.doc },
			freeze: true,
			callback: (r) => {
				if (!r.message) return;

				render_charges(dialog, r.message.rows);
				render_notes(dialog, r.message.skipped);

				if (!candidates.length) {
					frappe.msgprint(__("No charge in this quotation can be used as an item."));
				}
			},
		});
	};

	const dialog = new frappe.ui.Dialog({
		title: __("Get Items From Quotation"),
		size: "large",
		fields: [
			{
				fieldname: "quotation",
				fieldtype: "Link",
				label: __("Freight Quotation"),
				options: "Freight Quotation",
				reqd: 1,
				get_query: () => ({
					filters: {
						division: frm.doc.custom_division,
						customer: frm.doc.customer,
						status: "Approved",
					},
				}),
				onchange: () => load_charges(dialog),
			},
			{ fieldname: "charges", fieldtype: "HTML", label: __("Charges") },
			{ fieldname: "notes", fieldtype: "HTML" },
		],
		primary_action_label: __("Add Items"),
		primary_action: () => {
			const wrapper = dialog.fields_dict.charges.$wrapper;
			const picked = candidates.filter((row) =>
				wrapper.find(`.tbs-charge[data-key="${row.key}"]`).prop("checked")
			);

			if (!picked.length) {
				frappe.show_alert({
					message: __("Please select at least one charge."),
					indicator: "orange",
				});
				return;
			}

			const quotation = dialog.get_value("quotation");
			dialog.hide();

			picked.forEach((row) => {
				const child = frm.add_child("items", {
					item_code: row.item_code,
					item_name: row.item_name,
					description: row.description,
					qty: 1,
					uom: row.uom,
					stock_uom: row.uom,
					conversion_factor: 1,
					rate: row.rate,
					price_list_rate: row.rate,
					amount: row.rate,
					custom_cost: 0,
					custom_total_cost: 0,
					custom_valas: row.currency,
					custom_taxable: row.taxable,
					custom_reimbust: row.reimbust,
				});
				fetch_row_kurs(frm, child.doctype, child.name);
			});

			frm.refresh_field("items");
			frm.cscript?.calculate_taxes_and_totals?.();
			if (!frm.doc.custom_quotation_no) {
				frm.set_value("custom_quotation_no", quotation);
			}
			frappe.show_alert({
				message: __("{0} item added from {1}", [picked.length, quotation]),
				indicator: "green",
			});
		},
	});

	dialog.show();
}

// Row currency changed: fill buying & selling rate with the default rate from the API
function fetch_row_kurs(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (!row) return;

	const set_kurs = (kurs) => {
		frappe.model.set_value(cdt, cdn, "custom_kurs", kurs);
		frappe.model.set_value(cdt, cdn, "custom_kurs_jual", kurs);
	};

	if (!row.custom_valas) {
		set_kurs(0);
		return;
	}

	if (row.custom_valas === "IDR") {
		set_kurs(1);
		return;
	}

	// Row currency matches the header: reuse the header rate instead of fetching again.
	// Existing rows are unaffected; this only runs for newly added rows.
	if (row.custom_valas === frm.doc.custom_valas && flt(frm.doc.custom_kurs)) {
		set_kurs(flt(frm.doc.custom_kurs));
		return;
	}

	frappe.call({
		method: "erpnext.setup.utils.get_exchange_rate",
		args: {
			from_currency: row.custom_valas,
			to_currency: "IDR",
			transaction_date: frm.doc.transaction_date || frappe.datetime.get_today(),
		},
		callback(r) {
			if (r.message) {
				set_kurs(flt(r.message));
			} else {
				frappe.show_alert({
					message: __("Exchange rate {0} to IDR not found", [row.custom_valas]),
					indicator: "orange",
				});
			}
		},
	});
}

function calculate_total_cost(frm, cdt, cdn) {
	let row = locals[cdt][cdn];
	if (row.custom_cost && row.qty) {
		let total = flt(row.custom_cost) * flt(row.qty);
		frappe.model.set_value(cdt, cdn, "custom_total_cost", total);
	}
}

// Create -> Vendor Invoice, meniru tombol IPM di FoxPro (faeordentry tmbVinv):
// user mencentang line SO yang mau ditagihkan ke vendor, satu IPM satu currency.
// Baris yang sudah dipakai TR / PV / Vendor Invoice lain dibuang di server.
function make_vendor_invoice(frm) {
	tbs_indoprostime.so_item_picker.pick_cost_items({
		sales_order: frm.doc.name,
		currency: frm.doc.custom_valas || frm.doc.currency,
		method: "tbs_indoprostime.tbs_indoprostime.utils.purchase_invoice.get_vendor_invoice_candidates",
		title: __("Select Items for Vendor Invoice"),
		empty_message: __("No detail cost available to be Vendor Invoice."),
		on_pick(picked, currency) {
			frappe.call({
				method: "tbs_indoprostime.tbs_indoprostime.utils.purchase_invoice.make_purchase_invoice",
				args: {
					source_name: frm.doc.name,
					args: {
						filtered_children: picked.map((row) => row.so_detail),
						currency,
					},
				},
				freeze: true,
				callback({ message }) {
					if (!message) return;
					const doc = frappe.model.sync(message)[0];
					frappe.set_route("Form", doc.doctype, doc.name);
				},
			});
		},
	});
}

// Create -> Temporary Receipt, meniru tombol TR. di FoxPro (faeordentry tmbTR).
// Header dan itemnya diisi trigger sales_order di form TR.
function make_temporary_receipt(frm) {
	tbs_indoprostime.so_item_picker.pick_cost_items({
		sales_order: frm.doc.name,
		currency: frm.doc.custom_valas || frm.doc.currency,
		method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.get_tr_candidates",
		title: __("Select Items for Temporary Receipt"),
		empty_message: __("No detail cost available to be TR."),
		on_pick(picked, currency) {
			frappe.new_doc("Temporary Receipt").then(() => {
				cur_frm.__tr_so_details = picked.map((row) => row.so_detail);
				cur_frm.__tr_currency = currency;
				cur_frm.set_value("sales_order", frm.doc.name);
			});
		},
	});
}

// Create -> Customer Invoice, meniru tombol Inv. di FoxPro (faeordentry TmbItem):
// baris yang sudah diinvoice dibuang (padanan NOT posted), user memilih mode pajak
// lalu mencentang baris, dan satu invoice tetap satu currency.
//
// Dialognya ada di bundle so_item_picker.js, dipakai bareng dengan
// Get Items From -> Sales Order di form Sales Invoice.
function make_customer_invoice(frm) {
	tbs_indoprostime.so_item_picker.pick_invoice_items({
		sales_order: frm.doc.name,
		currency: frm.doc.custom_valas || frm.doc.currency,
		on_pick(picked, currency, invoice_type, job) {
			build_customer_invoice(
				frm,
				new Set(picked.map((row) => row.so_detail)),
				currency,
				invoice_type,
				job
			);
		},
	});
}

// Penyusunan barisnya ada di bundle customer_invoice.js, dipakai bareng
// dengan Get Items From -> Sales Order di form Sales Invoice.
function build_customer_invoice(frm, picked_so_details, currency, invoice_type, job) {
	const rows = (frm.doc.items || []).filter((row) => picked_so_details.has(row.name));
	if (!rows.length) return;

	tbs_indoprostime.customer_invoice
		.get_income_accounts(frm.doc.company, rows)
		.then((income_accounts) => {
			frappe.model.with_doctype("Sales Invoice", () => {
				const si = frappe.model.get_new_doc("Sales Invoice");
				tbs_indoprostime.customer_invoice.set_header(si, frm.doc);
				// Currency ikut baris terpilih, bukan header SO
				// Valas tagihan boleh beda dari valas baris (FoxPro VAL_JOB/RATE_JOB)
				const job_rate = flt(job && job.job_rate) || 1;
				si.currency = (job && job.invoice_currency) || currency;
				si.custom_job_currency = currency;
				si.custom_job_rate = job_rate;
				si.conversion_rate =
					flt(rows[0].custom_kurs_jual) || flt(frm.doc.conversion_rate) || 1;
				// Menentukan seri nomor di autoname dan diperiksa lagi di server
				si.custom_invoice_type = invoice_type || "H";
				tbs_indoprostime.customer_invoice.add_items(
					si,
					frm.doc,
					rows,
					income_accounts,
					job_rate
				);
				frappe.set_route("Form", "Sales Invoice", si.name);
			});
		});
}

function apply_item_row_locks(frm) {
	if (frm.is_new() || !frm.doc.items || !frm.doc.name) return;

	frm.fields_dict.items.grid.grid_rows.forEach((row) => {
		if (!row.doc || !row.doc.name) return;

		if (row.doc.custom_customer_invoice) {
			lock_si_item_row(row);
		} else if (row.doc.custom_purchase_invoice) {
			lock_pi_item_row(row);
		}
	});
}

function lock_pi_item_row(row) {
	["item_code", "qty", "custom_cost", "description", "custom_valas", "custom_kurs"].forEach((fn) => {
		if (row.columns[fn]) {
			row.toggle_editable(fn, false);
		}
	});
}

function lock_si_item_row(row) {
	[
		"item_code",
		"description",
		"qty",
		"uom",
		"rate",
		"custom_cost",
		"custom_valas",
		"custom_kurs",
		"custom_kurs_jual",
		"custom_taxable",
		"custom_reimbust",
		"discount_percentage",
		"discount_amount",
	].forEach((fn) => {
		if (row.columns[fn]) {
			row.toggle_editable(fn, false);
		}
	});
}

function fix_delivered_full(frm) {
	const f = frm.get_field("custom_delivered");
	const r = frm.get_field("custom_released");
	if (!f) return;

	// simpan posisi asli released sekali saja
	if (r && !frm._released_orig) {
		frm._released_orig = { parent: r.$wrapper.parent(), prev: r.$wrapper.prev() };
	}

	// reset sisa style group/width dari division lain
	[f, r].forEach((x) => {
		if (!x) return;
		x.$wrapper.css({ float: "none", width: "100%", "margin-left": "0px" });
		x.$wrapper.next(".tbs-group-clearfix").remove();
	});

	const div = frm.doc.custom_division;

	if (div === "SE" || div === "SI" ) {
		// Delivered full width
		apply_horizontal_alignment(frm, ["custom_delivered"]);
		f.$wrapper.find(".control-input-wrapper, .control-input, input, select").each(function () {
			this.style.setProperty("width", "100%", "important");
			this.style.setProperty("max-width", "100%", "important");
		});
	} else if ((div === "AI" || div === "AC") && r) {
		// Delivered 50 : Released 50, dalam satu baris
		f.$wrapper.after(r.$wrapper);
		apply_horizontal_group(frm, [
			{ fieldname: "custom_delivered", width: 50 },
			{ fieldname: "custom_released", width: 50, label_width: 58 }
		]);
	} else if (r && frm._released_orig) {
		// division lain: kembalikan Released ke posisi asli
		const o = frm._released_orig;
		if (o.prev.length) {
			o.prev.after(r.$wrapper);
		} else {
			o.parent.prepend(r.$wrapper);
		}
	}
}

// custom_goods_information
// custom_marks__numbers
// custom_ctnr__seal_no
function arrange_notes_fields(frm) {
	const fieldnames = ["custom_goods_information", "custom_marks__numbers", "custom_ctnr__seal_no"];
	const anchor = frm.get_field("custom_gr_wgt_12_2");
	if (!anchor) return;

	// simpan posisi asli sekali saja
	if (!frm._notes_orig) {
		frm._notes_orig = fieldnames
			.map((fn) => {
				const f = frm.get_field(fn);
				if (!f || !f.$wrapper) return null;
				const w = f.$wrapper;
				return { fn: fn, parent: w.parent(), prev: w.prev() };
			})
			.filter(Boolean);
	}

	if (frm.doc.custom_division === "SC") {
		// tempatkan notes setelah clearfix grup gr_wgt, bukan langsung setelah anchor,
		// supaya tidak menimpa field floating custom_gr_wgt_12 / custom_gr_wgt_12_2
		let clearfix = anchor.$wrapper.next(".tbs-group-clearfix");
		let last = clearfix.length ? clearfix : anchor.$wrapper;
		fieldnames.forEach((fn) => {
			const f = frm.get_field(fn);
			if (!f || !f.$wrapper) return;
			const w = f.$wrapper;
			last.after(w);
			last = w;
		});
	} else {
		frm._notes_orig.forEach((o) => {
			const f = frm.get_field(o.fn);
			if (!f || !f.$wrapper) return;
			const w = f.$wrapper;
			if (o.prev.length) {
				o.prev.after(w);
			} else {
				o.parent.prepend(w);
			}
		});
	}
}


function arrange_valas_fields(frm) {
	const fieldnames = ["custom_valas", "custom_kurs", "custom_freight"];
	const anchor = frm.get_field("custom_chgbl_weight");
	if (!anchor) return;

	// simpan posisi asli sekali saja
	if (!frm._valas_orig) {
		frm._valas_orig = fieldnames.map((fn) => {
			const w = frm.get_field(fn).$wrapper;
			return { fn: fn, parent: w.parent(), prev: w.prev() };
		});
	}

	if (frm.doc.custom_division === "AI") {
		let last = anchor.$wrapper;
		fieldnames.forEach((fn) => {
			const w = frm.get_field(fn).$wrapper;
			last.after(w);
			last = w;
		});
	} else {
		frm._valas_orig.forEach((o) => {
			const w = frm.get_field(o.fn).$wrapper;
			if (o.prev.length) {
				o.prev.after(w);
			} else {
				o.parent.prepend(w);
			}
		});
	}
}

function arrange_quantity_fields(frm) {
	const q = frm.get_field("custom_quantity");
	const u = frm.get_field("custom_unit");
	const o = frm.get_field("custom_origin");
	if (!q || !u) return;

	// simpan posisi asli sekali saja
	if (!frm._qty_orig) {
		frm._qty_orig = [q, u].map((x) => ({
			w: x.$wrapper,
			parent: x.$wrapper.parent(),
			prev: x.$wrapper.prev(),
		}));
	}

	// hapus clearfix lama sebelum field dipindah
	u.$wrapper.next(".tbs-group-clearfix").remove();

	if (frm.doc.custom_division === "SE" && o) {
		// taruh di atas Origin, 60:40
		o.$wrapper.before(q.$wrapper);
		q.$wrapper.after(u.$wrapper);
		apply_horizontal_group(frm, [
			{ fieldname: "custom_quantity", width: 60 },
			{ fieldname: "custom_unit", width: 40, no_label: true }
		]);
	} else {
		// kembalikan ke posisi asli, 60:40
		frm._qty_orig.forEach((p) => {
			if (p.prev.length) {
				p.prev.after(p.w);
			} else {
				p.parent.prepend(p.w);
			}
		});
		apply_horizontal_group(frm, [
			{ fieldname: "custom_quantity", width: 60 },
			{ fieldname: "custom_unit", width: 40, no_label: true }
		]);
	}
}

function arrange_issued_fields(frm) {
	const fieldnames = ["custom_issued", "custom_delivered"];
	const anchor = frm.get_field("custom_eta");
	if (!anchor) return;

	// simpan posisi asli sekali saja
	if (!frm._issued_orig) {
		frm._issued_orig = fieldnames.map((fn) => {
			const w = frm.get_field(fn).$wrapper;
			return { fn: fn, parent: w.parent(), prev: w.prev() };
		});
	}

	if (frm.doc.custom_division === "SE") {
		let last = anchor.$wrapper;
		fieldnames.forEach((fn) => {
			const w = frm.get_field(fn).$wrapper;
			last.after(w);
			last = w;
		});
	} else {
		frm._issued_orig.forEach((o) => {
			const w = frm.get_field(o.fn).$wrapper;
			if (o.prev.length) {
				o.prev.after(w);
			} else {
				o.parent.prepend(w);
			}
		});
	}
}

function arrange_freight_fields(frm) {
	const fieldnames = ["custom_freight"];
	const anchor = frm.get_field("custom_closed");
	if (!anchor) return;

	// simpan posisi asli sekali saja
	if (!frm._freight_orig) {
		frm._freight_orig = fieldnames.map((fn) => {
			const w = frm.get_field(fn).$wrapper;
			return { fn: fn, parent: w.parent(), prev: w.prev() };
		});
	}

	if (frm.doc.custom_division === "SI") {
		let last = anchor.$wrapper;
		fieldnames.forEach((fn) => {
			const w = frm.get_field(fn).$wrapper;
			last.after(w);
			last = w;
		});
	} else {
		frm._freight_orig.forEach((o) => {
			const w = frm.get_field(o.fn).$wrapper;
			if (o.prev.length) {
				o.prev.after(w);
			} else {
				o.parent.prepend(w);
			}
		});
	}
}

function apply_horizontal_alignment(frm, fields_to_align) {
	fields_to_align.forEach((field_name) => {
		let f = frm.get_field(field_name);
		if (f) {
			f.$wrapper.find(".form-group").attr("style", function (i, s) {
				return (
					(s || "") +
					"display: flex !important; flex-direction: row !important; align-items: center !important; gap: 10px !important; margin-bottom: 2px !important; margin-top: 0px !important; padding-top: 0px !important;"
				);
			});

			f.$wrapper.find(".control-label").attr("style", function (i, s) {
				let ret =
					"flex: 0 0 140px !important; min-width: 140px !important; margin-bottom: 12px !important; text-align: left !important; font-weight: normal !important;";

				return (s || "") + ret;
			});

			f.$wrapper.find(".control-input-wrapper").css({
				flex: "1",
				width: "100%",
				"margin-top": "0px",
			});

			let is_numeric = ["Currency", "Float", "Int", "Percent"].includes(f.df.fieldtype);
			let alignment = is_numeric ? "right" : "left";

			f.$wrapper
				.find("input, select, .input-with-feedback, .control-value")
				.attr("style", function (i, s) {
					let style_extra = `width: 100% !important; max-width: 100% !important; height: 28px !important; min-height: 28px !important; text-align: ${alignment} !important;`;

					return (s || "") + style_extra;
				});

			if (is_numeric) {
				f.$wrapper.find("input").css("padding-right", "10px");
			}
			f.$wrapper.find(".control-input, .control-value").css({
				"min-height": "28px",
				height: "auto",
				width: "100%",
			});

			f.$wrapper.find("input, select, .input-with-feedback").attr("style", function (i, s) {
				let sel =
					"width: 100% !important; max-width: 100% !important; height: 28px !important; min-height: 28px !important;";
				return (s || "") + sel;
			});

			if (f.$wrapper.find(".control-input:visible").length > 0) {
				f.$wrapper.find(".control-value").hide();
			}
		}
	});
}


function apply_horizontal_group(frm, group) {
	if (!group || group.length === 0) return;

	// hitung label_px & gap_px per item
	let items = group.map((item, index) => {
		let is_first = index === 0;
		let has_label = !item.no_label;
		return {
			...item,
			is_first,
			has_label,
			label_px: has_label ? (item.label_width || 140) : 0,
			gap_px: is_first ? 0 : (has_label ? 2 : 1), // jarak antar box
			tight: !is_first && !has_label, // trik -6px hanya untuk field tanpa label
		};
	});

	let total_label_width = items.reduce((s, i) => s + i.label_px, 0);
	let total_gap = items.reduce((s, i) => s + i.gap_px, 0);

	items.forEach((item) => {
		let f = frm.get_field(item.fieldname);
		if (!f) return;

		let width = item.width || Math.floor(100 / items.length);
		let margin_left = item.tight ? "-6px" : "0px";
		let extra_px = item.tight ? 6 : 0;
		let padding_left = (!item.is_first && item.has_label) ? `${item.gap_px}px` : "0px";
		let inner_gap = (!item.is_first && item.has_label) ? 2 : 10; // label ke input
		let wrapper_width = `calc(${item.label_px}px + ${item.gap_px}px + (100% - ${total_label_width}px - ${total_gap}px) * ${width / 100})`;

		f.$wrapper.css({
			"display": "block",
			"float": "left",
			"width": wrapper_width,
			"box-sizing": "border-box",
			"margin-bottom": "2px",
			"margin-top": "0px",
			"padding-top": "0px",
		});

		f.$wrapper.find(".form-group").attr("style", function (i, s) {
			return (
				(s || "") +
				`display: flex !important; flex-direction: row !important; align-items: center !important; gap: ${inner_gap}px !important; width: calc(100% + ${extra_px}px) !important; box-sizing: border-box !important; margin-left: ${margin_left} !important; padding-left: ${padding_left} !important; padding-right: 0px !important; margin-bottom: 0px !important; margin-top: 0px !important; padding-top: 0px !important;`
			);
		});

		if (item.no_label) {
			f.$wrapper.find(".control-label").attr("style", function (i, s) {
				return (s || "") + "display: none !important; flex: 0 0 0 !important; min-width: 0 !important; width: 0 !important; margin: 0 !important; padding: 0 !important;";
			});
			f.$wrapper.find(".control-input-wrapper").css({
				flex: "1",
				width: "100%",
				"margin-top": "0px",
			});
		} else {
			f.$wrapper.find(".control-label").attr("style", function (i, s) {
				return (
					(s || "") +
					`flex: 0 0 ${item.label_px}px !important; min-width: ${item.label_px}px !important; margin-top: 0px !important; margin-bottom: 12px !important; text-align: left !important; font-weight: normal !important;`
				);
			});
			f.$wrapper.find(".control-input-wrapper").css({
				flex: "1",
				width: "100%",
				"margin-top": "0px",
			});
		}

		let is_numeric = ["Currency", "Float", "Int", "Percent"].includes(f.df.fieldtype);
		let alignment = is_numeric ? "right" : "left";

		f.$wrapper
			.find("input, select, .input-with-feedback, .control-value")
			.attr("style", function (i, s) {
				let style_extra = `width: 100% !important; max-width: 100% !important; height: 28px !important; min-height: 28px !important; text-align: ${alignment} !important;`;
				return (s || "") + style_extra;
			});

		if (is_numeric) {
			f.$wrapper.find("input").css("padding-right", "10px");
		}

		f.$wrapper.find(".control-input, .control-value").css({
			"min-height": "28px",
			height: "auto",
			width: "100%",
		});

		f.$wrapper.find("input, select, .input-with-feedback").attr("style", function (i, s) {
			let sel =
				"width: 100% !important; max-width: 100% !important; height: 28px !important; min-height: 28px !important;";
			return (s || "") + sel;
		});

		if (f.$wrapper.find(".control-input:visible").length > 0) {
			f.$wrapper.find(".control-value").hide();
		}

		setTimeout(() => {
			if (f.$wrapper.find(".control-input:visible").length > 0) {
				f.$wrapper.find(".control-value").hide();
			}
		}, 100);
	});

	let last = group[group.length - 1];
	let last_f = frm.get_field(last.fieldname);
	if (last_f) {
		// hapus hanya clearfix milik group ini, bukan milik group lain
		last_f.$wrapper.next(".tbs-group-clearfix").remove();
		last_f.$wrapper.after('<div class="tbs-group-clearfix" style="clear: both; display: block; width: 100%; height: 1px;"></div>');
	}
}

function add_input_affix(frm, fieldname, text, position) {
	let f = frm.get_field(fieldname);
	if (!f) return;

	// selalu pasang ulang style supaya perubahan CSS langsung terpakai
	$("#input-affix-style").remove();
	$("<style id='input-affix-style'>")
		.text(`
			.input-affix-wrap { display: flex !important; align-items: stretch !important; min-width: 0; }
			input.form-control.has-input-affix {
				flex: 1 1 auto !important;
				min-width: 0 !important;
				border-radius: 8px !important;
			}
			input.form-control.has-input-affix.has-input-prefix {
				border-radius: 0 8px 8px 0 !important;
			}
			input.form-control.has-input-affix.has-input-suffix {
				border-radius: 8px 0 0 8px !important;
			}
			.input-affix-badge {
				flex: 0 0 auto;
				display: flex;
				align-items: center;
				justify-content: center;
				text-align: center;
				min-width: 50px;
				padding: 0 12px;
				background: var(--gray-200, #e9ecef);
				color: var(--text-muted, #6c757d);
				font-size: 12px;
				font-weight: 600;
				pointer-events: none;
				box-sizing: border-box;
			}
			.input-affix-badge.prefix { border-radius: 8px 0 0 8px; }
			.input-affix-badge.suffix { border-radius: 0 8px 8px 0; }
		`)
		.appendTo("head");

	let $input = f.$input && f.$input.length ? f.$input : f.$wrapper.find("input").first();
	if (!$input.length) return;

	let is_prefix = position === "prefix";
	let cls = is_prefix ? "prefix" : "suffix";

	$input.removeClass("has-input-prefix has-input-suffix").addClass(`has-input-affix has-input-${cls}`);
	$input[0].style.setProperty(
		"border-radius",
		is_prefix ? "0 8px 8px 0" : "8px 0 0 8px",
		"important"
	);
	$input.parent().addClass("input-affix-wrap");

	// Hapus badge lama supaya tidak duplikat
	$input.siblings(".input-affix-badge").remove();

	if (text) {
		let $badge = $(`<span class="input-affix-badge ${cls}">${text}</span>`);
		if (is_prefix) {
			$badge.insertBefore($input);
		} else {
			$badge.insertAfter($input);
		}
	}
}

function add_input_prefix(frm, fieldname, prefix) {
	add_input_affix(frm, fieldname, prefix, "prefix");
}

function add_input_suffix(frm, fieldname, suffix) {
	add_input_affix(frm, fieldname, suffix, "suffix");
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

// VOID: batalkan SO draft tanpa menghapusnya, seperti FoxPro TmbVoid.
// Baris item tetap ada; SO yang di-VOID hilang dari hitungan open SO dan
// dari pilihan Sales Order di TR / Vendor Invoice.
function setup_void_button(frm) {
	if (frm.doc.docstatus !== 0) return;

	if (frm.doc.custom_voided) {
		frm.page.set_indicator(__("Voided"), "red");
		return;
	}

	frm.add_custom_button(__("Void"), () => {
		frappe.confirm(
			__("Void this Sales Order? It cannot be un-voided, only duplicated."),
			() => {
				frappe.call({
					method: "tbs_indoprostime.tbs_indoprostime.overrides.sales_order.void_sales_order",
					args: { name: frm.doc.name },
					freeze: true,
					freeze_message: __("Voiding..."),
					callback({ message }) {
						if (!message) return;
						frappe.show_alert({ message: __("Sales Order voided"), indicator: "red" });
						frm.reload_doc();
					},
				});
			}
		);
	});
}

// UNPOST: buka kembali SO yang sudah POST menjadi draft, seperti FoxPro Unpost SO.
//
// FoxPro tidak punya Cancel penuh untuk SO yang sudah POST, hanya Unpost, jadi
// tombol Cancel bawaan di form Sales Order dipakai ulang untuk UNPOST: labelnya
// diganti dan aksinya dialihkan. Khusus Sales Order; DocType lain tidak tersentuh.
//
// Dua lapis, karena Frappe memasang tombol itu lewat dua jalur:
//   1. relabel_cancel_as_unpost() mengganti secondary action yang dipasang
//      toolbar.js set_page_actions (jalan sebelum trigger "refresh").
//   2. intercept_cancel_button() menimpa frm.savecancel di instance form, yang
//      dipanggil tombol itu. Ini yang menjaga kalau toolbar memasang ulang
//      tombol Cancel secara async (kasus Workflow aktif) setelah refresh.
//
// Tombol hanya ada kalau user punya permission Cancel, jadi hak UNPOST ikut
// permission itu. Server tetap penegaknya (validate_unpost_allowed).
//
// Catatan: Cancel lewat list view / bulk action tidak melewati jalur ini.
function intercept_cancel_button(frm) {
	if (frm.__tbs_cancel_intercepted) return;
	frm.__tbs_cancel_intercepted = true;

	frm.savecancel = function () {
		show_unpost_dialog(frm);
	};
}

// Menu form yang dibuang di Sales Order.
//
// Delete dibuang supaya setiap nomor SO tetap punya record; draft yang batal
// dibereskan dengan VOID. Penegaknya di server (CustomSalesOrder.on_trash);
// sisanya murni penyederhanaan menu.
//
// Shortcut didaftarkan terpisah dari <li>-nya (page.js prepare_shortcut_obj ->
// frappe.ui.keys.add_shortcut), jadi membuang menunya saja tidak mencabut
// shortcut-nya. frappe.ui.keys.off(key, page) hanya membuang handler milik page
// ini, handler global dengan tombol yang sama tidak ikut terbawa. Key-nya
// di-lowercase karena prepare_shortcut_obj menyimpannya begitu.
//
// Menu dibangun ulang tiap refresh_header, yang jalan sebelum trigger "refresh",
// jadi pembuangannya ikut dipanggil tiap refresh.
const HIDDEN_FORM_MENU_ITEMS = [
	{ label: "Delete", shortcut: "Shift+Ctrl+D" },
	{ label: "Email", shortcut: "Ctrl+E" },
	{ label: "Jump to field", shortcut: "Ctrl+J" },
	{ label: "Reload" },
	{ label: "Remind Me", shortcut: "Shift+R" },
	{ label: "Repeat" },
];

function hide_form_menu_items(frm) {
	for (const { label, shortcut } of HIDDEN_FORM_MENU_ITEMS) {
		frm.page.menu
			.find(".menu-item-label")
			.filter((_i, el) => $(el).text().trim() === __(label))
			.closest("li")
			.remove();

		if (shortcut) {
			frappe.ui.keys.off(shortcut.toLowerCase(), frm.page);
		}
	}
}

function relabel_cancel_as_unpost(frm) {
	if (frm.doc.docstatus !== 1) return;

	// Jangan membuat tombol baru: hanya ganti yang memang sudah dipasang toolbar
	// (artinya permission Cancel ada dan, kalau ada Workflow, transisinya boleh).
	const btn = frm.page.btn_secondary;
	if (!btn || !btn.is(":visible")) return;

	frm.page.set_secondary_action(__("Unpost"), () => show_unpost_dialog(frm));
}

function show_unpost_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Unpost Sales Order"),
		fields: [
			{
				fieldname: "reason",
				fieldtype: "Small Text",
				label: __("Reason"),
				reqd: 1,
			},
		],
		primary_action_label: __("Unpost"),
		primary_action({ reason }) {
			frappe.call({
				method: "tbs_indoprostime.tbs_indoprostime.overrides.sales_order.unpost_sales_order",
				args: { name: frm.doc.name, reason },
				freeze: true,
				freeze_message: __("Unposting..."),
				callback({ message }) {
					if (!message) return;
					dialog.hide();
					frappe.show_alert({
						message: __("Sales Order is a draft again"),
						indicator: "orange",
					});
					frm.reload_doc();
				},
			});
		},
	});
	dialog.show();
}

// FoxPro TmbAdd.Click memblokir saat Add, jadi peringatkan begitu pasangan
// division + branch lengkap, tidak menunggu Save. validate() di server tetap
// penegaknya. Cap-nya per division PER BRANCH, bukan gabungan semua branch.
//
// Keduanya wajib ada sebelum menghitung: pilih division dulu (branch kosong)
// tidak memunculkan alert, nanti saat branch dipilih baru dihitung -- dan
// sebaliknya kalau branch dipilih lebih dulu.
function warn_open_so_limit(frm, changed_field) {
	if (!frm.is_new() || !frm.doc.custom_division || !frm.doc.custom_branch) return;

	const division = frm.doc.custom_division;
	const branch = frm.doc.custom_branch;

	frappe.call({
		method: "tbs_indoprostime.tbs_indoprostime.overrides.sales_order.check_open_so_limit",
		args: { division: division, branch: branch },
		callback(r) {
			if (!r.message || !r.message.message) return;
			// nilainya sudah berubah lagi sejak request dikirim
			if (frm.doc.custom_division !== division || frm.doc.custom_branch !== branch) return;
			frappe.msgprint({
				title: __("Open SO Limit"),
				message: r.message.message,
				indicator: "red",
			});
			if (changed_field) frm.set_value(changed_field, "");
		},
	});
}
