# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

import frappe
import json
from frappe import _
from frappe.utils import flt, cint
from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

from tbs_indoprostime.tbs_indoprostime.utils.accounting import get_asset_cost_items
from tbs_indoprostime.utils.audit_log import log_audit


# An SO row is locked once it is referenced by any of these downstream documents
LOCKED_BY_FIELDS = (
	"custom_customer_invoice",
	"custom_purchase_invoice",
	"custom_ntr",
	"custom_pv_no",
)

# Field -> document label, for the VOID rejection message (FoxPro TmbVoid)
VOID_BLOCKING_FIELDS = (
	("custom_customer_invoice", "Customer Invoice"),
	("custom_purchase_invoice", "Vendor Invoice"),
	("custom_ntr", "TR"),
	("custom_pv_no", "PV"),
)

# Documents that hold a Sales Order Item row name but only stamp the fields
# above when they are submitted, so their drafts must be looked up separately.
# TR is not listed: it stamps custom_ntr already on save (on_update), and a PV
# always comes from a TR, so custom_ntr covers both.
SO_ITEM_REFERENCES = (
	("Sales Invoice Item", "so_detail", "Customer Invoice"),
	("Purchase Invoice Item", "custom_so_detail", "Vendor Invoice"),
)


class CustomSalesOrder(SalesOrder):
	"""Custom Sales Order controller for TBS Indoprostime app."""

	def autoname(self):
		from frappe.model.naming import make_autoname

		if not self.custom_division:
			frappe.throw(_("Division is required for Sales Order naming"))

		division_code = frappe.db.get_value("Division", self.custom_division, "division_code")
		if not division_code:
			frappe.throw(_("Division Code is missing in Division master"))

		# One counter per division per month, mirroring FoxPro NUMBERS.DBF
		# ("AI NUMBER" etc.) which holds YYYYMM###. The name doubles as the
		# Job No: division + number.
		self.name = make_autoname(f"{division_code}-.YYYY.MM.###")


	def set_title(self):
		# FoxPro m_sono: DEPT + DIVISI + CUSTCODE + '-' + ORDER
		order_no = self.name.rsplit("-", 1)[-1] if self.name else ""
		self.title = f"{self.custom_division or ''}{self.customer or ''}-{order_no}"
		# po_no is this app's Job No, generated on every save. Names created by the
		# current scheme already are division + number, so po_no comes out equal to
		# the name; older names (shared counter, no division prefix) still get the
		# division put back. Console Entry and Temporary Receipt look the SO up by po_no.
		self.po_no = f"{self.custom_division or ''}-{order_no}"

	# def before_validate(self):
	# 	self.ensure_items()

	# def ensure_items(self):
	# 	"""Ensure at least 1 item exists in items table."""
	# 	if not self.items:
	# 		if not self.custom_division:
	# 			frappe.throw(_("Division is required to auto-add default item."))

	# 		item_code = f"{self.custom_division}000"
	# 		item_doc = frappe.db.get_value("Item", item_code, ["item_name", "stock_uom"], as_dict=True)

	# 		if item_doc:
	# 			self.append("items", {
	# 				"item_code": item_code,
	# 				"item_name": item_doc.item_name or item_code,
	# 				"uom": item_doc.stock_uom or "Unit",
	# 				"qty": 1,
	# 				"rate": 0,
	# 				"amount": 0,
	# 			})

	def update_rate(self):
		if self.custom_division == "AC":
			self._update_rate_ac()
		elif self.custom_division == "SC":
			self._update_rate_sc()
		elif self.custom_division == "SI":
			self._update_rate_si()

	def _update_rate_ac(self):
		if not self.customer:
			return

		settings_name = frappe.db.get_value(
			"Air Freight", {"customer": self.customer}, "name"
		)
		if not settings_name:
			return

		settings = frappe.get_doc("Air Freight", settings_name)
		weight = flt(self.custom_chgbl_weight)
		if weight <= 0:
			return

		conversion_rate = flt(self.custom_kurs) or flt(self.conversion_rate) or 1

		# Handling
		if flt(settings.handling_min_price) > 0:
			handling_min_kg = flt(settings.handling_min_kg)
			handling_min_price = flt(settings.handling_min_price)
			handling_greater_price = flt(settings.handling_greater_price)

			if weight <= handling_min_kg:
				amount = handling_min_price
			else:
				amount = (weight - handling_min_kg) * handling_greater_price + handling_min_price

			description = (
				"HANDLING"
				if weight <= handling_min_kg
				else f"HANDLING ({weight:,.0f}-{handling_min_kg:,.0f}) x {handling_greater_price:,.0f} + {handling_min_price:,.0f}"
			)
			self._upsert_rate_item(settings.handling_item, description, 1, amount)

		# Trucking (menggunakan harga Box)
		if flt(settings.box_min_price) > 0:
			truck_min_kg = flt(settings.box_min_kg)
			truck_min_price = flt(settings.box_min_price)
			truck_greater_price = flt(settings.box_greater_price)

			if weight <= truck_min_kg:
				amount = truck_min_price
			else:
				amount = (weight - truck_min_kg) * truck_greater_price + truck_min_price

			description = (
				"TRUCKING"
				if weight <= truck_min_kg
				else f"TRUCKING ({weight:,.0f}-{truck_min_kg:,.0f}) x {truck_greater_price:,.0f} + {truck_min_price:,.0f}"
			)
			self._upsert_rate_item(settings.trucking_item, description, 1, amount)

		# Agency Fee (USD -> IDR)
		if flt(settings.agency_fee) > 0:
			amount_usd = flt(settings.agency_fee)
			amount_idr = amount_usd * conversion_rate
			description = f"AGENCY FEE (USD {amount_usd:,.2f} x {conversion_rate:,.2f})"
			self._upsert_rate_item(settings.agency_item, description, 1, amount_idr)

		# Document Fee
		if flt(settings.document_fee) > 0:
			self._upsert_rate_item(settings.document_item, "DOCUMENT FEE", 1, flt(settings.document_fee))

		# Admin Fee
		if flt(settings.admin_fee) > 0:
			self._upsert_rate_item(settings.admin_item, "ADM FEE", 1, flt(settings.admin_fee))

		# Manifest Fee
		if flt(settings.manifest_fee) > 0:
			self._upsert_rate_item(settings.manifest_item, "MANIFEST FEE", 1, flt(settings.manifest_fee))

	def _update_rate_sc(self):
		if not self.customer:
			return

		settings_name = frappe.db.get_value(
			"Sea Freight", {"customer": self.customer}, "name"
		)
		if not settings_name:
			return

		settings = frappe.get_doc("Sea Freight", settings_name)

		fcl_40 = flt(self.custom_fcl_40_ft20_ft)
		fcl_20 = flt(self.custom_fcl_40_ft20_ft_2)
		lcl_cbm = flt(self.custom_fcllcl_vol)

		# Custom Clearance
		if lcl_cbm > 0:
			threshold = flt(settings.clearance_min_cbm)
			base = flt(settings.clearance_min_cbm_price)
			per_cbm = flt(settings.clearance_greater_price)

			if lcl_cbm <= threshold:
				amount = base
			else:
				amount = (lcl_cbm - threshold) * per_cbm + base

			description = (
				"CUSTOM CLEARANCE LCL"
				if lcl_cbm <= threshold
				else f"CUSTOM CLEARANCE LCL ({lcl_cbm:,.0f}-{threshold:,.0f}) x {per_cbm:,.0f} + {base:,.0f}"
			)
			self._upsert_rate_item(settings.clearance_item, description, 1, amount)
		elif fcl_20 or fcl_40:
			amount = 0
			if fcl_20:
				amount += flt(settings.clearance_fcl_20) + max(fcl_20 - 1, 0) * flt(settings.clearance_add_container)
			if fcl_40:
				amount += flt(settings.clearance_fcl_40) + max(fcl_40 - 1, 0) * flt(settings.clearance_add_container)

			self._upsert_rate_item(settings.clearance_item, "CUSTOM CLEARANCE FCL", 1, amount)

		# Trucking
		if lcl_cbm > 0:
			if lcl_cbm > 10:
				threshold = flt(settings.fuso_min_cbm)
				base = flt(settings.fuso_min_price)
				per_cbm = flt(settings.fuso_greater_price)
				tier_label = "FUSO"
			else:
				threshold = flt(settings.box_min_cbm)
				base = flt(settings.box_min_price)
				per_cbm = flt(settings.box_greater_price)
				tier_label = "BOX"

			if lcl_cbm <= threshold:
				amount = base
			else:
				amount = (lcl_cbm - threshold) * per_cbm + base

			description = (
				f"TRUCKING LCL {tier_label}"
				if lcl_cbm <= threshold
				else f"TRUCKING LCL {tier_label} ({lcl_cbm:,.0f}-{threshold:,.0f}) x {per_cbm:,.0f} + {base:,.0f}"
			)
			self._upsert_rate_item(settings.trucking_item, description, 1, amount)
		elif fcl_20 or fcl_40:
			amount = fcl_20 * flt(settings.trucking_fcl_20) + fcl_40 * flt(settings.trucking_fcl_40)
			self._upsert_rate_item(settings.trucking_item, "TRUCKING FCL", 1, amount)

		# Admin Fee
		if flt(settings.admin_fee) > 0:
			self._upsert_rate_item(settings.admin_item, "ADM FEE", 1, flt(settings.admin_fee))

		# PIB EDI
		if flt(settings.pib_edi_fee) > 0:
			self._upsert_rate_item(settings.pib_edi_item, "PIB EDI", 1, flt(settings.pib_edi_fee))

		# Agency Fee
		if flt(settings.agency_fee) > 0:
			self._upsert_rate_item(settings.agency_item, "Agency Fee", 1, flt(settings.agency_fee))

	def _update_rate_si(self):
		if not self.customer:
			return

		settings_name = frappe.db.get_value(
			"Sea Import Freight",
			{"customer": self.customer, "origin": self.custom_origin},
			"name",
		)
		if not settings_name:
			return

		settings = frappe.get_doc("Sea Import Freight", settings_name)

		fcl_40 = flt(self.custom_fcl_40_ft20_ft)
		fcl_20 = flt(self.custom_fcl_40_ft20_ft_2)
		lcl_cbm = flt(self.custom_fcllcl_vol)
		conversion_rate = flt(self.custom_kurs) or flt(self.conversion_rate) or 1

		def upsert_si_charge(label, lcl_threshold_field, lcl_rate_field, fcl20_field, fcl40_field, item_field):
			if lcl_cbm > 0:
				threshold = flt(getattr(settings, lcl_threshold_field))
				rate = flt(getattr(settings, lcl_rate_field))
				if threshold and lcl_cbm < threshold:
					amount = rate
					display_cbm = threshold
				else:
					amount = lcl_cbm * rate
					display_cbm = lcl_cbm
				description = f"{label} (USD {rate:,.2f} x {display_cbm:,.3f} CBM)"
			elif fcl_20 or fcl_40:
				amount = fcl_20 * flt(getattr(settings, fcl20_field)) + fcl_40 * flt(getattr(settings, fcl40_field))
				description = (
					f"{label} "
					f"(USD {flt(getattr(settings, fcl20_field)):,.2f} x {fcl_20} x20', "
					f"USD {flt(getattr(settings, fcl40_field)):,.2f} x {fcl_40} x40')"
				)
			else:
				return

			if amount:
				self._upsert_rate_item(getattr(settings, item_field), description, 1, amount * conversion_rate)

		upsert_si_charge(
			"OCEAN FREIGHT",
			"of_lcl01", "of_lcl", "of_fcl20", "of_fcl40", "ocean_freight_item"
		)
		upsert_si_charge(
			"CFS/THC",
			"cfs_lcl01", "cfs_lcl", "cfs_fcl20", "cfs_fcl40", "cfs_thc_item"
		)
		upsert_si_charge(
			"LSS",
			"lss_lcl01", "lss_lcl", "lss_fcl20", "lss_fcl40", "lss_item"
		)
		upsert_si_charge(
			"EBS",
			"ebs_lcl01", "ebs_lcl", "ebs_fcl20", "ebs_fcl40", "ebs_item"
		)
		upsert_si_charge(
			"RATE RESTORATION",
			"rr_lcl01", "rr_lcl", "rr_fcl20", "rr_fcl40", "rate_item"
		)

		# Other Charges (flat for LCL, per-container for FCL)
		if lcl_cbm > 0:
			amount = flt(settings.oc_lcl)
			description = "OTHER CHARGES"
		elif fcl_20 or fcl_40:
			amount = fcl_20 * flt(settings.oc_fcl20) + fcl_40 * flt(settings.oc_fcl40)
			description = (
				"OTHER CHARGES "
				f"(USD {flt(settings.oc_fcl20):,.2f} x {fcl_20} x20', "
				f"USD {flt(settings.oc_fcl40):,.2f} x {fcl_40} x40')"
			)
		else:
			amount = 0
			return

		if amount:
			self._upsert_rate_item(settings.other_charges_item, description, 1, amount * conversion_rate)

	def _upsert_rate_item(self, item_code, description, qty, amount):
		if not item_code:
			return

		for row in self.items:
			if row.item_code != item_code:
				continue

			# Rows already used by SI/PI/TR/PV must not be overwritten.
			# _check_locked_items() runs before update_rate(), so mutations made
			# here would never be caught by it.
			if any(row.get(f) for f in LOCKED_BY_FIELDS):
				return

			row.qty = qty
			row.rate = amount
			row.amount = qty * amount
			row.description = description
			if not row.conversion_factor:
				row.conversion_factor = 1
			if not row.price_list_rate:
				row.price_list_rate = amount
			# custom_cost is deliberately left alone: cost comes from TR/PV/Vendor
			# Invoice, not from the selling tariff (FoxPro append_item: cost = 0).
			return

		item = frappe.db.get_value(
			"Item",
			item_code,
			["item_name", "stock_uom", "custom_taxable", "custom_reimbust"],
			as_dict=True,
		)
		if not item:
			return

		self.append("items", {
			"item_code": item_code,
			"item_name": item.item_name,
			"description": description,
			"qty": qty,
			"rate": amount,
			"amount": qty * amount,
			"price_list_rate": amount,
			"custom_cost": 0,
			"custom_total_cost": 0,
			# _update_rate_* already multiplies the tariff by the rate, so this is IDR
			"custom_valas": "IDR",
			"custom_kurs": 1,
			"custom_kurs_jual": 1,
			# snapshot from the Item master, same as a row added through the grid
			"custom_taxable": cint(item.custom_taxable),
			"custom_reimbust": cint(item.custom_reimbust),
			"uom": item.stock_uom,
			"stock_uom": item.stock_uom,
			"conversion_factor": 1,
		})

	def _check_locked_items(self):
		if self.is_new():
			return
		old_doc = self.get_doc_before_save() or frappe.get_doc(self.doctype, self.name)
		if not old_doc:
			return
		old_items = {row.name: row for row in old_doc.items}
		if not old_items:
			return

		new_names = {row.name for row in self.items if row.name}
		tr_fields = ("item_code", "qty", "custom_cost", "description", "custom_ntr", "custom_pv_no")
		new_rows = {row.name: row for row in self.items if row.name}
		for old_row in old_doc.items:
			if not (old_row.get("custom_ntr") or old_row.get("custom_pv_no")):
				continue
			row = new_rows.get(old_row.name)
			if not row or any((row.get(f) or "") != (old_row.get(f) or "") for f in tr_fields):
				frappe.throw(
					_("Row {0}: Cannot edit or delete item because it is used in TR/PV.").format(old_row.idx),
					title=_("Locked Item"),
				)

		for old_row in old_doc.items:
			if (old_row.custom_purchase_invoice or old_row.custom_customer_invoice) and old_row.name not in new_names:
				frappe.throw(
					_("Row {0}: Cannot delete item because it is already invoiced.").format(old_row.idx),
					title=_("Locked Item"),
				)

		pi_fields = {"item_code", "qty", "custom_cost", "description"}
		si_fields = {"item_code", "description", "qty", "uom", "rate", "custom_cost"}

		for row in self.items:
			if not row.name or row.name not in old_items:
				continue
			old_row = old_items[row.name]
			if old_row.custom_customer_invoice:
				changed = [f for f in si_fields if row.get(f) != old_row.get(f)]
				if changed:
					frappe.throw(
						_("Row {0}: Cannot edit {1} because Sales Invoice exists.").format(
							row.idx, ", ".join(changed)
						),
						title=_("Locked Item"),
					)
			elif old_row.custom_purchase_invoice:
				changed = [f for f in pi_fields if row.get(f) != old_row.get(f)]
				if changed:
					frappe.throw(
						_("Row {0}: Cannot edit {1} because Vendor Invoice exists.").format(
							row.idx, ", ".join(changed)
						),
						title=_("Locked Item"),
					)

	def before_save(self):
		self.set_title()
		if self.get("items") and self.get("payment_schedule"):
			self.payment_schedule = []

	def _check_open_so_limit(self):
		"""Block a new SO once this division and branch are over the open-SO cap."""
		if not self.is_new() or not self.custom_division or not self.custom_branch:
			return

		message = open_so_limit_message(self.custom_division, self.custom_branch)
		if message:
			frappe.throw(message, title=_("Open SO Limit"))

	def validate_currency(self):
		"""Tidak memeriksa valas akun piutang pelanggan.

		Sales Order di app ini selalu bervalas perusahaan: valas disimpan per baris
		(`custom_valas`), bukan di header. Pemeriksaan bawaan membandingkan valas
		header dengan akun piutang pelanggan, dan `party.py get_party_account`
		mengambil akun itu dari jurnal yang sudah ada. Jadi begitu seorang pelanggan
		pernah ditagih USD, seluruh Sales Order-nya ikut tertolak -- 1.055 invoice
		USD di data 2025+.

		Aman dilewati: Sales Order tidak membuat GL Entry. Komentar ERPNext di
		`accounts_controller.validate_currency` sendiri menyebut akun GL memang
		belum ada di level Sales Order. Sales Invoice dan Purchase Invoice tetap
		memakai pemeriksaan bawaan.
		"""
		return

	def validate(self):
		self._check_open_so_limit()
		self._check_locked_items()
		self.update_rate()
		self.validate_duplicate_item_code()
		self.warn_duplicate_house_bill()
		if not self.get("items"):
			self.grand_total = self.grand_total or 0
			self.rounded_total = self.rounded_total or 0
			self.base_grand_total = self.base_grand_total or 0
		# Overwrite sebelum parent validate berjalan
		if self.custom_kurs and self.custom_kurs > 0:
			self.conversion_rate = self.custom_kurs
		super().validate()

	def set_payment_schedule(self):
		if not self.get("items"):
			return
		super().set_payment_schedule()

	def set_total_in_words(self):
		if not self.get("items"):
			self.in_words = ""
			self.base_in_words = ""
			return
		super().set_total_in_words()


	def validate_duplicate_item_code(self):
		"""An item may appear only once per SO, mirroring FoxPro getsoitem.prg.

		The built-in ERPNext check (validate_for_duplicate_items) keys on
		[item_code, description] for non-stock items. Every Item here is
		non-stock and descriptions are often generated differently per row, so
		duplicates slip through.
		"""
		seen = {}
		for row in self.items:
			if not row.item_code:
				continue
			first = seen.get(row.item_code)
			if first:
				frappe.throw(
					_("Item {0} is already on row {1}; it cannot appear twice in one SO.").format(
						frappe.bold(row.item_code), first
					),
					title=_("Duplicate Item"),
				)
			seen[row.item_code] = row.idx

	def warn_duplicate_house_bill(self):
		"""Warn when the HAWB/HBL is already used by another SO in the same division.

		A warning only, never a block, same as FoxPro m_hawb.Valid.
		MAWB/MBL is deliberately not checked: one master legitimately covers
		many house bills.

		Dicek hanya saat nomornya baru diisi/diubah (FoxPro m_hawb.Valid jalan
		saat field berubah), supaya edit lain -- misalnya update cost -- tidak
		memunculkan peringatan yang sama berulang kali.
		"""
		before = self.get_doc_before_save()
		for fieldname, label in (("custom_hawb", "HAWB"), ("custom_hbl", "HBL")):
			value = (self.get(fieldname) or "").strip()
			if not value:
				continue
			if before and (before.get(fieldname) or "").strip() == value:
				continue

			other = frappe.db.get_value(
				"Sales Order",
				{
					"name": ["!=", self.name or ""],
					fieldname: value,
					"custom_division": self.custom_division,
					"docstatus": ["<", 2],
				},
				"name",
			)
			if other:
				frappe.msgprint(
					_("{0} {1} is already used on SO {2}.").format(label, frappe.bold(value), other),
					title=_("Duplicate Number"),
					indicator="orange",
				)

	def before_submit(self):
		if not self.get("items"):
			frappe.throw(_("Cost required before submit!"))
		self.validate_post_conditions()
		self.remove_empty_items()

	def remove_empty_items(self):
		"""Drop rows that carry no value at POST time.

		FoxPro faiordentry.scx -> TmbPost.Click, after update_detail:
		    if empty(amount) and empty(cost) and empty(invoice + pv + vinvoice)
		       delete

		custom_ntr is kept in the guard as well, unlike FoxPro: an SO row
		referenced by a TR must survive, otherwise the TR points at a row that
		no longer exists (see _check_locked_items, which locks those rows).

		Removed rows have amount = 0 and cost = 0, so no total needs recomputing.
		"""
		kept = [
			d
			for d in self.items
			if flt(d.amount)
			or flt(d.custom_cost)
			or d.custom_customer_invoice
			or d.custom_pv_no
			or d.custom_purchase_invoice
			or d.custom_ntr
		]
		if len(kept) == len(self.items):
			return

		self.items = kept
		for idx, row in enumerate(self.items, start=1):
			row.idx = idx

	def validate_void_allowed(self):
		"""VOID conditions as in FoxPro faiordentry.scx -> TmbVoid.Click.

		VOID only applies to a draft SO. A submitted SO is already POSTed, and
		POST requires every row to carry an invoice/TR/PV, so no submitted SO
		could ever pass this check.

		Rows are kept, unlike FoxPro: TR/PV/Vendor Invoice/Customer Invoice
		reference an SO row by its row name, and every SO picker already filters
		custom_voided out.
		"""
		if self.docstatus != 0:
			frappe.throw(
				_("Only a draft Sales Order can be voided."),
				title=_("Void Rejected"),
			)
		if self.custom_voided:
			frappe.throw(_("This Sales Order is already voided."), title=_("Void Rejected"))

		# idx -> which document holds the row
		blocked = {}
		for row in self.items:
			for fieldname, label in VOID_BLOCKING_FIELDS:
				value = row.get(fieldname)
				if value:
					blocked[row.idx] = f"{label} {value}"
					break

		idx_by_name = {row.name: row.idx for row in self.items if row.name}
		if idx_by_name:
			for doctype, fieldname, label in SO_ITEM_REFERENCES:
				refs = frappe.get_all(
					doctype,
					filters={fieldname: ["in", list(idx_by_name)], "docstatus": ["<", 2]},
					fields=[fieldname, "parent"],
				)
				for ref in refs:
					blocked.setdefault(idx_by_name[ref.get(fieldname)], f"{label} {ref.parent}")

		if blocked:
			frappe.throw(
				_("Can't Void: Invoice/PV/IP exists. {0}").format(
					"; ".join(
						_("row {0}: {1}").format(idx, blocked[idx]) for idx in sorted(blocked)
					)
				),
				title=_("Void Rejected"),
			)

	def void(self):
		"""Stamp this draft SO as voided; it stops counting as an open SO."""
		self.validate_void_allowed()
		self.db_set("custom_voided", frappe.utils.now(), update_modified=False)
		self.add_comment("Info", _("Voided"))
		log_audit(self.doctype, self.name, "VOID")

	def validate_unpost_allowed(self):
		"""UNPOST hanya untuk SO yang sudah POST, dan hanya oleh pemegang hak Cancel.

		Haknya menumpang permission Cancel, bukan role khusus: UNPOST membatalkan
		hasil submit, jadi siapa pun yang boleh Cancel boleh UNPOST.
		"""
		if self.docstatus != 1:
			frappe.throw(
				_("Only a posted Sales Order can be unposted."),
				title=_("Unpost Rejected"),
			)
		self.check_permission("cancel")

	def unpost(self, reason):
		"""Buka kembali SO yang sudah POST menjadi draft, seperti FoxPro Unpost SO.

		Cancel + Amend tidak dipakai: Amend membuat dokumen baru sehingga nama SO,
		po_no (Job No), dan nama baris Sales Order Item ikut berubah, padahal
		Customer Invoice / Vendor Invoice / TR / PV menyimpan nama baris itu.
		Jadi docstatus dibalik 1 -> 0 pada dokumen yang sama.

		Baris item tetap terkunci oleh _check_locked_items(); yang terbuka untuk
		diperbaiki adalah field header.
		"""
		self.validate_unpost_allowed()

		reason = (reason or "").strip()
		if not reason:
			frappe.throw(_("A reason is required to Unpost."), title=_("Unpost Rejected"))

		self.db_set({"docstatus": 0, "custom_posted": None}, update_modified=False)
		self.reset_children_docstatus()
		self.set_status(update=True, status="Draft")

		# Keduanya menghitung ulang dari SO yang docstatus-nya 1, jadi cukup
		# dipanggil lagi setelah flip. update_reserved_qty praktis no-op karena
		# semua Item di app ini non-stock, tetap dipanggil agar konsisten dengan
		# on_submit.
		self.update_reserved_qty()
		self.update_project()
		self.reset_workflow_state()

		# Comment menyimpan sendiri siapa (owner) dan kapan (creation), dan satu
		# baris per UNPOST, jadi riwayat UNPOST berulang tetap lengkap.
		self.add_comment("Info", _("Unposted: {0}").format(reason))
		log_audit(self.doctype, self.name, "UN-POST", reason)

	def reset_children_docstatus(self):
		"""Ikutkan baris anak saat docstatus induk diturunkan ke 0.

		Frappe menyamakan docstatus anak dengan induknya hanya lewat set_docstatus()
		saat save (document.py), dan db_set melewatinya. Tanpa ini baris Sales Order
		Item dkk tetap docstatus 1 di atas induk yang sudah draft, sampai dokumennya
		disimpan lagi.
		"""
		for df in self.meta.get_table_fields():
			frappe.db.set_value(
				df.options,
				{"parent": self.name, "parenttype": self.doctype},
				"docstatus",
				0,
				update_modified=False,
			)

	def reset_workflow_state(self):
		"""Kembalikan workflow_state ke state draft kalau Sales Order punya Workflow aktif.

		Tanpa ini workflow_state tertinggal di state submitted ("To Bill") padahal
		docstatus sudah 0, sehingga transisi berikutnya tidak cocok.
		"""
		from frappe.model.workflow import get_workflow_name

		workflow_name = get_workflow_name(self.doctype)
		if not workflow_name:
			return

		workflow = frappe.get_doc("Workflow", workflow_name)
		draft_state = next((s.state for s in workflow.states if cint(s.doc_status) == 0), None)
		if draft_state:
			self.db_set(workflow.workflow_state_field, draft_state, update_modified=False)

	def validate_post_conditions(self):
		"""POST conditions as in FoxPro faiordentry.scx -> TmbPost.Click.

		Conditions 1 (not voided) and 2 (not yet posted) are already covered by
		custom_voided and docstatus; the rest are checked here.
		"""
		if self.custom_voided:
			frappe.throw(_("Cannot Post: this SO has been voided."), title=_("Post Rejected"))

		def rows_label(rows):
			return ", ".join(str(r.idx) for r in rows)

		# 3. every row carrying a selling amount must already be on a Customer Invoice
		rows = [d for d in self.items if flt(d.amount) and not d.custom_customer_invoice]
		if rows:
			frappe.throw(
				_("Cannot Post: selling amount not yet invoiced to the customer (row {0}).").format(
					rows_label(rows)
				),
				title=_("Post Rejected"),
			)

		# 4. every row carrying a cost must be on a Vendor Invoice, TR or PV
		rows = [
			d
			for d in self.items
			if flt(d.custom_cost)
			and not (d.custom_purchase_invoice or d.custom_ntr or d.custom_pv_no)
		]
		if rows:
			frappe.throw(
				_(
					"Cannot Post: cost not yet on a Vendor Invoice, TR or PV (row {0})."
				).format(rows_label(rows)),
				title=_("Post Rejected"),
			)

		# 5. rows that already have a TR but no PV yet
		rows = [d for d in self.items if flt(d.custom_cost) and d.custom_ntr and not d.custom_pv_no]
		if rows:
			frappe.throw(
				_("Cannot Post: cost has a TR but no PV yet (row {0}).").format(
					rows_label(rows)
				),
				title=_("Post Rejected"),
			)

		# 6. the order must not run at a loss
		revenue, cogs = self.get_order_profit()
		if revenue - cogs < 0:
			frappe.throw(
				_("Cannot Post: this order is at a loss. Revenue {0} vs cost {1}. Check the Job Sheet first.").format(
					frappe.format_value(revenue, {"fieldtype": "Currency"}),
					frappe.format_value(cogs, {"fieldtype": "Currency"}),
				),
				title=_("Post Rejected"),
			)

	def get_order_profit(self):
		"""Order revenue and cost in company currency (IDR).

		FoxPro equivalent: amount * arate and cost * rate per line.

		Baris yang akun biayanya bertipe Aset (container deposit) dibuang, sama
		seperti filter `left(glcogs,1) # '1'` di P/L Report FoxPro.
		"""
		deposit_items = get_asset_cost_items([d.item_code for d in self.items], self.company)
		rows = [d for d in self.items if d.item_code not in deposit_items]
		revenue = sum(flt(d.amount) * (flt(d.custom_kurs_jual) or 1) for d in rows)
		cogs = sum(flt(d.custom_total_cost) * (flt(d.custom_kurs) or 1) for d in rows)
		return revenue, cogs

	def on_submit(self):
		super().on_submit()
		# POST means submitting the SO, not submitting a Sales Invoice (AIHDR.POSTED)
		self.db_set("custom_posted", frappe.utils.now(), update_modified=False)
		log_audit(self.doctype, self.name, "POST")

	def before_cancel(self):
		"""Sales Order tidak boleh di-Cancel sama sekali, hanya UNPOST.

		FoxPro tidak punya Cancel penuh untuk SO; yang ada hanya Unpost. Tombol
		Cancel di form sudah dialihkan jadi UNPOST, dan ini menutup jalur sisanya:
		bulk action di list view, REST API, dan bench console.

		Draft yang batal tetap lewat VOID, bukan Cancel -- Frappe sendiri melarang
		transisi docstatus 0 -> 2.
		"""
		frappe.throw(
			_("A Sales Order cannot be cancelled. Use Unpost to bring it back to draft."),
			title=_("Cancel Not Allowed"),
		)

	def on_trash(self):
		"""Sales Order tidak boleh dihapus, supaya setiap nomor SO punya record.

		Draft yang batal dibereskan dengan VOID, bukan Delete. Menu Delete sudah
		disembunyikan di form dan di list view; ini menutup jalur sisanya
		(REST API, bench console).
		"""
		frappe.throw(
			_("A Sales Order cannot be deleted. Void it instead so the number keeps a record."),
			title=_("Delete Not Allowed"),
		)

	def on_cancel(self):
		"""Tidak terjangkau lewat jalur normal karena before_cancel selalu throw.

		Tetap dipertahankan untuk satu-satunya celah yang tersisa: pemanggil yang
		memasang flags.ignore_validate (patch, skrip perbaikan data) melewati
		before_cancel tetapi tetap menjalankan on_cancel.
		"""
		super().on_cancel()
		# on_cancel runs after the document is written to the DB, so db_set is required
		self.db_set("custom_voided", frappe.utils.now(), update_modified=False)
		self.db_set("custom_posted", None, update_modified=False)


def open_so_limit_message(division, branch=None):
	"""Reason a new SO for this division and branch must be rejected, or None.

	FoxPro faiordentry.scx -> TmbAdd.Click. FoxPro reads the cap from
	MANAGER.DBF ("MAX AI" etc.); here it lives on Division.max_open_so,
	0 meaning no limit. An SO counts as open while it is neither posted nor
	voided, same as FoxPro. The FoxPro date filter (written >= 01/07/2019) is
	dropped: ERPNext holds no data from before it.

	The cap is counted per branch: every branch may hold up to max_open_so open
	orders of its own, not all branches together. The count needs both halves of
	the pair, so nothing is checked until division and branch are both filled,
	whichever of the two the user picks first.
	"""
	if not division or not branch:
		return None

	limit = cint(frappe.db.get_value("Division", division, "max_open_so"))
	if not limit:
		return None

	open_so = frappe.db.count(
		"Sales Order",
		{
			"custom_division": division,
			"custom_branch": branch,
			"custom_posted": ["is", "not set"],
			"custom_voided": ["is", "not set"],
		},
	)
	# max_open_so is the ceiling, so an Add is refused once the branch already
	# holds that many open orders: max 4 means 4 open SO, not 5.
	if open_so < limit:
		return None

	return _(
		"Cannot add: division {0} branch {1} has {2} open SO, max {3}. "
		"POST your other SO first to free up the limit."
	).format(division, branch, open_so, limit)


@frappe.whitelist()
def void_sales_order(name):
	"""VOID a draft Sales Order from the form."""
	doc = frappe.get_doc("Sales Order", name)
	doc.check_permission("write")
	doc.void()
	return {"custom_voided": doc.custom_voided}


@frappe.whitelist()
def unpost_sales_order(name, reason=None):
	"""UNPOST a posted Sales Order from the form; reason is mandatory."""
	doc = frappe.get_doc("Sales Order", name)
	doc.unpost(reason)
	return {"docstatus": doc.docstatus}


def ensure_so_items_usable(rows):
	"""Reject Sales Order rows whose Sales Order is voided or cancelled.

	rows: iterable of (idx, so_detail). Used by Vendor Invoice and Customer
	Invoice, which keep the SO row name in their own rows and would otherwise
	still accept a stale pick after the SO was voided.
	"""
	rows = [(idx, so_detail) for idx, so_detail in rows if so_detail]
	if not rows:
		return

	parent_by_detail = {
		row.name: row.parent
		for row in frappe.get_all(
			"Sales Order Item",
			filters={"name": ["in", list({so_detail for _idx, so_detail in rows})]},
			fields=["name", "parent"],
		)
	}
	if not parent_by_detail:
		return

	unusable = {
		so.name
		for so in frappe.get_all(
			"Sales Order",
			filters={"name": ["in", list(set(parent_by_detail.values()))]},
			fields=["name", "docstatus", "custom_voided"],
		)
		if so.docstatus == 2 or so.custom_voided
	}
	if not unusable:
		return

	for idx, so_detail in rows:
		sales_order = parent_by_detail.get(so_detail)
		if sales_order in unusable:
			frappe.throw(
				_("Row {0}: Sales Order {1} is voided or cancelled, its items cannot be used.").format(
					idx, sales_order
				),
				title=_("Voided Sales Order"),
			)


def get_open_sales_order(name):
	"""Sales Order yang masih boleh melahirkan dokumen hilir, seperti editable('ORDER') di FoxPro.

	Dipakai Temporary Receipt dan Vendor Invoice, supaya syaratnya satu pintu.
	"""
	sales_order = frappe.get_doc("Sales Order", name)
	sales_order.check_permission("read")
	if sales_order.docstatus != 0 or sales_order.custom_posted or sales_order.custom_voided:
		frappe.throw(_("Sales Order {0} is already posted or voided").format(name))
	return sales_order


def so_item_currency(sales_order, row):
	"""Currency line Sales Order; kalau baris kosong ikut header, seperti valas di FoxPro."""
	return row.custom_valas or sales_order.custom_valas or sales_order.currency


@frappe.whitelist()
def check_open_so_limit(division, branch=None):
	"""Same check as the controller, for the form to run on division/branch pick."""
	frappe.has_permission("Sales Order", "create", throw=True)
	if not division or not branch:
		return {}
	return {"message": open_so_limit_message(division, branch)}


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def exporter_shipper_query(doctype, txt, searchfield, start, page_len, filters):
	return frappe.db.sql(
		"""
		SELECT name, partner_name
		FROM `tabBusiness Partner`
		WHERE (exporter = 1 OR shipper = 1)
		  AND (name LIKE %(txt)s OR partner_name LIKE %(txt)s)
		ORDER BY name
		LIMIT %(start)s, %(page_len)s
		""",
		{"txt": f"%{txt}%", "start": start, "page_len": page_len},
	)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def importer_consignee_query(doctype, txt, searchfield, start, page_len, filters):
	return frappe.db.sql(
		"""
		SELECT name, partner_name
		FROM `tabBusiness Partner`
		WHERE (consignee = 1 OR importer = 1)
		  AND (name LIKE %(txt)s OR partner_name LIKE %(txt)s)
		ORDER BY name
		LIMIT %(start)s, %(page_len)s
		""",
		{"txt": f"%{txt}%", "start": start, "page_len": page_len},
	)


@frappe.whitelist()
def get_item_income_accounts(company, item_codes):
	"""Income Account tiap Item untuk company ini, dari tabel Item Default.

	Customer Invoice dibentuk di sisi klien (make_customer_invoice), bukan lewat
	mapper ERPNext, jadi baris itemnya tidak pernah melewati get_item_details dan
	income_account-nya kosong sampai dokumen disimpan. Ini mengisinya lebih awal
	supaya sudah kelihatan di form.

	Hanya baris Item Default milik company yang diminta yang dipakai; Item tanpa
	Income Account tidak dikembalikan, biar fallback bawaan ERPNext (Item Group,
	Brand, lalu default_income_account di Company) tetap jalan saat simpan.
	"""
	frappe.has_permission("Sales Invoice", "create", throw=True)

	item_codes = frappe.parse_json(item_codes) if isinstance(item_codes, str) else item_codes
	item_codes = list({code for code in (item_codes or []) if code})
	if not company or not item_codes:
		return {}

	rows = frappe.get_all(
		"Item Default",
		filters={
			"parenttype": "Item",
			"parent": ["in", item_codes],
			"company": company,
		},
		fields=["parent", "income_account"],
	)
	return {row.parent: row.income_account for row in rows if row.income_account}


@frappe.whitelist()
def get_project_and_cost_center(division):
	if not division:
		return {}

	division_name = frappe.db.get_value("Division", division, "description")
	if not division_name:
		return {}

	project = frappe.db.get_value(
		"Project",
		{"project_name": division_name, "status": "Open"},
		["name", "cost_center"],
		as_dict=True,
	)

	if not project:
		return {}

	return {
		"project": project.name,
		"cost_center": project.cost_center,
	}


@frappe.whitelist()
def update_rate_sales_order(name):
	doc = frappe.get_doc("Sales Order", name)
	if doc.docstatus != 0:
		frappe.throw(_("Only Draft document allowed"))

	doc.update_rate()
	doc.save(ignore_permissions=True)
	return {"name": doc.name}


@frappe.whitelist()
def sales_order_duplicate_query(doctype, txt, searchfield, start, page_len, filters):
	filters = frappe.parse_json(filters) if isinstance(filters, str) else filters or {}

	or_filters = None
	if txt:
		or_filters = {
			"name": ["like", f"%{txt}%"],
			"customer_name": ["like", f"%{txt}%"],
		}

	docs = frappe.get_list(
		"Sales Order",
		fields=["name", "customer_name"],
		filters=filters,
		or_filters=or_filters,
		order_by="creation DESC",
		start=cint(start),
		page_length=cint(page_len),
	)

	return [[d.name, d.customer_name] for d in docs]
