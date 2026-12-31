# Copyright (c) 2026, milind and contributors
# For license information, please see license.txt

"""Sub-Items from Image: reads a picture of an options / accessories price list and adds its rows as
sub-items (Quotation Sub Item Master) of an Item.

Working:
1. read_sub_item_image() reads the picture and saves nothing. "offline" (default) uses the OCR of
   spec_ocr.py on this server and rebuilds the rows here (parse_sub_items); "ai" sends the picture
   to OpenAI through item_image_reader.py (paid). Each row is code, description, qty and rate, and
   is matched to an existing Item (match_items).
2. The user checks and corrects the rows in the form's dialog (public/js/sub_items_from_image.js).
3. add_sub_items() makes an Item for each code that is not one yet (when asked) and adds the rows
   with item_tree.add_sub_item. All rows are added or none.

The text is read by a machine, so a code or a price can be wrong; nothing is added unchecked.

Created: 2026-12-31, the user asked for a button to give the sub-items from an image when adding a
new item.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt, strip_html_tags

from manav.manav.item_image_reader import normalize_code, read_image, read_with_ai
from manav.manav.item_tree import add_sub_item
from manav.manav.spec_ocr import center_x, group_lines, join_parts, ocr_boxes

MAX_ROWS = 200

SCHEMA = {
	"type": "object",
	"properties": {
		"rows": {
			"type": "array",
			"items": {
				"type": "object",
				"properties": {
					"code": {"type": "string", "description": "Item / option / part code as printed, '' if none."},
					"description": {"type": "string", "description": "The description as printed."},
					"qty": {"type": "number", "description": "Quantity; 1 when not printed."},
					"rate": {"type": "number", "description": "Unit price without currency and commas; 0 when none."},
				},
				"required": ["code", "description", "qty", "rate"],
				"additionalProperties": False,
			},
		},
	},
	"required": ["rows"],
	"additionalProperties": False,
}

INSTRUCTIONS = """You read pictures of price lists and quotations of machine tool options and accessories for Manav Marketing, an Indian dealer of machine tools.
Rules:
- Return one row for each option / accessory, in the order of the picture.
- Copy codes and descriptions exactly as printed; do not guess, translate or invent anything. Leave code empty when no code is printed.
- A description wrapped over several lines is one description.
- rate is the price of one unit. An option printed as included, standard or without a price has rate 0.
- Leave out headings, totals, taxes, terms, addresses and the machine itself.
- If the picture holds no options, return an empty list."""

# What a column heading means, tried in this order ("Item Description" is a description, "Item Code"
# a code).
HEADINGS = [
	("sr", r"^(s\.?\s*l?\s*r?\.?\s*(no|n0)?\.?|sr\.?.*|sl\.?.*|no\.?|#)$"),
	("description", r"descr|particular|detail|\bname\b"),
	("code", r"code|part|model|\bitem\b|option\s*no|sub.?item"),
	("qty", r"qty|quantity"),
	("rate", r"price|rate"),
	("amount", r"amount|total|value"),
	("uom", r"^(uom|unit|units)$"),
	("description", r"option|accessor"),
]
MONEY = re.compile(r"^(?:us\$|usd|inr|rs\.?|eur|€|₹|\$)?\s*(\d[\d,\s]*(?:\.\d+)?)\s*(?:/-)?$", re.I)
QTY = re.compile(r"^(\d{1,4}(?:\.\d+)?)\s*(?:nos?|sets?|pcs?|ea|each)?\.?$", re.I)
NO_PRICE = re.compile(r"^(incl(uded|usive)?|std|standard|nil|free|n/?a|-+)\.?$", re.I)
TOTAL = re.compile(r"^(sub|grand|net)?[\s-]*total\b", re.I)


def answer_errors(work):
	"""Run `work`; a problem comes back as {"error": message} instead of being raised, for the reason
	given in item_image_reader.py (CHANGE NOTE on BrokenPipeError). What was saved is undone."""
	try:
		return work()
	except (frappe.ValidationError, frappe.PermissionError) as e:
		frappe.db.rollback()
		frappe.local.message_log = []
		return {"error": strip_html_tags(str(e)).strip() or _("The sub-items could not be added.")}
	except Exception as e:
		frappe.db.rollback()
		frappe.local.message_log = []
		frappe.log_error(title="Sub-Items from Image")
		return {"error": _("Failed: {0}: {1}. The details are in Error Log.").format(type(e).__name__, e)}


@frappe.whitelist(methods=["POST"])
def read_sub_item_image(file_url, reader="offline"):
	"""{"rows": [{code, description, qty, rate, is_new}]} read from the picture, or {"error"}."""

	def work():
		frappe.has_permission("Quotation Sub Item Master", "create", throw=True)
		if not file_url:
			frappe.throw(_("Upload a picture first."))
		content, media_type = read_image(file_url)
		if reader == "ai":
			task = {
				"ask": "Read the options / accessories in this picture.",
				"instructions": INSTRUCTIONS,
				"name": "sub_items",
				"schema": SCHEMA,
				"clean": lambda answer: answer.get("rows") or [],
			}
			rows = read_with_ai(content, media_type, "", task)
		else:
			rows = parse_sub_items(ocr_boxes(content))
		return {"rows": match_items(clean_rows(rows))}

	return answer_errors(work)


@frappe.whitelist(methods=["POST"])
def add_sub_items(item_code, rows, create_items=1, item_group=None, hsn_code=None, sub_item_type=None):
	"""Add the checked rows as sub-items of `item_code`; {"created", "new_items", "skipped"} (lists of
	codes), or {"error"} and nothing is saved. A code that is not an Item is made one in `item_group`
	when `create_items`, with the user's own permissions. Codes the item already has are skipped."""

	def work():
		frappe.has_permission("Quotation Sub Item Master", "create", throw=True)
		if not frappe.db.exists("Item", item_code):
			frappe.throw(_("Save the item first."))
		wanted = clean_rows(frappe.parse_json(rows) or [])
		if not wanted:
			frappe.throw(_("There are no sub-items to add."))
		have = {
			(code or "").lower()
			for code in frappe.get_all(
				"Quotation Sub Item Master", filters={"main_item_code": item_code}, pluck="sub_item_code", limit_page_length=0
			)
		}
		result = {"created": [], "new_items": [], "skipped": []}
		for number, row in enumerate(wanted, start=1):
			if not row["code"]:
				frappe.throw(_("Row {0} ({1}) has no code.").format(number, row["description"][:60]))
			# the Item's own spelling, when it is there in other letters (vps -> VPS)
			code = frappe.db.get_value("Item", {"name": row["code"]}, "name")
			if (code or row["code"]).lower() in have:
				result["skipped"].append(code or row["code"])
				continue
			if not code:
				if not cint(create_items):
					frappe.throw(_("Row {0}: {1} is not an Item.").format(number, row["code"]))
				code = make_item(row, item_code, item_group, hsn_code)
				result["new_items"].append(code)
			add_sub_item(item_code, code, row["qty"], row["rate"], row["description"], sub_item_type)
			have.add(code.lower())
			result["created"].append(code)
		return result

	return answer_errors(work)


def make_item(row, main_item_code, item_group, hsn_code):
	"""A new Item for a sub-item, like the options of the old item master: a stock item in Nos, with
	the principal (Quotation Type) of its machine."""
	doc = frappe.new_doc("Item")
	doc.update(
		{
			"item_code": row["code"],
			"item_name": (row["description"] or row["code"])[:140],
			"description": row["description"] or row["code"],
			"item_group": item_group or "Options",
			"stock_uom": "Nos",
			"is_stock_item": 1,
			"custom_quotation_type": frappe.db.get_value("Item", main_item_code, "custom_quotation_type"),
		}
	)
	if hsn_code and doc.meta.has_field("gst_hsn_code"):
		doc.gst_hsn_code = hsn_code
	return doc.insert().name


def clean_rows(rows):
	"""Only the known keys, trimmed; rows with neither code nor description are left out."""
	result = []
	for row in rows[:MAX_ROWS]:
		code = " ".join(str(row.get("code") or "").split())[:140]
		description = " ".join(str(row.get("description") or "").split())
		if code or description:
			result.append({"code": code, "description": description, "qty": flt(row.get("qty")) or 1, "rate": flt(row.get("rate"))})
	return result


def match_items(rows):
	"""Put the existing Item's code on each row: by the code without case, spaces and hyphens ("MC 4"
	finds "MC4"), or, for a row without a code, by the exact item name. is_new: no Item was found."""
	by_code, by_name = {}, {}
	for item in frappe.get_list("Item", fields=["name", "item_name"], limit_page_length=0):
		by_code.setdefault(normalize_code(item.name), item.name)
		by_name.setdefault((item.item_name or "").strip().lower(), item.name)
	for row in rows:
		if row["code"]:
			found = by_code.get(normalize_code(row["code"]))
		else:
			found = by_name.get(row["description"].lower())
		row["code"] = found or row["code"]
		row["is_new"] = 0 if found else 1
	return rows


# Reading the table from the OCR boxes ---------------------------------------------------------------


def heading_kind(text):
	for kind, pattern in HEADINGS:
		if re.search(pattern, text.strip(), re.I):
			return kind
	return None


def money(text):
	"""3500.0 for "US$ 3,500.00", 0 for "Included", None for a text that is no price."""
	text = text.strip()
	if NO_PRICE.match(text):
		return 0.0
	match = MONEY.match(text)
	return flt(re.sub(r"[,\s]", "", match.group(1))) if match else None


def parse_sub_items(boxes):
	"""Rows {code, description, qty, rate} of the picture's table."""
	lines = group_lines(boxes)
	for index, line in enumerate(lines):
		kinds = [heading_kind(b["text"]) for b in line]
		known = [kind for kind in kinds if kind]
		# the heading line: at least two different known headings, one of them a text, and more known
		# than unknown ones ("Type", "Active"), whose columns are read but not used
		if len(set(known)) >= 2 and {"code", "description"} & set(known) and len(known) > len(kinds) / 2:
			return parse_with_heading(lines[index + 1 :], line, [kind or "other" for kind in kinds])
	return [row for row in map(parse_plain_line, lines) if row]


def parse_with_heading(lines, heading, kinds):
	"""Rows below a heading line. A cell belongs to the column whose left edge, middle or right edge is
	nearest (texts are set left, prices right, headings often in the middle); the columns' places
	are learned from the lines that fill every column."""
	columns = [{"kind": kind, "boxes": [box]} for kind, box in zip(kinds, heading)]
	full = [line for line in lines if len(line) == len(columns)]
	for line in full:
		for column, box in zip(columns, line):
			column["boxes"].append(box)
	for column in columns:
		boxes = column["boxes"][1:] or column["boxes"]
		middle = len(boxes) // 2
		column["edges"] = [sorted(edge(b) for b in boxes)[middle] for edge in (lambda b: b["x0"], center_x, lambda b: b["x1"])]

	def column_of(box):
		places = (box["x0"], center_x(box), box["x1"])
		return min(columns, key=lambda c: min(abs(a - b) for a, b in zip(places, c["edges"])))

	rows, previous_bottom = [], None
	for line in lines:
		cells = {}
		for position, box in enumerate(line):
			column = columns[position] if len(line) == len(columns) else column_of(box)
			cells.setdefault(column["kind"], []).append(box["text"])
		cells = {kind: join_parts(texts) for kind, texts in cells.items()}
		top, bottom = min(b["y0"] for b in line), max(b["y1"] for b in line)
		close = previous_bottom is not None and top - previous_bottom < 0.6 * (bottom - top)
		previous_bottom = bottom
		code, description = cells.get("code", ""), cells.get("description", "")
		if TOTAL.match(code) or TOTAL.match(description):
			break  # the table has ended; terms and notes follow
		price = next((p for p in (money(cells.get(k, "")) for k in ("rate", "amount") if cells.get(k)) if p is not None), None)
		if not code and price is None and "sr" not in cells:
			# a description wrapped onto the next line; anything else is a heading or a note
			if description and rows and close:
				rows[-1]["description"] = join_parts([rows[-1]["description"], description])
			continue
		quantity = QTY.match(cells.get("qty", "").strip())
		rows.append({"code": code, "description": description, "qty": flt(quantity.group(1)) if quantity else 1, "rate": price or 0})
	return rows


def parse_plain_line(line):
	"""A line of a list without headings: [Sr] [code] description [qty] [price]. None when it has no
	price, as nothing else tells an option from any other text."""
	texts = [b["text"].strip() for b in line]
	if len(texts) > 2 and re.match(r"^\d{1,3}[.)]?$", texts[0]):
		texts = texts[1:]
	price = money(texts[-1]) if len(texts) > 1 else None
	if price is None or TOTAL.match(texts[0]):
		return None
	texts = texts[:-1]
	quantity = QTY.match(texts[-1]) if len(texts) > 1 else None
	if quantity:
		texts = texts[:-1]
	code = ""
	if len(texts) > 1:
		code, texts = texts[0], texts[1:]
	return {"code": code, "description": " ".join(texts), "qty": flt(quantity.group(1)) if quantity else 1, "rate": price}
