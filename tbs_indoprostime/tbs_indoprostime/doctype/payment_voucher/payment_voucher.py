import frappe
from erpnext.accounts.general_ledger import make_gl_entries
from erpnext.controllers.accounts_controller import AccountsController
from frappe import _
from frappe.utils import flt, fmt_money, formatdate, getdate, today

from tbs_indoprostime.utils.audit_log import log_audit
from tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt import set_so_item
from tbs_indoprostime.tbs_indoprostime.utils.accounting import (
	base_amount,
	get_default_cost_center,
	get_default_expense_account,
	reverse_gl_entries,
	validate_account,
	validate_exchange_rate,
)


# Padanan hak menu FoxPro pventry.scx: cmdedit memakai hak 7 (ubah PV operator
# lain), cmdprint dan cmdPost memakai hak manager. Di sini keduanya jadi Role.
ROLE_MANAGER = "PV Manager"


def has_manager_right():
	"""Sama dengan pola TR: hanya Role penanda, System Manager tidak otomatis."""
	return frappe.session.user == "Administrator" or ROLE_MANAGER in frappe.get_roles()


class PaymentVoucher(AccountsController):
	"""Pertanggungjawaban Temporary Receipt. Biaya dibebankan, uang muka berkurang."""

	def validate(self):
		self.check_operator()
		if not self.items:
			frappe.throw(_("Use Get TR Items to add at least one TR item"))
		validate_exchange_rate(self, "exchange_rate")
		self.validate_supplier()
		used = set()
		tr_accounts = set()
		divisions = set()
		for row in self.items:
			if flt(row.cost) <= 0:
				frappe.throw(_("Row {0}: Cost must be greater than 0").format(row.idx))
			if row.tr_detail in used:
				frappe.throw(_("Row {0}: TR item is selected twice").format(row.idx))
			used.add(row.tr_detail)
			tr = self.set_tr_values(row)
			tr_accounts.add(tr.gl_tr)
			if tr.division:
				divisions.add(tr.division)
		self.total_amount = sum(flt(row.cost) for row in self.items)
		self.set_division(divisions)
		self.set_accounts(tr_accounts)

	def check_operator(self):
		"""FoxPro cmdedit: PV orang lain hanya boleh diubah pemegang hak 7."""
		if self.is_new() or self.owner == frappe.session.user:
			return
		if has_manager_right():
			return
		frappe.throw(_("You are not {0}").format(self.owner))

	def validate_supplier(self):
		"""Informasi saja, tidak masuk jurnal. Sama seperti vendcode di FoxPro."""
		if self.supplier and frappe.db.get_value("Supplier", self.supplier, "disabled"):
			frappe.throw(_("Supplier {0} is disabled").format(self.supplier))

	def set_division(self, divisions):
		"""Satu PV hanya untuk satu divisi, seperti file PV per divisi di FoxPro."""
		if len(divisions) > 1:
			frappe.throw(_("The selected TRs belong to different Divisions"))
		self.division = divisions.pop() if divisions else None

	def set_accounts(self, tr_accounts):
		"""The TR account comes from the receipts, the expense account from the item."""
		if len(tr_accounts) > 1:
			frappe.throw(_("The selected TRs use different GL TR accounts"))
		self.gl_tr = tr_accounts.pop() if tr_accounts else None
		validate_account(self, self.gl_tr, _("GL TR"))

		cost_centers = get_sales_order_cost_centers([row.sales_order for row in self.items])
		default_cost_center = get_default_cost_center(self.company)

		for row in self.items:
			if not row.expense_account and row.item_code:
				row.expense_account = get_item_expense_account(row.item_code, self.company)
			if not row.expense_account:
				frappe.throw(_("Row {0}: Expense Account is required").format(row.idx))
			validate_account(self, row.expense_account, _("Row {0}: Expense Account").format(row.idx))
			row.cost_center = (
				row.cost_center or cost_centers.get(row.sales_order) or default_cost_center
			)

	def set_tr_values(self, row):
		tr = frappe.db.get_value(
			"Temporary Receipt",
			row.temporary_receipt,
			[
				"docstatus",
				"company",
				"staff",
				"currency",
				"sales_order",
				"job_no",
				"gl_tr",
				"division",
				"paid_date",
				"cancel_date",
				"posted_date",
			],
			as_dict=True,
			for_update=True,
		)
		if not tr or tr.docstatus != 1 or not tr.paid_date or tr.cancel_date or tr.posted_date:
			frappe.throw(
				_("Row {0}: TR {1} must be paid and not cancelled or posted").format(
					row.idx, row.temporary_receipt
				)
			)
		if tr.staff != self.staff or tr.currency != self.currency or tr.company != self.company:
			frappe.throw(
				_("Row {0}: Company, Staff and Currency must match TR {1}").format(
					row.idx, row.temporary_receipt
				)
			)
		# Uang mukanya harus sudah keluar sebelum dipertanggungjawabkan
		if getdate(self.transaction_date) < getdate(tr.paid_date):
			frappe.throw(
				_("Row {0}: PV date should be later than the payment date of TR {1} ({2})").format(
					row.idx, row.temporary_receipt, formatdate(tr.paid_date)
				)
			)

		tr_item = frappe.db.get_value(
			"Temporary Receipt Item",
			{"name": row.tr_detail, "parent": row.temporary_receipt},
			["so_detail", "item_code", "description", "tr_cost"],
			as_dict=True,
			for_update=True,
		)
		if not tr_item:
			frappe.throw(_("Row {0}: Use Get TR Items to select the TR item").format(row.idx))
		# Satu item TR boleh dicicil beberapa PV, asal totalnya tidak melebihi biaya TR
		precision = row.precision("cost")
		remaining = flt(tr_item.pop("tr_cost")) - get_paid_cost(row.tr_detail, self.name)
		if flt(row.cost, precision) > flt(remaining, precision):
			frappe.throw(
				_("Row {0}: Cost exceeds the remaining TR amount {1}").format(
					row.idx, fmt_money(remaining, currency=self.currency)
				)
			)
		# Deskripsi boleh diubah user; nilai TR hanya dipakai kalau masih kosong, seperti FoxPro
		if row.description:
			tr_item.pop("description")
		row.update(tr_item)
		row.sales_order = tr.sales_order
		row.job_no = tr.job_no
		return tr

	def on_submit(self):
		self.update_linked_documents()
		# merge_entries=False: satu baris jurnal per baris PV, seperti FoxPro,
		# supaya job_no per baris tidak hilang saat baris digabung
		make_gl_entries(self.build_gl_entries(), merge_entries=False)

	def before_cancel(self):
		"""TR yang sudah ditutup mengunci PV-nya, kecuali PV ini sendiri penutupnya.

		close_tr() menutup TR begitu saldonya nol, jadi tanpa pengecualian ini
		setiap PV pelunas akan mengunci dirinya sendiri.
		"""
		for name in {row.temporary_receipt for row in self.items}:
			tr = frappe.db.get_value(
				"Temporary Receipt",
				name,
				["posted_date", "closed_by_pv"],
				as_dict=True,
				for_update=True,
			)
			if tr.posted_date and tr.closed_by_pv != self.name:
				frappe.throw(_("Cannot void PV: TR {0} has been posted").format(name))

	def on_cancel(self):
		super().on_cancel()
		self.ignore_linked_doctypes = ("Sales Order", "Temporary Receipt", "GL Entry")
		self.update_linked_documents()
		reverse_gl_entries(self)

	def build_gl_entries(self):
		"""Charge each expense account and reduce the advance held by the staff."""
		validate_exchange_rate(self, "exchange_rate")
		precision = self.precision("total_amount")
		remarks = _("PV {0} for {1}").format(self.name, self.staff_name or self.staff)
		# journal.job_no FoxPro: diisi per baris; baris kredit hanya kalau satu PV
		# memang cuma menyangkut satu job
		jobs = {row.job_no for row in self.items if row.job_no}
		entries = [
			self.get_gl_dict(
				{
					"posting_date": self.transaction_date,
					"account": row.expense_account,
					"debit": base_amount(self, row.cost, precision),
					"against": self.gl_tr,
					"cost_center": row.cost_center,
					"remarks": row.description or remarks,
					"project": None,
					"custom_job_no": row.job_no,
				}
			)
			for row in self.items
		]
		entries.append(
			self.get_gl_dict(
				{
					"posting_date": self.transaction_date,
					"account": self.gl_tr,
					"credit": base_amount(self, self.total_amount, precision),
					"against": self.staff,
					"cost_center": get_default_cost_center(self.company),
					"remarks": remarks,
					"custom_job_no": jobs.pop() if len(jobs) == 1 else None,
				}
			)
		)
		return entries

	def update_linked_documents(self):
		for row in self.items:
			update_tr_item(row.tr_detail)
		for name in {row.temporary_receipt for row in self.items}:
			update_tr_totals(name, self.name)


def get_item_expense_account(item_code, company):
	"""Akun biaya per baris, padanan sodtl.glcogs di FoxPro.

	FoxPro mundur ke _glcogs (akun biaya default) kalau glcogs barisnya kosong,
	jadi urutannya: Item Default -> Item Group -> default perusahaan.
	"""
	account = frappe.db.get_value(
		"Item Default", {"parent": item_code, "company": company}, "expense_account"
	)
	if not account:
		item_group = frappe.db.get_value("Item", item_code, "item_group")
		if item_group:
			account = frappe.db.get_value(
				"Item Default",
				{"parent": item_group, "parenttype": "Item Group", "company": company},
				"expense_account",
			)
	return account or get_default_expense_account(company)


def get_sales_order_cost_centers(names):
	names = [name for name in names if name]
	if not names:
		return {}
	rows = frappe.get_all(
		"Sales Order", filters={"name": ("in", names)}, fields=["name", "cost_center"]
	)
	return {row.name: row.cost_center for row in rows}


def get_paid_cost(tr_detail, exclude_pv=None):
	"""Biaya yang sudah dibebankan ke satu item TR oleh PV lain yang sudah submit."""
	filters = {"tr_detail": tr_detail, "docstatus": 1}
	if exclude_pv:
		filters["parent"] = ["!=", exclude_pv]
	rows = frappe.get_all("Payment Voucher Item", filters=filters, fields=["cost"])
	return sum(flt(d.cost) for d in rows)


def update_tr_item(tr_detail):
	"""Recalculate PV values of a TR item and its Sales Order Item from submitted PVs."""
	payments = frappe.get_all(
		"Payment Voucher Item",
		filters={"tr_detail": tr_detail, "docstatus": 1},
		fields=["parent", "cost"],
	)
	total = sum(flt(d.cost) for d in payments)
	# Untuk item yang dicicil beberapa PV, yang dicap adalah PV paling akhir
	# menurut tanggalnya -- bukan yang kebetulan terakhir disentuh
	pv = None
	if payments:
		pv = frappe.get_all(
			"Payment Voucher",
			filters={"name": ("in", [d.parent for d in payments])},
			fields=["name", "transaction_date", "exchange_rate"],
			order_by="transaction_date desc, creation desc",
			limit=1,
		)[0]
	pv_no = pv.name if pv else None

	frappe.db.set_value(
		"Temporary Receipt Item",
		tr_detail,
		{"pv_cost": total, "pv_no": pv_no, "pv_date": pv.transaction_date if pv else None},
	)

	tr_item = frappe.db.get_value(
		"Temporary Receipt Item", tr_detail, ["parent", "so_detail", "tr_cost"], as_dict=True
	)
	if tr_item.so_detail:
		# Tanpa PV, biaya dan kurs kembali ke nilai TR
		cost = total if pv else tr_item.tr_cost
		kurs = (
			pv.exchange_rate
			if pv
			else frappe.db.get_value("Temporary Receipt", tr_item.parent, "exchange_rate")
		)
		set_so_item(tr_item.so_detail, cost, {"custom_pv_no": pv_no, "custom_kurs": flt(kurs)})


def update_tr_totals(name, pv=None):
	rows = frappe.get_all(
		"Temporary Receipt Item", filters={"parent": name}, fields=["tr_cost", "pv_cost"]
	)
	# Dibulatkan dulu: sisa pecahan sekecil apa pun membuat `not balance` salah
	# dan TR yang sebenarnya lunas tidak pernah tertutup
	precision = frappe.get_precision("Temporary Receipt", "balance")
	total_pv = flt(sum(flt(d.pv_cost) for d in rows), precision)
	balance = flt(sum(flt(d.tr_cost) for d in rows) - total_pv, precision)
	frappe.db.set_value("Temporary Receipt", name, {"total_pv": total_pv, "balance": balance})

	if total_pv and not balance:
		close_tr(name, pv)
	elif pv:
		reopen_tr(name, pv)


def close_tr(name, pv=None):
	"""TR yang seluruh biayanya sudah dipertanggungjawabkan PV langsung ditutup.

	Tanggal tutupnya mengikuti tanggal PV penutupnya, supaya jurnal closing TR
	jatuh di periode yang sama dengan PV-nya -- bukan di hari penginputan.
	"""
	tr = frappe.get_doc("Temporary Receipt", name)
	if tr.docstatus != 1 or tr.posted_date or tr.cancel_date or not tr.paid_date:
		return
	tr.posted_date = (
		frappe.db.get_value("Payment Voucher", pv, "transaction_date") if pv else today()
	)
	tr.closed_by_pv = pv
	tr.save()
	if pv:
		log_audit(
			"Temporary Receipt",
			name,
			"POST",
			f"PV : {pv}",
			link_doctype="Payment Voucher",
			link_name=pv,
		)


def reopen_tr(name, pv):
	"""Kebalikan close_tr: PV penutupnya dibatalkan, TR dibuka lagi.

	Penutupannya aksi sistem, jadi pembukaannya juga -- tidak meminta hak
	UN-POST seperti tombol manual di form TR.
	"""
	tr = frappe.get_doc("Temporary Receipt", name)
	if tr.docstatus != 1 or not tr.posted_date or tr.closed_by_pv != pv:
		return
	tr.posted_date = None
	tr.closed_by_pv = None
	tr.flags.system_reversal = True
	tr.save()
	log_audit(
		"Temporary Receipt",
		name,
		"UN-POST",
		f"PV : {pv} cancelled",
		link_doctype="Payment Voucher",
		link_name=pv,
	)


@frappe.whitelist()
def get_gl_preview(name):
	"""Jurnal yang akan terbentuk saat PV disubmit, tanpa menulis ke GL."""
	doc = frappe.get_doc("Payment Voucher", name)
	doc.check_permission("read")
	return doc.build_gl_entries()


@frappe.whitelist()
def validate_print(name):
	"""FoxPro cmdprint: semua baris wajib punya SO, dan PV yang sudah POST
	hanya boleh dicetak manager."""
	doc = frappe.get_doc("Payment Voucher", name)
	doc.check_permission("print")

	if any(not row.sales_order for row in doc.items):
		frappe.throw(_("Can't print: invalid SO number."))
	if doc.docstatus == 1 and not has_manager_right():
		frappe.throw(
			_("Can't print Payment Voucher, it has been posted. Please, ask your manager.")
		)

	log_audit("Payment Voucher", name, "PRINT")


@frappe.whitelist()
def get_tr_items(staff, currency, company):
	frappe.has_permission("Payment Voucher", "write", throw=True)
	receipts = frappe.get_list(
		"Temporary Receipt",
		filters={
			"docstatus": 1,
			"company": company,
			"staff": staff,
			"currency": currency,
			"paid_date": ["is", "set"],
			"cancel_date": ["is", "not set"],
			"posted_date": ["is", "not set"],
		},
		fields=["name", "sales_order", "job_no"],
		limit_page_length=0,
	)
	if not receipts:
		return []

	sales_orders = {d.name: d.sales_order for d in receipts}
	job_nos = {d.name: d.job_no for d in receipts}
	rows = frappe.get_all(
		"Temporary Receipt Item",
		filters={"parent": ["in", list(sales_orders)]},
		fields=["name", "parent", "so_detail", "item_code", "description", "tr_cost", "pv_cost"],
		order_by="parent, idx",
	)
	# Item yang sudah dibayar sebagian masih bisa diambil sebesar sisanya
	rows = [d for d in rows if flt(d.tr_cost) - flt(d.pv_cost) > 0]
	if not rows:
		return []

	cost_centers = get_sales_order_cost_centers(list(sales_orders.values()))
	default_cost_center = get_default_cost_center(company)

	return [
		{
			"temporary_receipt": d.parent,
			"tr_detail": d.name,
			"sales_order": sales_orders[d.parent],
			"so_detail": d.so_detail,
			"item_code": d.item_code,
			"description": d.description,
			"job_no": job_nos[d.parent],
			"cost": flt(d.tr_cost) - flt(d.pv_cost),
			"expense_account": get_item_expense_account(d.item_code, company) if d.item_code else None,
			"cost_center": cost_centers.get(sales_orders[d.parent]) or default_cost_center,
		}
		for d in rows
	]
