import frappe
from erpnext.controllers.accounts_controller import AccountsController
from frappe import _
from frappe.model.naming import make_autoname
from frappe.utils import cint, flt, formatdate, getdate, now, strip_html, today

from tbs_indoprostime.utils.audit_log import log_audit
from tbs_indoprostime.tbs_indoprostime.doctype.console_entry.console_entry import (
	get_project_and_cost_center_by_division,
)
from tbs_indoprostime.tbs_indoprostime.overrides.sales_order import (
	get_open_sales_order,
	so_item_currency,
)
from tbs_indoprostime.tbs_indoprostime.utils.accounting import (
	base_amount,
	get_default_cost_center,
	gl_pair,
	post_gl_entries,
	reverse_gl_entries,
	validate_account,
	validate_exchange_rate,
)


# Padanan hak menu FoxPro (main.prg menyimpannya terbalik: _pass[n] = .T. berarti
# TIDAK punya akses, menu 99 = superuser yang lolos semua cek).
ROLE_EDIT_OTHERS = "TR Supervisor"  # hak 10: boleh mengubah TR milik operator lain
ROLE_REVERSAL = "TR Reversal Manager"  # hak 12: UN-PAY, UN-CANCEL, UN-POST
ROLE_VOID = "TR Void Manager"  # hak 1: VOID


def authorize(role, reason):
	"""Padanan Form/authorize_ex.scx: butuh hak dan Note yang wajib diisi.

	FoxPro meminta orang kedua mengetik userid + password; di sini cukup role
	pada user yang sedang login, alasannya tetap wajib dan ikut dicatat.
	Administrator = menu 99, lolos cek role tapi alasannya tetap harus diisi.
	"""
	if not reason or not str(reason).strip():
		frappe.throw(_("Fill in the reason to authorize this action"))
	if frappe.session.user == "Administrator":
		return
	if role not in frappe.get_roles():
		frappe.throw(_("You don't have access to AUTHORIZE this procedure: role {0}").format(role))


class TemporaryReceipt(AccountsController):
	"""Uang muka operasional per Sales Order.

	Jurnal mengikuti status: dibuat saat Paid, ditutup saat Posted, dibalik saat Cancelled.
	"""

	def validate(self):
		self.check_operator()
		validate_exchange_rate(self, "exchange_rate")
		self.cost_center = self.cost_center or get_default_cost_center(self.company)
		validate_account(self, self.gl_cash, _("GL Cash"))
		validate_account(self, self.gl_tr, _("GL TR"))
		self.validate_items()
		self.total_tr = sum(flt(row.tr_cost) for row in self.items)
		self.total_pv = 0
		self.balance = self.total_tr
		self.status = "Draft"

	def check_operator(self):
		"""FoxPro check_editable: TR orang lain hanya boleh diubah pemegang hak 10."""
		if self.is_new() or self.owner == frappe.session.user:
			return
		if frappe.session.user == "Administrator" or ROLE_EDIT_OTHERS in frappe.get_roles():
			return
		frappe.throw(_("You are not {0}").format(self.owner))

	def validate_items(self):
		sales_order = get_open_sales_order(self.sales_order) if self.sales_order else None
		if sales_order:
			self.update(get_order_header(sales_order))

		old = self.get_doc_before_save()
		previous_costs = {row.so_detail: row.previous_cost for row in old.items} if old else {}
		old_tr_costs = {row.so_detail: flt(row.tr_cost) for row in old.items} if old else {}
		used = set()
		available = get_available_so_items(sales_order, self.name, self.currency) if sales_order else []

		for row in self.items:
			if flt(row.tr_cost) <= 0:
				frappe.throw(_("Row {0}: TR Cost must be greater than 0").format(row.idx))
			row.pv_cost, row.pv_no, row.pv_date = 0, None, None

			if not sales_order:
				if row.so_detail:
					frappe.throw(_("Row {0}: Item is from a Sales Order, select the Sales Order").format(row.idx))
				continue

			# Baris yang diisi manual: cocokkan item ke line Sales Order, seperti FoxPro
			if not row.so_detail and row.item_code:
				match = next(
					(d for d in available if d.item_code == row.item_code and d.name not in used), None
				)
				if not match:
					frappe.throw(
						_("Row {0}: Item {1} is not available in Sales Order {2}").format(
							row.idx, row.item_code, sales_order.name
						)
					)
				row.so_detail = match.name

			if not row.so_detail or row.so_detail in used:
				frappe.throw(_("Row {0}: Select a unique item from the Sales Order").format(row.idx))
			used.add(row.so_detail)

			so_item = check_so_item(row.so_detail, self.sales_order, self.name, row.idx)
			# Satu TR satu currency, seperti filter valas di FoxPro (tmbTR / trentry)
			if so_item_currency(sales_order, so_item) != self.currency:
				frappe.throw(_("Row {0}: Item currency is not {1}").format(row.idx, self.currency))
			if flt(row.tr_cost) != old_tr_costs.get(row.so_detail):
				self.warn_cost_above_order_line(row, so_item)
			row.item_code = so_item.item_code
			row.description = so_item.description
			row.previous_cost = previous_costs.get(row.so_detail, so_item.custom_cost)

	def warn_cost_above_order_line(self, row, so_item):
		"""Peringatkan saat TR Cost melebihi nilai jual baris SO-nya.

		Dibandingkan dalam Rupiah, karena sisi biaya dan sisi jual baris SO bisa
		beda valas: biaya pakai custom_valas/custom_kurs, jual pakai amount
		dengan custom_kurs_jual. Sasarannya salah satuan -- angka rupiah diketik
		ke TR yang bervalas asing.

		Peringatan saja, tidak pernah memblokir, karena TR adalah uang muka dan
		bukan biaya final: FoxPro menulis tr_cost ke sodtl.cost lebih dulu, lalu
		PV menimpanya dengan pv_cost yang biasanya lebih kecil. Baris SO yang
		rugi juga keadaan yang sah. FoxPro (trentry.scx colTrcost) tidak punya
		batas ini sama sekali, dan Payment Voucher -- yang menulis biaya final --
		juga tidak.

		Dipanggil hanya saat tr_cost-nya berubah, seperti
		Sales Order.warn_duplicate_house_bill, supaya edit lain tidak
		memunculkan peringatan yang sama berulang kali.
		"""
		limit = flt(so_item.amount) * (flt(so_item.custom_kurs_jual) or 1)
		if not limit:
			return

		cost = flt(row.tr_cost) * (flt(self.exchange_rate) or 1)
		if cost > limit:
			frappe.msgprint(
				_("Row {0}: TR Cost {1} is above the Sales Order line value {2}").format(
					row.idx,
					frappe.format_value(cost, {"fieldtype": "Currency"}),
					frappe.format_value(limit, {"fieldtype": "Currency"}),
				),
				title=_("TR Cost Above Order Line"),
				indicator="orange",
			)

	def on_update(self):
		# FoxPro mencatat ADD di cmdadd dan EDIT di cmdedit; di sini keduanya
		# lewat Save, dibedakan oleh in_insert.
		log_audit("Temporary Receipt", self.name, "ADD" if self.flags.in_insert else "EDIT")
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
		if self.posted_date and self.paid_date and getdate(self.posted_date) < getdate(self.paid_date):
			frappe.throw(
				_("Post date should be later than Payment date ({0})").format(
					formatdate(self.paid_date)
				)
			)
		if self.posted_date and not flt(self.total_pv):
			frappe.throw(
				_("TR cannot be posted without a Payment Voucher. Use Cancel Date to return the full amount")
			)

		self.check_reversal()

		# TR yang dibuka lagi tidak lagi "ditutup PV", dari mana pun pembukaannya
		if not self.posted_date:
			self.closed_by_pv = None

		if self.posted_date:
			self.status = "Posted"
		elif self.cancel_date:
			self.status = "Cancelled"
		else:
			self.status = "Paid" if self.paid_date else "Unpaid"

	def check_reversal(self):
		"""FoxPro cmdpaid/cmdCancel/cmdpost: pembatalan status butuh hak 12.

		Tanggalnya juga tidak boleh sudah lewat -- FoxPro hanya mengizinkan
		UN-PAY/UN-CANCEL selama tanggal yang mau dibatalkan belum terlampaui.
		UN-POST tidak punya batas tanggal, hanya otorisasi -- kecuali kalau TR
		dibuka kembali oleh sistem karena PV penutupnya dibatalkan.
		"""
		old = self.get_doc_before_save()
		if not old:
			return

		reason = self.flags.authorize_reason

		if old.paid_date and not self.paid_date:
			if getdate(old.paid_date) < getdate():
				frappe.throw(
					_("Can't un-pay TR: date should be later than ({0})").format(
						formatdate(getdate())
					)
				)
			authorize(ROLE_REVERSAL, reason)

		if old.cancel_date and not self.cancel_date:
			if getdate(old.cancel_date) < getdate():
				frappe.throw(
					_("Can't un-cancel TR: date should be later than ({0})").format(
						formatdate(getdate())
					)
				)
			authorize(ROLE_REVERSAL, reason)

		if old.posted_date and not self.posted_date and not self.flags.system_reversal:
			# system_reversal: TR ini ditutup otomatis oleh PV (close_tr), lalu PV-nya
			# dibatalkan. Penutupannya aksi sistem, jadi pembukaannya juga.
			authorize(ROLE_REVERSAL, reason)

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
		if not self.flags.authorize_reason:
			frappe.throw(_("Void the TR with the VOID button, so the reason is recorded"))
		authorize(ROLE_VOID, self.flags.authorize_reason)
		self.printed_date = None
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
			post_gl_entries(self, entries)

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


def get_order_header(sales_order):
	header = {
		"job_no": sales_order.po_no,
		"division": sales_order.custom_division,
		"branch": sales_order.custom_branch,
		"consignee": sales_order.custom_importer__consignee,
		"mawb": sales_order.custom_mawb or sales_order.custom_mbl,
		"hawb": sales_order.custom_hawb or sales_order.custom_hbl,
		"vessel": sales_order.custom_flight_ai or sales_order.custom_mother_ves,
		"eta": sales_order.custom_eta,
	}

	# Cost Center ikut Sales Order; kalau SO kosong, ambil dari Project milik Division
	cost_center = sales_order.cost_center
	if not cost_center and sales_order.custom_division:
		cost_center = get_project_and_cost_center_by_division(sales_order.custom_division)[1]
	if cost_center:
		header["cost_center"] = cost_center

	return header


def check_so_item(so_detail, sales_order, tr_name, idx):
	"""Return the Sales Order Item if this TR may use it. Locks the row until commit."""
	so_item = frappe.db.get_value(
		"Sales Order Item",
		so_detail,
		[
			"parent",
			"item_code",
			"description",
			"amount",
			"custom_cost",
			"custom_kurs_jual",
			"custom_valas",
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


def get_tr_exchange_rate(sales_order, rows, currency):
	"""Kurs TR: dari header Sales Order kalau currency-nya sama, kalau beda dari baris terpilih."""
	if currency == (sales_order.custom_valas or sales_order.currency):
		return flt(sales_order.custom_kurs) or 1
	for row in rows:
		if flt(row.custom_kurs):
			return flt(row.custom_kurs)
	return 1


def get_available_so_items(doc, temporary_receipt=None, currency=None):
	"""Line Sales Order yang masih boleh dipakai TR ini."""
	invoiced = set(
		frappe.get_all(
			"Purchase Invoice Item",
			filters={"custom_customer_order": doc.name, "docstatus": ["<", 2]},
			pluck="custom_so_detail",
		)
	)
	return [
		row
		for row in doc.items
		if row.name not in invoiced
		and not row.custom_purchase_invoice
		and not row.custom_pv_no
		and (not row.custom_ntr or row.custom_ntr == temporary_receipt)
		and (not currency or so_item_currency(doc, row) == currency)
	]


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
	"""Sales Order yang masih punya item untuk TR. SO yang itemnya sudah terpakai semua disembunyikan."""
	frappe.has_permission("Temporary Receipt", "write", throw=True)
	filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
	temporary_receipt = filters.get("temporary_receipt")

	so_filters = {
		"docstatus": 0,
		"total_qty": [">", 0],
		"custom_posted": ["is", "not set"],
		"custom_voided": ["is", "not set"],
	}
	if txt:
		so_filters["name"] = ["like", f"%{txt}%"]

	orders = frappe.get_list(
		"Sales Order",
		fields=["name", "po_no", "customer_name", "transaction_date"],
		filters=so_filters,
		limit_start=cint(start),
		limit_page_length=cint(page_length),
		order_by="creation desc",
	)
	if not orders:
		return []

	names = [d.name for d in orders]
	invoiced = set(
		frappe.get_all(
			"Purchase Invoice Item",
			filters={"custom_customer_order": ["in", names], "docstatus": ["<", 2]},
			pluck="custom_so_detail",
		)
	)
	available = frappe.get_all(
		"Sales Order Item",
		filters={
			"parent": ["in", names],
			"custom_pv_no": ["is", "not set"],
			"custom_purchase_invoice": ["is", "not set"],
		},
		or_filters=[["custom_ntr", "is", "not set"], ["custom_ntr", "=", temporary_receipt or ""]],
		fields=["name", "parent"],
	)

	counts = {}
	for row in available:
		if row.name not in invoiced:
			counts[row.parent] = counts.get(row.parent, 0) + 1

	return [
		[
			d.name,
			f"{d.po_no or ''} | {d.customer_name or ''} | {counts[d.name]} item(s) available",
		]
		for d in orders
		if counts.get(d.name)
	]


@frappe.whitelist()
def sales_order_item_query(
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
	"""Item Code di grid TR hanya dari line Sales Order terpilih yang masih tersedia."""
	frappe.has_permission("Temporary Receipt", "write", throw=True)
	filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
	if not filters.get("sales_order"):
		return []

	doc = get_open_sales_order(filters["sales_order"])
	exclude = set(filters.get("exclude") or [])
	txt = (txt or "").lower()

	results = {}
	for row in get_available_so_items(doc, filters.get("temporary_receipt"), filters.get("currency")):
		if row.item_code in exclude or row.item_code in results:
			continue
		description = strip_html(row.description or "").strip().replace("\n", " ")[:80]
		if txt and txt not in row.item_code.lower() and txt not in description.lower():
			continue
		results[row.item_code] = [row.item_code, description]

	return list(results.values())


@frappe.whitelist()
def get_so_item(sales_order, item_code, temporary_receipt=None, exclude=None, currency=None):
	"""Detail line Sales Order untuk item yang dipilih manual di grid TR."""
	frappe.has_permission("Temporary Receipt", "write", throw=True)
	doc = get_open_sales_order(sales_order)
	exclude = set(frappe.parse_json(exclude) if isinstance(exclude, str) else (exclude or []))

	for row in get_available_so_items(doc, temporary_receipt, currency):
		if row.item_code == item_code and row.name not in exclude:
			return {
				"so_detail": row.name,
				"description": row.description,
				"tr_cost": row.custom_cost,
			}

	frappe.throw(_("Item {0} is not available in Sales Order {1}").format(item_code, sales_order))


@frappe.whitelist()
def get_sales_order_data(sales_order, temporary_receipt=None, so_details=None, currency=None):
	frappe.has_permission("Temporary Receipt", "write", throw=True)
	doc = get_open_sales_order(sales_order)

	currency = currency or doc.custom_valas or doc.currency
	rows = get_available_so_items(doc, temporary_receipt, currency)

	# so_details: pilihan user di dialog "Create -> Temporary Receipt" dari form Sales Order
	so_details = frappe.parse_json(so_details) if isinstance(so_details, str) else so_details
	if so_details:
		chosen = set(so_details)
		rows = [row for row in rows if row.name in chosen]

	items = [
		{
			"so_detail": row.name,
			"item_code": row.item_code,
			"description": row.description,
			"tr_cost": row.custom_cost,
		}
		for row in rows
	]

	header = get_order_header(doc)
	header["currency"] = currency
	header["exchange_rate"] = get_tr_exchange_rate(doc, rows, currency)
	return {"header": header, "items": items}


@frappe.whitelist()
def get_tr_candidates(sales_order):
	"""Line Sales Order yang masih bisa jadi TR, untuk dialog pilih item di form Sales Order."""
	frappe.has_permission("Temporary Receipt", "create", throw=True)
	doc = get_open_sales_order(sales_order)

	return [
		{
			"so_detail": row.name,
			"item_code": row.item_code,
			"description": strip_html(row.description or "").strip().replace("\n", " ")[:80],
			"currency": so_item_currency(doc, row),
			"cost": flt(row.custom_cost),
		}
		for row in get_available_so_items(doc)
	]


@frappe.whitelist()
def get_gl_preview(name):
	"""Jurnal yang akan terbentuk saat TR dibayar, tanpa menulis ke GL."""
	doc = frappe.get_doc("Temporary Receipt", name)
	doc.check_permission("read")
	# Draft belum punya tanggal bayar, pakai tanggal dokumen agar jurnal bisa dibentuk
	doc.paid_date = doc.paid_date or doc.transaction_date
	return doc.build_gl_entries("paid")


STATUS_ACTIONS = {
	"pay": ("paid_date", True),
	"unpay": ("paid_date", False),
	"cancel": ("cancel_date", True),
	"uncancel": ("cancel_date", False),
	"post": ("posted_date", True),
	"unpost": ("posted_date", False),
}

REVERSAL_ACTIONS = ("unpay", "uncancel", "unpost")
# FoxPro mencatat CANCEL lewat fLogs_add; PAY dan POST tidak dicatat sama sekali.
LOGGED_ACTIONS = REVERSAL_ACTIONS + ("cancel",)


@frappe.whitelist()
def set_status_date(name, action, reason=None):
	"""Isi atau kosongkan tanggal status dari tombol di form, seperti ftr_paid/ftr_post di FoxPro.

	reason wajib untuk aksi pembatalan (unpay/uncancel/unpost), sama seperti Note
	di Authorize_ex, dan ikut tercatat di Activity Log.
	"""
	if action not in STATUS_ACTIONS:
		frappe.throw(_("Unknown action {0}").format(action))

	field, is_set = STATUS_ACTIONS[action]
	doc = frappe.get_doc("Temporary Receipt", name)
	doc.check_permission("submit")
	doc.flags.authorize_reason = reason
	doc.set(field, today() if is_set else None)
	doc.save()
	if action in LOGGED_ACTIONS:
		log_audit("Temporary Receipt", name, action.upper().replace("UN", "UN-"), reason)
	return doc.status


@frappe.whitelist()
def mark_printed(name):
	"""FoxPro cmdprint: cetak ulang hanya untuk pemegang hak 12.

	Tanggal cetak diisi dengan db_set supaya dokumen yang sudah submit tidak
	ikut tervalidasi ulang, jadi aksinya dicatat ke Activity Log.
	"""
	doc = frappe.get_doc("Temporary Receipt", name)
	doc.check_permission("print")

	if doc.printed_date and frappe.session.user != "Administrator":
		if ROLE_REVERSAL not in frappe.get_roles():
			frappe.throw(_("Can't Print: TR has been printed. Contact your manager!"))

	if not doc.printed_date:
		doc.db_set("printed_date", today(), update_modified=False)
	log_audit("Temporary Receipt", name, "PRINT")
	return doc.printed_date or today()


@frappe.whitelist()
def post_temporary_receipts(names, reason=None):
	"""POST beberapa TR sekaligus dengan satu nomor closing.

	Padanan tr_post.scx FoxPro, tanpa dokumen closing tersendiri: nomornya
	dicap ke tiap TR lewat closing_no. Jurnalnya tetap per TR (voucher-nya
	memang TR itu sendiri), isinya sama dengan satu jurnal gabungan.
	"""
	if isinstance(names, str):
		names = frappe.parse_json(names)
	if not names:
		frappe.throw(_("Select the TR to post"))

	closing_no = make_autoname("TRC-.YYYY.-")
	posted = []
	for name in names:
		doc = frappe.get_doc("Temporary Receipt", name)
		doc.check_permission("submit")
		if doc.posted_date:
			frappe.throw(_("TR {0} has been posted in closing {1}").format(name, doc.closing_no))
		doc.flags.authorize_reason = reason
		doc.closing_no = closing_no
		doc.posted_date = today()
		doc.save()
		log_audit("Temporary Receipt", name, "POST", closing_no)
		posted.append(name)

	return {"closing_no": closing_no, "posted": posted}


@frappe.whitelist()
def unpost_temporary_receipts(closing_no, reason):
	"""UN-POST satu closing utuh; hak 12 dicek per TR lewat check_reversal."""
	names = frappe.get_all(
		"Temporary Receipt", filters={"closing_no": closing_no, "docstatus": 1}, pluck="name"
	)
	if not names:
		frappe.throw(_("No posted TR found for closing {0}").format(closing_no))

	for name in names:
		doc = frappe.get_doc("Temporary Receipt", name)
		doc.check_permission("submit")
		doc.flags.authorize_reason = reason
		doc.posted_date = None
		doc.closing_no = None
		doc.save()
		log_audit("Temporary Receipt", name, "UN-POST", reason)

	return names


@frappe.whitelist()
def void_temporary_receipt(name, reason):
	"""FoxPro cmdvoid: butuh hak 1 dan alasan, lalu melepas baris SO lewat on_cancel."""
	doc = frappe.get_doc("Temporary Receipt", name)
	doc.check_permission("cancel")
	doc.flags.authorize_reason = reason
	doc.cancel()
	log_audit("Temporary Receipt", name, "VOID", reason)
	return doc.status
