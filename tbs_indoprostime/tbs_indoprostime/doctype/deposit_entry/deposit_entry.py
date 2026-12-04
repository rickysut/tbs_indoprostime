import frappe

from tbs_indoprostime.tbs_indoprostime.doctype.console_entry.console_entry import (
	get_project_and_cost_center_by_division,
)
from tbs_indoprostime.tbs_indoprostime.utils.clearing import ClearingDocument


class DepositEntry(ClearingDocument):
	"""Deposit pelanggan (AR) atau ke vendor (AP), padanan ar_deposit / ap_deposit di FoxPro.

	Sama seperti Giro, tambah tahap Refund untuk sisa deposit yang dikembalikan.
	"""

	refundable = True

	def validate(self):
		self.set_cost_center()
		super().validate()

	def set_cost_center(self):
		if not self.cost_center and self.sales_order:
			self.cost_center = frappe.db.get_value("Sales Order", self.sales_order, "cost_center")
		if not self.cost_center and self.division:
			self.cost_center = get_project_and_cost_center_by_division(self.division)[1]


@frappe.whitelist()
def get_gl_preview(name):
	"""Jurnal yang akan terbentuk saat Deposit Entry di-Clear, tanpa menulis ke GL."""
	doc = frappe.get_doc("Deposit Entry", name)
	doc.check_permission("read")
	return doc.build_preview_entries()
