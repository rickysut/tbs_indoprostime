// Sales Order tidak boleh di-Cancel maupun di-Delete:
//   - Cancel penuh tidak ada di FoxPro, yang ada hanya Unpost (lihat
//     sales_order.js: tombol Cancel di form dialihkan jadi UNPOST).
//   - Delete dilarang supaya setiap nomor SO tetap punya record; draft yang
//     batal dibereskan dengan VOID.
//
// Dua menu itu dibuang dari bulk action list view. Penegaknya tetap di server
// (CustomSalesOrder.before_cancel dan on_trash); ini hanya supaya user tidak
// ditawari aksi yang pasti ditolak.
//
// WAJIB menempel ke setting yang sudah ada, bukan menimpanya: file ini
// digabung SETELAH sales_order_list.js milik ERPNext (meta.py add_code_via_hook
// jalan setelah _add_code), dan di sana ada add_fields serta get_indicator yang
// mengatur warna status di list. Assign langsung akan menghapus semuanya.
(function () {
	frappe.provide("frappe.listview_settings");

	const settings = (frappe.listview_settings["Sales Order"] =
		frappe.listview_settings["Sales Order"] || {});
	const original_onload = settings.onload;

	// Menu dibangun di setup_page_head, yang jalan sebelum settings.onload
	// (base_list.js init: setup_page -> setup_view), jadi di onload item-nya
	// sudah ada dan tinggal dibuang. Label dicocokkan dengan konteks terjemahan
	// yang sama seperti saat dibuat di list_view.js get_actions_menu_items().
	settings.onload = function (listview) {
		if (original_onload) original_onload.call(this, listview);

		const context = "Button in list view actions menu";
		for (const label of [__("Cancel", null, context), __("Delete", null, context)]) {
			listview.page.actions
				.find(".menu-item-label")
				.filter((_i, el) => $(el).text().trim() === label)
				.closest("li")
				.remove();
		}
	};
})();
