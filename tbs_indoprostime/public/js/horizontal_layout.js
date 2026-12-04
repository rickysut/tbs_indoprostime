// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

// Label di kiri, input di kanan. Dipakai bersama oleh form-form app ini:
//   frappe.ui.form.on("<DocType>", { refresh(frm) { tbs_indoprostime.horizontal_layout.apply(frm); } });

frappe.provide("tbs_indoprostime.horizontal_layout");

(function () {
	"use strict";

	const SKIP_FIELDTYPES = [
		"Table",
		"Table MultiSelect",
		"Section Break",
		"Column Break",
		"Tab Break",
		"Fold",
		"HTML",
		"Button",
		"Heading",
		"Image",
		// Checkbox punya struktur label sendiri, kalau dipaksa jadi melar
		"Check",
	];

	// Field bertingkat baris: label rata atas, tingginya jangan dikunci
	const MULTILINE_FIELDTYPES = [
		"Small Text",
		"Text",
		"Long Text",
		"Text Editor",
		"Code",
		"Markdown Editor",
	];

	const NUMERIC_FIELDTYPES = ["Currency", "Float", "Int", "Percent"];

	const LABEL_WIDTH = 140;
	const INPUT_HEIGHT = 28;
	const DELAY = 700;

	function apply(frm) {
		const fields_to_align = frm.meta.fields
			.filter((df) => !SKIP_FIELDTYPES.includes(df.fieldtype))
			.map((df) => df.fieldname);

		// Field "Name" untuk DocType ber-autoname Prompt dibuat Frappe di layout
		// (frappe/form/layout.js -> get_new_name_field), jadi tidak ada di meta.fields.
		fields_to_align.push("__newname");

		if (!fields_to_align.length) return;

		setTimeout(() => {
			align_fields(frm, fields_to_align);
		}, DELAY);
	}

	function align_fields(frm, fields_to_align) {
		fields_to_align.forEach((field_name) => {
			const f = frm.get_field(field_name);
			if (f) {
				align_field(f);
			}
		});
	}

	function align_field(f) {
		// field berdeskripsi: label rata atas supaya sejajar input, bukan di tengah blok
		const has_description = !!f.df.description;
		const is_multiline = MULTILINE_FIELDTYPES.includes(f.df.fieldtype);
		const label_on_top = has_description || is_multiline;
		const align_items = label_on_top ? "flex-start" : "center";

		f.$wrapper.find(".form-group").attr("style", function (i, s) {
			return (
				(s || "") +
				`display: flex !important; flex-direction: row !important; align-items: ${align_items} !important; gap: 10px !important; margin-bottom: 2px !important; margin-top: 0px !important; padding-top: 0px !important;`
			);
		});

		f.$wrapper.find(".control-label").attr("style", function (i, s) {
			let ret =
				`flex: 0 0 ${LABEL_WIDTH}px !important; min-width: ${LABEL_WIDTH}px !important; margin-bottom: 12px !important; text-align: left !important; font-weight: normal !important;`;

			if (label_on_top) {
				ret += "margin-bottom: 0px !important; padding-top: 5px !important;";
			}

			return (s || "") + ret;
		});

		f.$wrapper.find(".control-input-wrapper").css({
			flex: "1",
			width: "100%",
			"margin-top": "0px",
		});

		if (is_multiline) {
			// cukup lebarnya yang diisi, tingginya biar ikut isi
			f.$wrapper
				.find("textarea, .ql-container, .input-with-feedback, .control-value")
				.attr("style", function (i, s) {
					return (s || "") + "width: 100% !important; max-width: 100% !important;";
				});
			f.$wrapper.find(".control-input, .control-value").css("width", "100%");
			return;
		}

		const is_numeric = NUMERIC_FIELDTYPES.includes(f.df.fieldtype);
		const alignment = is_numeric ? "right" : "left";
		const size = `width: 100% !important; max-width: 100% !important; height: ${INPUT_HEIGHT}px !important; min-height: ${INPUT_HEIGHT}px !important;`;

		f.$wrapper
			.find("input, select, .input-with-feedback, .control-value")
			.attr("style", function (i, s) {
				return (s || "") + size + `text-align: ${alignment} !important;`;
			});

		if (is_numeric) {
			f.$wrapper.find("input").css("padding-right", "10px");
		}

		f.$wrapper.find(".control-input, .control-value").css({
			"min-height": `${INPUT_HEIGHT}px`,
			height: "auto",
			width: "100%",
		});

		f.$wrapper.find("input, select, .input-with-feedback").attr("style", function (i, s) {
			return (s || "") + size;
		});

		if (f.$wrapper.find(".control-input:visible").length > 0) {
			f.$wrapper.find(".control-value").hide();
		}
	}

	Object.assign(tbs_indoprostime.horizontal_layout, { apply });
})();
