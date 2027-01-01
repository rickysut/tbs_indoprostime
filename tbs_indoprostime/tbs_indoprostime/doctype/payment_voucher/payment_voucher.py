import frappe
from erpnext.controllers.accounts_controller import AccountsController
from frappe import _
from frappe.utils import flt, formatdate, getdate, today

from tbs_indoprostime.utils.audit_log import log_audit
from tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt import set_so_item
from tbs_indoprostime.tbs_indoprostime.utils.accounting import (
	base_amount,
	get_default_cost_center,
	get_default_expense_account,
	post_gl_entries,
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
			tr = self.set_tr_values(row)
			# FoxPro colItem.Valid: yang unik baris SO-nya, bukan baris TR. Satu uang
			# muka boleh dibelanjakan ke beberapa baris SO, jadi tr_detail memang
			# boleh berulang.
			if row.so_detail in used:
				frappe.throw(_("Row {0}: Sales Order item is selected twice").format(row.idx))
			used.add(row.so_detail)
			self.check_so_item_not_in_other_pv(row)
			tr_accounts.add(tr.gl_tr)
			if tr.division:
				divisions.add(tr.division)
		self.total_amount = sum(flt(row.cost) for row in self.items)
		self.set_division(divisions)
		self.set_accounts(tr_accounts)

	def check_so_item_not_in_other_pv(self, row):
		"""Padanan FoxPro: "<order> <item> exist in PV #<number>" -- satu baris SO
		hanya boleh dipertanggungjawabkan oleh satu PV, lintas voucher."""
		other = frappe.db.get_value(
			"Payment Voucher Item",
			{"so_detail": row.so_detail, "docstatus": ["<", 2], "parent": ["!=", self.name]},
			"parent",
		)
		if other:
			frappe.throw(
				_("Row {0}: {1} already exists in PV {2}").format(row.idx, row.item_code, other)
			)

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
			["so_detail", "description"],
			as_dict=True,
			for_update=True,
		)
		if not tr_item:
			frappe.throw(_("Row {0}: Use Get TR Items to select the TR item").format(row.idx))
		# Tidak ada plafon biaya: FoxPro colCost tidak punya Valid, dan so_post hanya
		# menjumlah (trdtl.pv_cost += pv.cost) tanpa membandingkan ke tr_cost. Staf
		# rutin menalangi lebih dulu, jadi PV memang boleh melebihi uang mukanya.
		row.sales_order = tr.sales_order
		row.job_no = tr.job_no
		if not row.so_detail:
			row.so_detail = tr_item.so_detail
		self.set_so_item_values(row)
		# Deskripsi boleh diubah user; nilai TR hanya dipakai kalau masih kosong, seperti FoxPro
		if not row.description:
			row.description = tr_item.description
		return tr

	def set_so_item_values(self, row):
		"""Baris SO yang dibebani boleh lain dari baris SO milik baris TR-nya.

		Padanan FoxPro colItem.Valid: itemnya harus milik SO yang sama dan
		`sodtl.ntr` kosong atau sama dengan TR ini -- jadi satu uang muka bisa
		dibelanjakan ke beberapa pos biaya, termasuk baris SO yang tidak punya TR.
		"""
		# Itemnya yang jadi acuan, seperti colItem di FoxPro: kalau user mengganti
		# item, baris SO-nya ikut pindah. item_code unik per SO (dijaga
		# validate_duplicate_item_code), jadi pasangannya tidak ambigu.
		key = (
			{"parent": row.sales_order, "item_code": row.item_code}
			if row.item_code
			else {"name": row.so_detail, "parent": row.sales_order}
		)
		so_item = frappe.db.get_value(
			"Sales Order Item", key, ["name", "item_code", "custom_ntr"], as_dict=True, for_update=True
		)
		if not so_item:
			frappe.throw(
				_("Row {0}: Select an item of Sales Order {1}").format(row.idx, row.sales_order)
			)
		if so_item.custom_ntr and so_item.custom_ntr != row.temporary_receipt:
			frappe.throw(
				_("Row {0}: Item {1} belongs to TR {2}").format(
					row.idx, so_item.item_code, so_item.custom_ntr
				)
			)
		row.so_detail = so_item.name
		row.item_code = so_item.item_code

	def on_submit(self):
		self.update_linked_documents()
		# merge_entries=False: satu baris jurnal per baris PV, seperti FoxPro,
		# supaya job_no per baris tidak hilang saat baris digabung
		post_gl_entries(self, self.build_gl_entries(), merge_entries=False)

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
		# FoxPro so_post memisahkan dua tulisan balik: trdtl dikunci ke baris TR
		# (left(ntr,6)+nu), sedangkan sodtl dikunci ke pv.order + pv.itemcode.
		for tr_detail in {row.tr_detail for row in self.items}:
			update_tr_item(tr_detail)
		for so_detail in {row.so_detail for row in self.items if row.so_detail}:
			update_so_item(so_detail)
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


def get_latest_pv(payments):
	"""Untuk yang dicicil beberapa PV, yang dicap adalah PV paling akhir menurut
	tanggalnya -- bukan yang kebetulan terakhir disentuh."""
	if not payments:
		return None
	return frappe.get_all(
		"Payment Voucher",
		filters={"name": ("in", [d.parent for d in payments])},
		fields=["name", "transaction_date", "exchange_rate"],
		order_by="transaction_date desc, creation desc",
		limit=1,
	)[0]


def update_tr_item(tr_detail):
	"""Nilai PV pada satu baris TR, dihitung ulang dari PV yang sudah submit.

	Padanan so_post langkah 1: dikunci ke baris TR, akumulatif.
	"""
	payments = frappe.get_all(
		"Payment Voucher Item",
		filters={"tr_detail": tr_detail, "docstatus": 1},
		fields=["parent", "cost"],
	)
	pv = get_latest_pv(payments)
	frappe.db.set_value(
		"Temporary Receipt Item",
		tr_detail,
		{
			"pv_cost": sum(flt(d.cost) for d in payments),
			"pv_no": pv.name if pv else None,
			"pv_date": pv.transaction_date if pv else None,
		},
	)


def update_so_item(so_detail):
	"""Biaya pada satu baris Sales Order, dihitung ulang dari PV yang sudah submit.

	Padanan so_post langkah 3: dikunci ke `pv.order + pv.itemcode`, jadi baris SO
	yang dibebani bisa berbeda dari baris SO milik baris TR-nya. Tanpa PV, nilainya
	kembali ke baris TR yang mencap baris SO ini; kalau tidak ada TR sama sekali,
	biayanya memang nol.
	"""
	payments = frappe.get_all(
		"Payment Voucher Item",
		filters={"so_detail": so_detail, "docstatus": 1},
		fields=["parent", "cost"],
	)
	pv = get_latest_pv(payments)
	if pv:
		set_so_item(
			so_detail,
			sum(flt(d.cost) for d in payments),
			{"custom_pv_no": pv.name, "custom_kurs": flt(pv.exchange_rate)},
		)
		return

	tr_item = frappe.db.get_value(
		"Temporary Receipt Item", {"so_detail": so_detail}, ["parent", "tr_cost"], as_dict=True
	)
	kurs = (
		frappe.db.get_value("Temporary Receipt", tr_item.parent, "exchange_rate") if tr_item else 1
	)
	set_so_item(
		so_detail,
		tr_item.tr_cost if tr_item else 0,
		{"custom_pv_no": None, "custom_kurs": flt(kurs)},
	)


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

	# Tanpa plafon biaya, PV boleh melebihi uang muka dan saldonya jadi negatif.
	# Jurnal penutup TR sudah menangani selisih negatif (debit/kredit dibalik),
	# jadi penutupan otomatis ikut saldo <= 0, bukan tepat nol.
	if total_pv and balance <= 0:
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
	# FoxPro colNtr tidak menyaring baris TR berdasarkan sisa: tanpa plafon biaya,
	# baris yang sudah terpakai pun masih boleh dibebani lagi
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
			"cost": (flt(d.tr_cost) - flt(d.pv_cost)) or flt(d.tr_cost),
			"expense_account": get_item_expense_account(d.item_code, company) if d.item_code else None,
			"cost_center": cost_centers.get(sales_orders[d.parent]) or default_cost_center,
		}
		for d in rows
	]


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def pv_item_query(doctype, txt, searchfield, start, page_len, filters):
	"""Item yang boleh dibebani satu baris PV.

	Padanan FoxPro colItem.Valid: item milik SO baris itu, dan `sodtl.ntr` kosong
	atau sama dengan TR baris itu.
	"""
	frappe.has_permission("Payment Voucher", "write", throw=True)
	return frappe.db.sql(
		"""
		select item_code, description
		from `tabSales Order Item`
		where parent = %(sales_order)s
			and (ifnull(custom_ntr, '') = '' or custom_ntr = %(temporary_receipt)s)
			and (item_code like %(txt)s or description like %(txt)s)
		order by idx
		limit %(start)s, %(page_len)s
		""",
		{
			"sales_order": filters.get("sales_order"),
			"temporary_receipt": filters.get("temporary_receipt"),
			"txt": f"%{txt}%",
			"start": start,
			"page_len": page_len,
		},
	)
