"""Penulis berkas Excel untuk report yang perlu kepala surat dan garis tabel.

frappe.utils.xlsxutils.make_xlsx hanya menulis sel polos: tanpa garis, tanpa
kepala surat, tanpa baris grup. Dipakai report IPT - Monthly SO dan
IPT - Register Customer Order.
"""

import io

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

LINE = Side(style="thin", color="999999")
BORDER = Border(left=LINE, right=LINE, top=LINE, bottom=LINE)
BOLD = Font(bold=True)
HEADER_FILL = PatternFill("solid", fgColor="E6E6E6")
GROUP_FILL = PatternFill("solid", fgColor="F4F4F4")
MONEY_FORMAT = "#,##0.00"


class XlsxSheet:
	"""Satu lembar kerja: kepala surat tanpa garis, lalu tabel bergaris."""

	def __init__(self, title, widths, money_format=MONEY_FORMAT):
		self.wb = openpyxl.Workbook()
		self.ws = self.wb.active
		self.ws.title = title
		self.last_col = len(widths)
		self.money_format = money_format
		for idx, width in enumerate(widths, start=1):
			self.ws.column_dimensions[get_column_letter(idx)].width = width

	def heading(self, text, size=14):
		self.ws.append([text])
		self.ws.cell(row=self.ws.max_row, column=1).font = Font(bold=True, size=size)

	def meta(self, label, value):
		"""Baris kepala surat: label tebal, tanpa garis."""
		self.ws.append([label, value])
		self.ws.cell(row=self.ws.max_row, column=1).font = BOLD

	def blank(self):
		self.ws.append([])

	def row(self, values, fill=None, bold=False, merge=None, align=None):
		"""Satu baris bergaris. Sel kosong ikut diberi garis supaya grid tidak putus.

		Merge dijalankan sebelum border dipasang: sel yang digabung berubah jadi
		MergedCell dan kehilangan gaya yang dipasang sebelumnya.
		"""
		self.ws.append(values)
		row = self.ws.max_row
		if merge:
			self.ws.merge_cells(
				start_row=row, start_column=merge[0], end_row=row, end_column=merge[1]
			)
		for col in range(1, self.last_col + 1):
			cell = self.ws.cell(row=row, column=col)
			cell.border = BORDER
			if fill:
				cell.fill = fill
			if bold:
				cell.font = BOLD
			if isinstance(cell.value, int | float):
				cell.number_format = self.money_format
		if align and merge:
			self.ws.cell(row=row, column=merge[0]).alignment = Alignment(horizontal=align)
		return row

	def header(self, labels):
		"""Baris judul kolom, sekalian membekukan baris di atasnya."""
		row = self.row(labels, fill=HEADER_FILL, bold=True)
		for col in range(1, self.last_col + 1):
			self.ws.cell(row=row, column=col).alignment = Alignment(
				horizontal="center", wrap_text=True
			)
		# jangan pakai ws.cell() di sini: memanggilnya ikut membuat sel kosong
		# dan menggeser baris berikutnya
		self.ws.freeze_panes = f"A{row + 1}"
		return row

	def content(self):
		buffer = io.BytesIO()
		self.wb.save(buffer)
		return buffer.getvalue()
