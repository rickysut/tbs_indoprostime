import json

import frappe
from frappe import _
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.overrides.sales_order import ensure_so_items_usable


@frappe.whitelist()
def get_used_so_item_details(so_name):
	used = frappe.db.sql(
		"""
		SELECT pi_item.custom_so_detail
		FROM `tabPurchase Invoice Item` pi_item
		JOIN `tabPurchase Invoice` pi ON pi.name = pi_item.parent
		JOIN `tabSales Order Item` soi ON soi.name = pi_item.custom_so_detail
		WHERE pi_item.custom_customer_order = %s
		  AND pi.docstatus != 2
		  AND IFNULL(pi_item.custom_so_detail, '') != ''
		  AND soi.parent = %s
		""",
		(so_name, so_name),
		as_list=True,
	)
	used_by_tr_or_pv = frappe.get_all(
		"Sales Order Item",
		filters={"parent": so_name},
		or_filters={"custom_ntr": ["is", "set"], "custom_pv_no": ["is", "set"]},
		pluck="name",
	)
	return list({row[0] for row in used} | set(used_by_tr_or_pv))


@frappe.whitelist()
def sales_order_query(
	doctype,
	txt,
	searchfield,
	start,
	page_length,
	filters=None,
	as_dict=False,
	reference_doctype=None,
	ignore_user_permissions=False,
):
	filters = json.loads(filters) if isinstance(filters, str) else filters or {}
	exclude_so_details = filters.pop("exclude_so_details", []) or []

	so_filters = {
		**filters,
		"docstatus": 0,
		"workflow_state": "To Bill",
		# a voided SO is dead: its items must not be pickable here
		"custom_voided": ["is", "not set"],
	}

	data = frappe.get_list(
		"Sales Order",
		fields=["name", "transaction_date", "customer", "customer_name"],
		filters=so_filters,
		limit_start=start,
		limit_page_length=page_length,
		order_by="transaction_date desc, name desc",
	)

	result = []
	for d in data:
		total = frappe.db.count("Sales Order Item", {"parent": d.name})
		used = len(get_used_so_item_details(d.name))
		available = total - used
		if available <= 0:
			continue
		result.append([
			d.name,
			f"{d.transaction_date or ''} | {d.customer_name or d.customer or ''} | {available} item(s) available",
		])

	return result


@frappe.whitelist()
def make_purchase_invoice(source_name, target_doc=None, args=None):
	source = frappe.get_doc("Sales Order", source_name)

	if target_doc:
		target = frappe.get_doc(json.loads(target_doc))
	else:
		target = frappe.new_doc("Purchase Invoice")

	selected_items = []
	if isinstance(args, str):
		args = json.loads(args)
	if args:
		selected_items = args.get("filtered_children") or []

	for row in source.items:
		if selected_items and row.name not in selected_items:
			continue
		if row.custom_ntr or row.custom_pv_no:
			continue

		rate = flt(row.custom_cost)
		target.append(
			"items",
			{
				"item_code": row.item_code,
				"item_name": row.item_name,
				"description": row.description,
				"uom": row.uom,
				"qty": 1,
				"rate": rate,
				"custom_cost": row.custom_cost,
				"custom_total_cost": rate,
				"custom_customer_order": source.name,
				"custom_so_detail": row.name,
				"custom_valas": source.custom_valas,
				"custom_kurs": source.custom_kurs or 1,
			},
		)

	# Ambil branch/division/currency dari SO pertama kalau target masih kosong
	if not target.get("custom_branch"):
		target.custom_branch = source.custom_branch
	if not target.get("custom_division"):
		target.custom_division = source.custom_division
	if not target.get("currency"):
		target.currency = source.custom_valas or "IDR"
	if not target.get("exchange_rate"):
		target.exchange_rate = source.custom_kurs or 1

	return target


def on_submit(doc, method=None):
	_update_so_item_links(doc)


def on_cancel(doc, method=None):
	_clear_so_item_links(doc)


def _update_so_item_links(doc):
	for item in doc.items:
		if not item.custom_so_detail:
			continue
		frappe.db.set_value(
			"Sales Order Item",
			item.custom_so_detail,
			{
				"custom_purchase_invoice": doc.name,
				"custom_purchase_invoice_item": item.name,
			},
			update_modified=False,
		)


def _clear_so_item_links(doc):
	for item in doc.items:
		if not item.custom_so_detail:
			continue
		frappe.db.set_value(
			"Sales Order Item",
			item.custom_so_detail,
			{
				"custom_purchase_invoice": "",
				"custom_purchase_invoice_item": "",
			},
			update_modified=False,
		)


def _check_not_in_tr_or_pv(doc):
	for item in doc.items:
		if not item.custom_so_detail:
			continue

		so_item = frappe.db.get_value(
			"Sales Order Item",
			item.custom_so_detail,
			["custom_ntr", "custom_pv_no"],
			as_dict=True,
			for_update=True,
		)
		if so_item and (so_item.custom_pv_no or so_item.custom_ntr):
			frappe.throw(
				_("Row {0}: Item exists in TR/PV {1}").format(
					item.idx, so_item.custom_pv_no or so_item.custom_ntr
				)
			)


def update_sales_order_costs(doc, method=None):
	ensure_so_items_usable([(item.idx, item.custom_so_detail) for item in doc.items])
	_check_not_in_tr_or_pv(doc)
	for item in doc.items:
		if not item.custom_so_detail:
			continue

		so_item_qty = frappe.db.get_value("Sales Order Item", item.custom_so_detail, "qty")
		if so_item_qty is None:
			continue

		new_cost = flt(item.rate)
		new_total_cost = new_cost * flt(so_item_qty)

		frappe.db.set_value(
			"Sales Order Item",
			item.custom_so_detail,
			{
				"custom_cost": new_cost,
				"custom_total_cost": new_total_cost,
			},
			update_modified=False,
		)
