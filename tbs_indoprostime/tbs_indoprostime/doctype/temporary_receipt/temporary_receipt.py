import frappe
from erpnext.accounts.general_ledger import make_gl_entries
from erpnext.controllers.accounts_controller import AccountsController
from frappe import _
from frappe.utils import flt, now

from tbs_indoprostime.tbs_indoprostime.utils.accounting import (
	base_amount,
	get_default_cost_center,
	gl_pair,
	reverse_gl_entries,
	validate_account,
	validate_exchange_rate,
)


class TemporaryReceipt(AccountsController):
	"""Uang muka operasional per Sales Order.

	Jurnal mengikuti status: dibuat saat Paid, ditutup saat Posted, dibalik saat Cancelled.
	"""

	def validate(self):
		validate_exchange_rate(self, "exchange_rate")
		self.cost_center = self.cost_center or get_default_cost_center(self.company)
		validate_account(self, self.gl_cash, _("GL Cash"))
		validate_account(self, self.gl_tr, _("GL TR"))
		self.validate_items()
		self.total_tr = sum(flt(row.tr_cost) for row in self.items)
		self.total_pv = 0
		self.balance = self.total_tr
		self.status = "Draft"

	def validate_items(self):
		sales_order = get_open_sales_order(self.sales_order) if self.sales_order else None
		if sales_order:
			if (sales_order.custom_valas or sales_order.currency) != self.currency:
				frappe.throw(_("Currency does not match Sales Order {0}").format(sales_order.name))
			self.update(get_order_header(sales_order))

		old = self.get_doc_before_save()
		previous_costs = {row.so_detail: row.previous_cost for row in old.items} if old else {}
		used = set()

		for row in self.items:
			if flt(row.tr_cost) <= 0:
				frappe.throw(_("Row {0}: TR Cost must be greater than 0").format(row.idx))
			row.pv_cost, row.pv_no, row.pv_date = 0, None, None

			if not sales_order:
				if row.so_detail:
					frappe.throw(_("Row {0}: Item is from a Sales Order, select the Sales Order").format(row.idx))
				continue

			if not row.so_detail or row.so_detail in used:
				frappe.throw(_("Row {0}: Select a unique item from the Sales Order").format(row.idx))
			used.add(row.so_detail)

			so_item = check_so_item(row.so_detail, self.sales_order, self.name, row.idx)
			row.item_code = so_item.item_code
			row.description = so_item.description
			row.previous_cost = previous_costs.get(row.so_detail, so_item.custom_cost)

	def on_update(self):
		old = self.get_doc_before_save()
		if old:
			current = {row.so_detail for row in self.items}
			self.release_so_items([row for row in old.items if row.so_detail not in current])
		self.stamp_so_items()

	def before_submit(self):
		self.paid_date = self.cancel_date = self.posted_date = None
		self.status = "Unpaid"

	def before_update_after_submit(self):
		if (self.cancel_date or self.posted_date) and not self.paid_date:
			frappe.throw(_("TR has not been paid"))
		if self.cancel_date and self.posted_date:
			frappe.throw(_("A cancelled TR cannot be posted"))
		if flt(self.total_pv) and (self.cancel_date or not self.paid_date):
			frappe.throw(_("TR already has a Payment Voucher"))

		if self.posted_date:
			self.status = "Posted"
		elif self.cancel_date:
			self.status = "Cancelled"
		else:
			self.status = "Paid" if self.paid_date else "Unpaid"

	def on_update_after_submit(self):
		self.sync_gl_entries()
		old = self.get_doc_before_save()
		if self.cancel_date and not old.cancel_date:
			self.release_so_items(self.items)
		elif old.cancel_date and not self.cancel_date:
			for row in self.items:
				if row.so_detail:
					so_item = check_so_item(row.so_detail, self.sales_order, self.name, row.idx)
					row.db_set("previous_cost", so_item.custom_cost)
			self.stamp_so_items()

	def before_cancel(self):
		if self.paid_date:
			frappe.throw(_("Cannot void TR: it has been paid"))
		self.status = "Void"

	def on_cancel(self):
		super().on_cancel()
		self.ignore_linked_doctypes = ("Sales Order", "GL Entry")
		self.sync_gl_entries()
		self.release_so_items(self.items)

	def on_trash(self):
		self.release_so_items(self.items)

	def get_gl_state(self):
		"""Which set of journal entries this TR should have right now."""
		if self.docstatus == 2 or self.cancel_date or not self.paid_date:
			return ""
		return "paid+closed" if self.posted_date else "paid"

	def sync_gl_entries(self):
		"""Post, repost or reverse the journal so it matches the current status."""
		state = self.get_gl_state()
		if state == (self.gl_state or ""):
			return

		if self.gl_state:
			reverse_gl_entries(self)

		entries = self.build_gl_entries(state)
		if entries:
			make_gl_entries(entries)

		self.db_set("gl_state", state, update_modified=False)

	def build_gl_entries(self, state):
		if not state:
			return []

		validate_exchange_rate(self, "exchange_rate")
		precision = self.precision("total_tr")
		remarks = _("TR {0} for {1}").format(self.name, self.staff_name or self.staff)

		# Cash handed to the staff
		entries = gl_pair(
			self,
			debit_account=self.gl_tr,
			credit_account=self.gl_cash,
			amount=base_amount(self, self.total_tr, precision),
			posting_date=self.paid_date,
			remarks=remarks,
		)

		if state == "paid+closed":
			difference = flt(self.total_tr) - flt(self.total_pv)
			if difference:
				amount = base_amount(self, abs(difference), precision)
				# A positive difference is cash coming back from the staff
				debit, credit = (self.gl_cash, self.gl_tr) if difference > 0 else (self.gl_tr, self.gl_cash)
				entries += gl_pair(
					self,
					debit_account=debit,
					credit_account=credit,
					amount=amount,
					posting_date=self.posted_date,
					remarks=remarks,
				)

		return entries

	def stamp_so_items(self):
		for row in self.items:
			if row.so_detail:
				set_so_item(
					row.so_detail,
					row.tr_cost,
					{"custom_ntr": self.name, "custom_kurs": flt(self.exchange_rate)},
				)

	def release_so_items(self, rows):
		for row in rows:
			if row.so_detail and frappe.db.get_value("Sales Order Item", row.so_detail, "custom_ntr") == self.name:
				set_so_item(row.so_detail, row.previous_cost, {"custom_ntr": None})


def get_open_sales_order(name):
	sales_order = frappe.get_doc("Sales Order", name)
	sales_order.check_permission("read")
	if sales_order.docstatus != 0 or sales_order.custom_posted or sales_order.custom_voided:
		frappe.throw(_("Sales Order {0} is already posted or voided").format(name))
	return sales_order


def get_order_header(sales_order):
	return {
		"division": sales_order.custom_division,
		"branch": sales_order.custom_branch,
		"consignee": sales_order.custom_importer__consignee,
		"mawb": sales_order.custom_mawb or sales_order.custom_mbl,
		"hawb": sales_order.custom_hawb or sales_order.custom_hbl,
		"vessel": sales_order.custom_flight_ai or sales_order.custom_mother_ves,
		"eta": sales_order.custom_eta,
	}


def check_so_item(so_detail, sales_order, tr_name, idx):
	"""Return the Sales Order Item if this TR may use it. Locks the row until commit."""
	so_item = frappe.db.get_value(
		"Sales Order Item",
		so_detail,
		[
			"parent",
			"item_code",
			"description",
			"custom_cost",
			"custom_purchase_invoice",
			"custom_ntr",
			"custom_pv_no",
		],
		as_dict=True,
		for_update=True,
	)
	if not so_item or so_item.parent != sales_order:
		frappe.throw(_("Row {0}: Item not found in Sales Order {1}").format(idx, sales_order))

	vendor_invoice = so_item.custom_purchase_invoice or frappe.db.get_value(
		"Purchase Invoice Item", {"custom_so_detail": so_detail, "docstatus": ["<", 2]}, "parent"
	)
	if vendor_invoice:
		frappe.throw(_("Row {0}: Item exists in Vendor Invoice {1}").format(idx, vendor_invoice))
	if so_item.custom_pv_no:
		frappe.throw(_("Row {0}: Item exists in PV {1}").format(idx, so_item.custom_pv_no))
	if so_item.custom_ntr and so_item.custom_ntr != tr_name:
		frappe.throw(_("Row {0}: Item exists in TR {1}").format(idx, so_item.custom_ntr))
	return so_item


def set_so_item(so_detail, cost, values):
	so_item = frappe.db.get_value("Sales Order Item", so_detail, ["parent", "qty"], as_dict=True)
	if not so_item:
		return
	values.update(custom_cost=flt(cost), custom_total_cost=flt(so_item.qty) * flt(cost))
	frappe.db.set_value("Sales Order Item", so_detail, values, update_modified=False)
	# Bump the parent so an already opened Sales Order form cannot overwrite these values
	frappe.db.set_value("Sales Order", so_item.parent, "modified", now(), update_modified=False)


@frappe.whitelist()
def get_sales_order_data(sales_order, temporary_receipt=None):
	frappe.has_permission("Temporary Receipt", "write", throw=True)
	doc = get_open_sales_order(sales_order)

	invoiced = set(
		frappe.get_all(
			"Purchase Invoice Item",
			filters={"custom_customer_order": sales_order, "docstatus": ["<", 2]},
			pluck="custom_so_detail",
		)
	)
	items = [
		{
			"so_detail": row.name,
			"item_code": row.item_code,
			"description": row.description,
			"tr_cost": row.custom_cost,
		}
		for row in doc.items
		if row.name not in invoiced
		and not row.custom_purchase_invoice
		and not row.custom_pv_no
		and (not row.custom_ntr or row.custom_ntr == temporary_receipt)
	]

	header = get_order_header(doc)
	header["currency"] = doc.custom_valas or doc.currency
	header["exchange_rate"] = doc.custom_kurs or 1
	return {"header": header, "items": items}
