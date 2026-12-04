import frappe
from frappe import _
from frappe.model.naming import make_autoname

from tbs_indoprostime.tbs_indoprostime.utils.clearing import ClearingDocument


class Giro(ClearingDocument):
	"""Giro masuk (AR) atau cek keluar (AP), padanan ar_giro / ap_giro di FoxPro.

	Siklusnya: dicatat tanpa jurnal, Clear waktu cair di bank, lalu Apply ke invoice.
	"""

	def validate(self):
		super().validate()
		self.validate_giro_type()
		self.validate_duplicate_giro_no()

	def validate_giro_type(self):
		if not self.giro_type:
			return

		giro_type = frappe.db.get_value(
			"Giro Type", self.giro_type, ["entry_type", "company", "disabled"], as_dict=True
		)
		if giro_type.disabled:
			frappe.throw(_("Giro Type {0} is disabled").format(self.giro_type))
		if giro_type.entry_type != self.entry_type:
			frappe.throw(
				_("Giro Type {0} is for {1}, not {2}").format(
					self.giro_type, giro_type.entry_type, self.entry_type
				)
			)
		if giro_type.company != self.company:
			frappe.throw(_("Giro Type {0} belongs to another company").format(self.giro_type))

	def validate_duplicate_giro_no(self):
		duplicate = frappe.db.exists(
			"Giro",
			{
				"giro_no": self.giro_no,
				"entry_type": self.entry_type,
				"docstatus": ["<", 2],
				"name": ["!=", self.name],
			},
		)
		if duplicate:
			frappe.throw(_("Giro No {0} already exists in {1}").format(self.giro_no, duplicate))

	def before_submit(self):
		super().before_submit()
		self.set_voucher_no()

	def set_voucher_no(self):
		"""Nomor voucher per Giro Type, seperti kolom Last Voucher di ar_giro_types."""
		if self.voucher_no or not self.giro_type:
			return

		prefix = frappe.db.get_value("Giro Type", self.giro_type, "voucher_prefix")
		if prefix:
			self.voucher_no = make_autoname(prefix.strip() + ".#####")


@frappe.whitelist()
def get_gl_preview(name):
	"""Jurnal yang akan terbentuk saat Giro di-Clear, tanpa menulis ke GL."""
	doc = frappe.get_doc("Giro", name)
	doc.check_permission("read")
	return doc.build_preview_entries()
