// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.query_reports["IPT - Master Manifest"] = {
	filters: [
		{
			fieldname: "division",
			label: __("Division"),
			fieldtype: "Link",
			options: "Division",
			default: "AE",
		},
		{
			fieldname: "from_date",
			label: __("ETD From"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.month_start(),
		},
		{
			fieldname: "to_date",
			label: __("ETD To"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.month_end(),
		},
		{
			fieldname: "branch",
			label: __("Branch"),
			fieldtype: "Link",
			options: "Branch",
		},
		{
			fieldname: "from_master",
			label: __("From Master No"),
			fieldtype: "Data",
		},
		{
			fieldname: "to_master",
			label: __("To Master No"),
			fieldtype: "Data",
		},
		{
			// FoxPro: coxForm, Detail -> SoMm_RegD.frx, Summary -> SOMm_RegS.frx
			fieldname: "report_form",
			label: __("Report Form"),
			fieldtype: "Select",
			options: ["Summary", "Detail"],
			default: "Summary",
		},
	],

	onload(report) {
		// Menu Export bawaan membuang kepala surat dan garis tabelnya.
		report.page.add_inner_button(__("Export Excel"), () => {
			open_url_post(frappe.request.url, {
				cmd: "tbs_indoprostime.tbs_indoprostime.report.ipt___master_manifest.ipt___master_manifest.export_xlsx",
				filters: report.get_filter_values(true),
			});
		});
	},
};
