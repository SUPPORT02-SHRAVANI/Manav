# Copyright (c) 2026, milind and contributors
# For license information, please see license.txt

"""Offline reader for Image to Item: reads a picture of a specification sheet on this server with
RapidOCR (no API, no cost, the picture does not leave the server) and rebuilds the table from the
positions of the words it finds.

Working:
1. ocr_boxes(): RapidOCR returns each piece of text with its box (x0, y0, x1, y1).
2. parse_boxes() rebuilds the table:
   - Header: the row holding the requested model (or, without one, the first row with two or more
     cells right of the labels). Its cells are the model columns; the label column is what lies
     left of the first model column.
   - Rows: a label line that lines up with values starts a row. A label line with no values
     beside it continues the label above when it starts in lower case or the label above ends in
     "of", "-", etc. ("X and Y axis stroke of" + "worktable"); otherwise it is a heading (bold).
     A value line with no label beside it continues the values above (a wrapped cell).
   - Merged cells: on each line every model column takes the nearest value box, so "300 mm"
     written once between MS 400 and MS 500 counts for both, and a full-width value for all.
   - Wrapped numbers are joined without a space ("1700x1300x2" + "160 mm" -> "1700x1300x2160 mm").
   - Without model columns (a sheet of one machine) each line is "label : rest of the line".
3. read_specifications() returns the same shape as the AI reader (item_image_reader.clean_answer).

The text is read by a machine: a symbol (φ, ±, ², ≤) or a digit can be read wrongly, so the user
checks the lines before saving, as with the AI reader.

Needs the Python packages rapidocr and onnxruntime in the bench (both are in this bench's env;
bench pip install rapidocr onnxruntime on a new one). The OCR engine is loaded once per worker.

Created: 2026-12-12, the user asked to read the picture with our own logic instead of the API.

CHANGE NOTE
Date: 2026-12-12
Change: Two header lines (find_two_line_header): a model typed as series + size ("JVTC 1000") is
found from the size line ("1000 | 1200", each size spanning a JVTC and a JVTM sub-column) and the
series line, matched loosely (difflib) because OCR misreads small header text ("JTC", "JNTC"). A
lone "." or "•" in a cell is written "-" (not available).
Reason: The user's JVTC/JVTM sheet names each model by two header lines; "JVTC 1000" was not
found.

CHANGE NOTE
Date: 2026-12-12
Change: detect_models() lists the models of the picture for the dialog's dropdown (models_in:
the header cells, or series x number for two header lines). The header line(s) are read again from
a strip enlarged 2x (reread_header), which read "JVTC" in all five places where the first reading
gave "JTC" / "JNTC". OCR boxes are cached per picture (OCR_CACHE_SECONDS) so detecting the models
and reading one runs OCR once.
Reason: The user asked for a dropdown of the models detected in the picture.
"""

import hashlib
import re
from collections import Counter
from difflib import SequenceMatcher

import frappe
from frappe import _

# Words after which a label usually goes on in the next line.
CONTINUES_AFTER = ("of", "and", "the", "for", "to", "in", "with", "-", "/", "(", "&")

# The OCR boxes of a picture are kept this long (finding the models, then reading one).
OCR_CACHE_SECONDS = 30 * 60

_engine = None


def get_engine():
	"""The RapidOCR engine, loaded once per worker (loading takes a second or two)."""
	global _engine
	if _engine is None:
		try:
			from rapidocr import RapidOCR
		except ImportError:
			frappe.throw(
				_("The offline reader needs the rapidocr package. Ask the administrator to run: bench pip install rapidocr onnxruntime"),
				title=_("Offline reader not installed"),
			)
		_engine = RapidOCR()
	return _engine


def run_ocr(image, scale=1.0, dx=0.0, dy=0.0):
	"""OCR on a picture (bytes or an OpenCV image); boxes [{x0, y0, x1, y1, text}], mapped back by
	`scale` and the offset (dx, dy) when the picture is an enlarged part of the original."""
	result = get_engine()(image)
	boxes = []
	for box, text in zip(result.boxes if result.boxes is not None else [], result.txts or []):
		text = " ".join(str(text).split())
		if not text:
			continue
		xs = [float(p[0]) / scale + dx for p in box]
		ys = [float(p[1]) / scale + dy for p in box]
		boxes.append({"x0": min(xs), "y0": min(ys), "x1": max(xs), "y1": max(ys), "text": text})
	return boxes


def ocr_boxes(image_bytes):
	"""OCR boxes of the picture, with the header line(s) read again from a strip enlarged 2x: the
	small header text (often white on a coloured band) is read far better that way ("JTC" ->
	"JVTC"). Kept in the cache for OCR_CACHE_SECONDS per picture, so finding the models and then
	reading one costs a single OCR run."""
	cache_key = "manav:spec_ocr:" + hashlib.sha256(image_bytes).hexdigest()
	cached = frappe.cache.get_value(cache_key)
	if cached is not None:
		return cached
	boxes = run_ocr(image_bytes)
	boxes = reread_header(image_bytes, boxes)
	frappe.cache.set_value(cache_key, boxes, expires_in_sec=OCR_CACHE_SECONDS)
	return boxes


def reread_header(image_bytes, boxes):
	"""Replace the boxes of the header line(s) by an OCR of that strip enlarged 2x, when that finds
	at least as many cells. Without OpenCV / numpy the first reading is kept."""
	lines = group_lines(boxes)
	header = header_lines(lines)
	if not header:
		return boxes
	try:
		import cv2
		import numpy as np
	except ImportError:
		return boxes
	image = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR)
	if image is None:
		return boxes
	old = [b for index in header if index is not None for b in lines[index]]
	top = max(0, int(min(b["y0"] for b in old)) - 4)
	bottom = min(image.shape[0], int(max(b["y1"] for b in old)) + 4)
	strip = cv2.resize(image[top:bottom, :], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
	new = run_ocr(strip, scale=2.0, dy=top)
	if len(new) < len(old):
		return boxes
	return [b for b in boxes if b not in old] + new


def read_specifications(image_bytes, model=""):
	"""Read the picture and return {item_code, item_description, specifications}."""
	return parse_boxes(ocr_boxes(image_bytes), model)


def detect_models(image_bytes):
	"""The model names in the picture's header, for the dialog's dropdown (see models_in)."""
	return models_in(group_lines(ocr_boxes(image_bytes)))


# Parsing ------------------------------------------------------------------------------------------


def normalize(text):
	"""Text without case and separators, to compare model names ("MS-400" = "ms 400")."""
	return re.sub(r"[\s\-_./]", "", (text or "").lower())


def v_overlap(a, b):
	"""How much two boxes overlap vertically, as a share of the lower one's height."""
	top, bottom = max(a["y0"], b["y0"]), min(a["y1"], b["y1"])
	height = min(a["y1"] - a["y0"], b["y1"] - b["y0"]) or 1
	return max(0.0, bottom - top) / height


def center_x(b):
	return (b["x0"] + b["x1"]) / 2


def center_y(b):
	return (b["y0"] + b["y1"]) / 2


def group_lines(boxes):
	"""Group boxes into lines: boxes that overlap vertically by half or more, left to right."""
	lines = []
	for box in sorted(boxes, key=center_y):
		for line in lines:
			if any(v_overlap(box, other) >= 0.5 for other in line):
				line.append(box)
				break
		else:
			lines.append([box])
	for line in lines:
		line.sort(key=lambda b: b["x0"])
	lines.sort(key=lambda line: min(b["y0"] for b in line))
	return lines


def join_parts(parts):
	"""Join pieces of one wrapped cell: no space between a number cut in two, else one space."""
	text = ""
	for part in parts:
		if not text:
			text = part
		elif re.search(r"[\d×x*]$", text) and re.match(r"^\d", part):
			text += part
		else:
			text += " " + part
	return text


def header_of(index, model_boxes, x, name):
	"""Where to read: the header line, the label column's right edge, the column's x, the model."""
	return {"index": index, "label_limit": min(b["x0"] for b in model_boxes) - 4, "x": x, "name": name}


def find_header(lines, model):
	"""Find the column of `model` (see header_of), or None. One header line ("MS 400 | MS 500"), or
	two ("JVTC | JVTM" over "1000", see find_two_line_header)."""
	wanted = normalize(model)
	if wanted:
		# exact match first, then a cell that contains the model name
		for match in (lambda text: normalize(text) == wanted, lambda text: wanted in normalize(text)):
			for i, line in enumerate(lines):
				for box in line:
					if match(box["text"]):
						# the model columns: the boxes right of the label (all but the line's first)
						models = line[1:] if len(line) > 1 and line[0] is not box else line
						return header_of(i, models, center_x(box), box["text"])
		# never read another column instead of the one asked for
		return find_two_line_header(lines, model)
	# no model asked: the first line with a label and two or more cells right of it
	for i, line in enumerate(lines):
		if len(line) >= 3:
			return header_of(i, line[1:], center_x(line[1]), line[1]["text"])
	return None


def find_two_line_header(lines, model):
	"""A model named by two header lines, e.g. "JVTC 1000": a line of sizes ("1000 | 1200"), each
	spanning sub-columns named on the line above or below ("JVTC | JVTM").
	- The size (the part with digits) must match a header cell exactly: "1000" never matches "2000".
	- The series (the other parts) is matched loosely (difflib), because OCR reads small header text
	  badly ("JTC", "JNTC" for JVTC): 0.6 to know the line of series names, 0.8 to pick a cell.
	- The column read is the series cell inside the size's span; when OCR did not read that cell,
	  the middle of the size cell, where values shared by the whole size are written."""
	parts = [p for p in re.split(r"[\s\-_/]+", model.strip()) if p]
	sizes = [normalize(p) for p in parts if re.search(r"\d", p)]
	series = normalize("".join(p for p in parts if not re.search(r"\d", p)))
	if len(sizes) != 1 or not series:
		return None
	similar = lambda text: SequenceMatcher(None, series, normalize(text)).ratio()
	for i, line in enumerate(lines):
		for k, size_box in enumerate(line):
			if normalize(size_box["text"]) != sizes[0]:
				continue
			# the size cell's span: halfway to its neighbours on the line
			centers = [center_x(b) for b in line]
			left = (centers[k - 1] + centers[k]) / 2 if k > 0 else float("-inf")
			right = (centers[k] + centers[k + 1]) / 2 if k + 1 < len(line) else float("inf")
			for j in (i - 1, i + 1):
				if not 0 <= j < len(lines) or not any(similar(b["text"]) >= 0.6 for b in lines[j]):
					continue  # not the line of series names
				# 0.8 to pick a sub-column: "JVTC" and "JVTM" are 0.75 alike, a misread "JTC" 0.86
				subs = [b for b in lines[j] if left <= center_x(b) <= right and similar(b["text"]) >= 0.8]
				x = center_x(max(subs, key=lambda b: similar(b["text"]))) if subs else centers[k]
				return header_of(max(i, j), line + lines[j], x, " ".join(parts).upper())
	return None


def has_digit(text):
	return bool(re.search(r"\d", text))


def has_letter(text):
	return bool(re.search(r"[^\W\d_]", text))


def header_lines(lines):
	"""(index of the header line, index of a second header line or None), or None. The header is
	the first line of three or more cells. A second line goes with it when one line holds only
	names (letters, no digits: "JVTC | JVTM") and the other only numbers ("1000 | 1200"), with
	more names than numbers (each number spans several sub-columns)."""
	for i, line in enumerate(lines):
		if len(line) >= 3:
			break
	else:
		return None
	if i + 1 < len(lines) and len(lines[i + 1]) >= 2:
		a, b = [x["text"] for x in lines[i]], [x["text"] for x in lines[i + 1]]
		names = lambda cells: all(has_letter(t) and not has_digit(t) for t in cells)
		numbers = lambda cells: all(has_digit(t) and not has_letter(t) for t in cells)
		if (names(a) and numbers(b) and len(a) > len(b)) or (numbers(a) and names(b) and len(b) > len(a)):
			return i, i + 1
	return i, None


def models_in(lines):
	"""Model names found in the header. One header line: its cells, without the label cell at the
	left ("Project"). Two lines: every series with every number, in the picture's order
	("JVTC 1000", "JVTM 1000", "JVTC 1200", ...). The series names are the same in every number's
	span, so each position takes the spelling OCR gave most often (one misread "SVTTM" among four
	"JVTM" does not count)."""
	header = header_lines(lines)
	if not header:
		return []
	i, j = header
	line = lines[i]
	if j is None:
		cells = line
		below = lines[i + 1] if i + 1 < len(lines) else []
		# the first cell is the label column's when the rows below start at the same place
		if below and len(below) >= 2 and abs(below[0]["x0"] - line[0]["x0"]) < 15:
			cells = line[1:]
		return list(dict.fromkeys(b["text"] for b in cells))

	names, numbers = (lines[i], lines[j]) if not has_digit(lines[i][0]["text"]) else (lines[j], lines[i])
	centers = [center_x(b) for b in numbers]
	spans = []
	for k, number in enumerate(numbers):
		left = (centers[k - 1] + centers[k]) / 2 if k > 0 else float("-inf")
		right = (centers[k] + centers[k + 1]) / 2 if k + 1 < len(numbers) else float("inf")
		spans.append([b["text"] for b in names if left <= center_x(b) <= right])
	width = max((len(span) for span in spans), default=0)
	series = []
	for position in range(width):
		votes = Counter(span[position] for span in spans if position < len(span))
		series.append(votes.most_common(1)[0][0])
	return [f"{name} {number['text']}" for number in numbers for name in series]


def parse_boxes(boxes, model=""):
	"""Rebuild the specification lines from OCR boxes; see the module docstring."""
	if not boxes:
		return {"item_code": "", "item_description": "", "specifications": []}
	lines = group_lines(boxes)
	header = find_header(lines, model)
	if not header and normalize(model):
		frappe.throw(
			_("The model {0} was not found in the picture. Models found: {1}. Type one of them, or leave Model name empty for a picture of one machine.").format(
				model, ", ".join(models_in(lines)) or _("none")
			),
			title=_("Model not found"),
		)
	if not header:
		return parse_simple(lines)

	header_index, label_limit, column_x, model_name = header["index"], header["label_limit"], header["x"], header["name"]

	specs = []
	# Text above the header (a note like "Machining taper is: 0° -12°") is kept when it has a colon.
	for line in lines[:header_index]:
		for box in line:
			if ":" in box["text"]:
				specs.append({"label": "", "values": [box["text"]], "heading": False})

	# A wrapped line sits right under the line before it; text further down (a watermark such as
	# "Activate Windows", a footer) is not part of the table.
	heights = sorted(b["y1"] - b["y0"] for b in boxes)
	line_height = heights[len(heights) // 2]
	previous_bottom = max(b["y1"] for b in lines[header_index])

	rows = []  # each: {"label": [parts], "lines": [[value boxes of one line], ...]}
	for line in lines[header_index + 1 :]:
		top = min(b["y0"] for b in line)
		gap = top - previous_bottom
		if gap > 1.5 * line_height:
			break  # a gap: the table has ended
		labels = [b for b in line if center_x(b) < label_limit]
		values = [b for b in line if center_x(b) >= label_limit]
		# A wrapped line touches the line above. A value line that does not is no part of the cell
		# above (e.g. the "Activate Windows" watermark 10 px under the table) and is left out; a
		# label line that does not cannot be a wrapped label, so it is a heading.
		spaced = gap > 0.4 * line_height
		if values and not labels and spaced:
			continue
		previous_bottom = max(b["y1"] for b in line)
		label_text = join_parts([b["text"] for b in labels])
		if labels and values:
			rows.append({"label": [label_text], "lines": [values]})
		elif labels:
			previous = rows[-1] if rows else None
			# A heading starts with a capital letter; a wrapped label goes on with lower case, a
			# bracket or a digit ("Working stroke Z axis" + "(mm)", "Capacity of working fluid" + "(L)").
			continues = (
				previous
				and not spaced
				and (not label_text[:1].isupper() or previous["label"][-1].lower().endswith(CONTINUES_AFTER))
			)
			if continues:
				previous["label"].append(label_text)
			else:
				rows.append({"label": [label_text], "lines": [], "heading": True})
		elif values and rows:
			rows[-1]["lines"].append(values)

	for row in rows:
		label = join_parts(row["label"]).rstrip(" :")
		if row.get("heading") and not row["lines"]:
			specs.append({"label": label, "values": [], "heading": True})
			continue
		parts = []
		for value_boxes in row["lines"]:
			# every model column takes the nearest value box of this line (merged cells span)
			nearest = min(value_boxes, key=lambda b: abs(center_x(b) - column_x))
			# a lone dot / bullet in a cell means "not available"
			parts.append("-" if nearest["text"] in (".", "•", "·") else nearest["text"])
		specs.append({"label": label, "values": [join_parts(parts)], "heading": False})

	return {
		"item_code": model_name,
		"item_description": model_name,
		"specifications": [to_line(s) for s in specs if s["label"] or s["values"]],
	}


def parse_simple(lines):
	"""A sheet without model columns: each line is "first box : the rest of the line"."""
	specs = []
	for line in lines:
		texts = [b["text"] for b in line]
		if len(texts) == 1:
			text = texts[0]
			# a short line in its own without a colon is taken as a heading
			heading = ":" not in text and len(text) <= 40
			specs.append({"label": text, "values": [], "heading": heading})
		else:
			specs.append({"label": texts[0].rstrip(" :"), "values": [" ".join(texts[1:])], "heading": False})
	return {"item_code": "", "item_description": "", "specifications": [to_line(s) for s in specs]}


def to_line(spec):
	"""{label, values, heading} -> {specification, highlight}, the shape of the AI reader."""
	value = " ".join(v for v in spec["values"] if v)
	if spec["label"] and value:
		text = f"{spec['label']} : {value}"
	else:
		text = spec["label"] or value
	return {"specification": text, "highlight": 1 if spec["heading"] else 0}
