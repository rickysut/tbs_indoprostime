import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt import set_so_item


class PaymentVoucher(Document):
	def validate(self):
		used = set()
		for row in self.items:
			if flt(row.cost) <= 0:
				frappe.throw(_("Row {0}: Cost must be greater than 0").format(row.idx))
			if row.tr_detail in used:
				frappe.throw(_("Row {0}: TR item is selected twice").format(row.idx))
			used.add(row.tr_detail)
			self.set_tr_values(row)
		self.total_amount = sum(flt(row.cost) for row in self.items)

	def set_tr_values(self, row):
		tr = frappe.db.get_value(
			"Temporary Receipt",
			row.temporary_receipt,
			["docstatus", "staff", "currency", "sales_order", "paid_date", "cancel_date", "posted_date"],
			as_dict=True,
			for_update=True,
		)
		if not tr or tr.docstatus != 1 or not tr.paid_date or tr.cancel_date or tr.posted_date:
			frappe.throw(
				_("Row {0}: TR {1} must be paid and not cancelled or posted").format(
					row.idx, row.temporary_receipt
				)
			)
		if tr.staff != self.staff or tr.currency != self.currency:
			frappe.throw(
				_("Row {0}: Staff and Currency must match TR {1}").format(row.idx, row.temporary_receipt)
			)

		tr_item = frappe.db.get_value(
			"Temporary Receipt Item",
			{"name": row.tr_detail, "parent": row.temporary_receipt},
			["so_detail", "item_code", "description", "job_no"],
			as_dict=True,
		)
		if not tr_item:
			frappe.throw(_("Row {0}: Use Get TR Items to select the TR item").format(row.idx))
		row.update(tr_item)
		row.sales_order = tr.sales_order

	def on_submit(self):
		self.update_linked_documents()

	def before_cancel(self):
		for name in {row.temporary_receipt for row in self.items}:
			if frappe.db.get_value("Temporary Receipt", name, "posted_date", for_update=True):
				frappe.throw(_("Cannot void PV: TR {0} has been posted").format(name))

	def on_cancel(self):
		self.ignore_linked_doctypes = ("Sales Order", "Temporary Receipt")
		self.update_linked_documents()

	def update_linked_documents(self):
		for row in self.items:
			update_tr_item(row.tr_detail)
		for name in {row.temporary_receipt for row in self.items}:
			update_tr_totals(name)


def update_tr_item(tr_detail):
	"""Recalculate PV values of a TR item and its Sales Order Item from submitted PVs."""
	payments = frappe.get_all(
		"Payment Voucher Item",
		filters={"tr_detail": tr_detail, "docstatus": 1},
		fields=["parent", "cost"],
		order_by="modified desc",
	)
	total = sum(flt(d.cost) for d in payments)
	pv_no = payments[0].parent if payments else None
	pv_date = frappe.db.get_value("Payment Voucher", pv_no, "transaction_date") if pv_no else None

	frappe.db.set_value(
		"Temporary Receipt Item", tr_detail, {"pv_cost": total, "pv_no": pv_no, "pv_date": pv_date}
	)

	tr_item = frappe.db.get_value(
		"Temporary Receipt Item", tr_detail, ["so_detail", "tr_cost"], as_dict=True
	)
	if tr_item.so_detail:
		cost = total if payments else tr_item.tr_cost
		set_so_item(tr_item.so_detail, cost, {"custom_pv_no": pv_no})


def update_tr_totals(name):
	rows = frappe.get_all(
		"Temporary Receipt Item", filters={"parent": name}, fields=["tr_cost", "pv_cost"]
	)
	total_pv = sum(flt(d.pv_cost) for d in rows)
	frappe.db.set_value(
		"Temporary Receipt",
		name,
		{"total_pv": total_pv, "balance": sum(flt(d.tr_cost) for d in rows) - total_pv},
	)


@frappe.whitelist()
def get_tr_items(staff, currency):
	frappe.has_permission("Payment Voucher", "write", throw=True)
	receipts = frappe.get_list(
		"Temporary Receipt",
		filters={
			"docstatus": 1,
			"staff": staff,
			"currency": currency,
			"paid_date": ["is", "set"],
			"cancel_date": ["is", "not set"],
			"posted_date": ["is", "not set"],
		},
		fields=["name", "sales_order"],
		limit_page_length=0,
	)
	if not receipts:
		return []

	sales_orders = {d.name: d.sales_order for d in receipts}
	rows = frappe.get_all(
		"Temporary Receipt Item",
		filters={"parent": ["in", list(sales_orders)]},
		fields=["name", "parent", "so_detail", "item_code", "description", "job_no", "tr_cost", "pv_cost"],
		order_by="parent, idx",
	)
	return [
		{
			"temporary_receipt": d.parent,
			"tr_detail": d.name,
			"sales_order": sales_orders[d.parent],
			"so_detail": d.so_detail,
			"item_code": d.item_code,
			"description": d.description,
			"job_no": d.job_no,
			"cost": flt(d.tr_cost) - flt(d.pv_cost),
		}
		for d in rows
		if flt(d.tr_cost) > flt(d.pv_cost)
	]
