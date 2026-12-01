"""Indonesian taxes on Sales Invoice: PPN per item, PPh 23, materai and the Coretax invoice number."""

import re

import frappe
from erpnext.controllers.accounts_controller import get_taxes_and_charges
from frappe import _
from frappe.utils import cstr, flt

PPH23_RATE = 2
MATERAI_AMOUNT = 10000
MATERAI_MINIMUM = 5000000
TEMPLATE_DOCTYPE = "Sales Taxes and Charges Template"


def prepare_taxes(doc):
	"""Taxes that must be in place before the totals are calculated."""
	set_default_sales_tax(doc)
	set_non_ppn_items(doc)


def set_default_sales_tax(doc):
	if doc.taxes_and_charges:
		return

	# Rows added automatically (from item tax templates, PPh or materai) are not a chosen tax
	fixed = get_fixed_amount_accounts(doc.company)
	if any(not row.get("set_by_item_tax_template") and row.account_head not in fixed for row in doc.taxes):
		return

	template = frappe.db.get_value(
		TEMPLATE_DOCTYPE, {"company": doc.company, "is_default": 1, "disabled": 0}
	)
	if not template:
		return

	doc.taxes_and_charges = template
	doc.set("taxes", [])
	doc.extend("taxes", get_taxes_and_charges(TEMPLATE_DOCTYPE, template))


def set_non_ppn_items(doc):
	"""Items that are not marked Taxable get the zero rate Item Tax Template."""
	non_ppn = get_company_setting(doc.company, "custom_non_ppn_tax_template")
	if not non_ppn:
		return

	flags = get_item_flags(doc)
	for item in doc.items:
		if item.item_code not in flags:
			continue
		if not flags[item.item_code].custom_taxable:
			item.item_tax_template = non_ppn
		elif item.item_tax_template == non_ppn:
			item.item_tax_template = None


def set_pph23(doc):
	"""Keep one negative tax row for PPh 23. Return True if the totals must be recalculated."""
	flags = get_item_flags(doc)
	base = sum(
		flt(item.net_amount)
		for item in doc.items
		if item.item_code in flags and flags[item.item_code].custom_pph
	)
	precision = 0 if doc.currency == "IDR" else doc.precision("total_taxes_and_charges")
	doc.custom_pph_amount = flt(base * PPH23_RATE / 100, precision)

	return set_fixed_amount_row(doc, "custom_pph23_account", -doc.custom_pph_amount, "PPh 23")


def set_materai(doc):
	"""Keep the stamp duty row. Return True if the totals must be recalculated.

	Applies to company currency invoices from the minimum value (net total + PPN), not to credit notes.
	"""
	old = doc.get_doc_before_save()
	customer_changed = old and old.customer != doc.customer and old.custom_materai == doc.custom_materai
	if not doc.custom_materai or customer_changed:
		uses_materai = frappe.get_cached_value("Customer", doc.customer, "custom_materai")
		doc.custom_materai = "Yes" if uses_materai else "No"

	amount = 0
	company_currency = get_company_setting(doc.company, "default_currency")
	if doc.custom_materai == "Yes" and not doc.is_return and doc.currency == company_currency:
		fixed = get_fixed_amount_accounts(doc.company)
		ppn = sum(flt(row.tax_amount) for row in doc.taxes if row.account_head not in fixed)
		if flt(flt(doc.net_total) + ppn, 2) >= MATERAI_MINIMUM:
			amount = MATERAI_AMOUNT
	doc.custom_materai_amount = amount

	return set_fixed_amount_row(doc, "custom_materai_account", amount, "Materai")


def set_fixed_amount_row(doc, account_setting, amount, description):
	"""Keep exactly one fixed amount tax row on the Company account, or none when the amount is zero."""
	account = get_company_setting(doc.company, account_setting)
	if not account:
		if amount:
			frappe.throw(_("Set the {0} account in Company {1}").format(description, doc.company))
		return False

	rows = [row for row in doc.taxes if row.account_head == account and row.charge_type == "Actual"]
	if len(rows) == (1 if amount else 0) and flt(sum(flt(row.tax_amount) for row in rows) - amount, 2) == 0:
		return False

	keep = rows[0] if rows and amount else None
	for row in rows:
		if row is not keep:
			doc.taxes.remove(row)

	if keep:
		keep.tax_amount = amount
	elif amount:
		doc.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": account,
				"description": description,
				"tax_amount": amount,
				"cost_center": get_company_setting(doc.company, "cost_center"),
			},
		)

	for idx, row in enumerate(doc.taxes, start=1):
		row.idx = idx
	return True


def get_ppn(invoice):
	"""PPN of an invoice in its own currency. The invoice tax total is PPN - PPh 23 + materai."""
	return (
		flt(invoice.total_taxes_and_charges)
		+ flt(invoice.custom_pph_amount)
		- flt(invoice.custom_materai_amount)
	)


def validate_tax_data_not_in_skb(doc):
	"""A submitted SKB Invoice holds a copy of the Coretax data, so it may not change underneath it."""
	old = doc.get_doc_before_save()
	if not old or not old.custom_skb_no:
		return

	changed = any(
		cstr(doc.get(field)) != cstr(old.get(field))
		for field in ("custom_tax_invoice_no", "custom_tax_invoice_date")
	) or any(flt(doc.get(field)) != flt(old.get(field)) for field in ("custom_tax_dpp", "custom_tax_vat"))
	if changed:
		frappe.throw(_("Cancel {0} before changing the tax invoice data").format(old.custom_skb_no))


def validate_tax_invoice_no(doc):
	if not doc.custom_tax_invoice_no:
		return

	number = re.sub(r"[\s.\-]", "", doc.custom_tax_invoice_no)
	if not re.fullmatch(r"[0-9]{17}", number):
		frappe.throw(_("Tax Invoice No must be 17 digits"))
	doc.custom_tax_invoice_no = number

	other = frappe.db.get_value(
		"Sales Invoice",
		{"custom_tax_invoice_no": number, "docstatus": ("<", 2), "name": ("!=", doc.name)},
	)
	if other:
		frappe.throw(_("Tax Invoice No {0} is already used in {1}").format(number, other))


def get_company_setting(company, fieldname):
	return frappe.get_cached_value("Company", company, fieldname)


def get_fixed_amount_accounts(company):
	"""Accounts of the rows this module manages. They are not PPN."""
	settings = ("custom_pph23_account", "custom_materai_account")
	return {account for setting in settings if (account := get_company_setting(company, setting))}


def get_item_flags(doc):
	codes = [item.item_code for item in doc.items if item.item_code]
	if not codes:
		return {}
	items = frappe.get_all(
		"Item", filters={"name": ("in", codes)}, fields=["name", "custom_taxable", "custom_pph"]
	)
	return {item.name: item for item in items}
