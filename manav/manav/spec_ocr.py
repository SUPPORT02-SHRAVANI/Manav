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

CHANGE NOTE
Date: 2026-12-31
Change: Two header lines joined by a tall cell beside them ("MODEL") are taken apart again
(split_header). The series names are read once more, cell by cell and three ways, and the spelling
found most often is used in every size (correct_names). A name belongs to a size by its place
under it (size_spans), so the label cell is never taken for a series.
Reason: On the user's JVTC/JVTM sheet the dropdown listed "JTC", "1000", "JNTM", "1200" instead of
"JVTC 1000", "JVTM 1000".

CHANGE NOTE
Date: 2026-12-31
Change: Two header lines: a value counts for the model asked only when its cell can reach that
column (value_for_column); one printed in the other sub-column does not. Then the picture itself is
looked at (look_at_cell): a dash, a dot or nothing gives "-", text that OCR did not read gives "?".
Reason: OCR often skips a "-", and JVTC then took JVTM's value (Spindle Speed 1500 instead of "-").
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
	# 2026-12-31: all steps named: the engine keeps the "one cell" mode of correct_names otherwise
	result = get_engine()(image, use_det=True, use_cls=True, use_rec=True)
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
	# 2026-12-31: "v2", so pictures cached by the older reading are read again
	cache_key = "manav:spec_ocr:v2:" + hashlib.sha256(image_bytes).hexdigest()
	cached = frappe.cache.get_value(cache_key)
	if cached is not None:
		return cached
	boxes = run_ocr(image_bytes)
	boxes = reread_header(image_bytes, boxes)
	boxes = correct_names(image_bytes, boxes)
	frappe.cache.set_value(cache_key, boxes, expires_in_sec=OCR_CACHE_SECONDS)
	return boxes


def reread_header(image_bytes, boxes):
	"""Replace the boxes of the header line(s) by an OCR of that strip enlarged 2x, when that finds
	at least as many cells. Without OpenCV / numpy the first reading is kept."""
	lines = split_header(group_lines(boxes))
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


def correct_names(image_bytes, boxes):
	"""Two header lines: one spelling for the series name at each place under a size ("JVTC" first,
	"JVTM" second). Every name cell is recognised again three ways as dark text on light, and the
	spelling with the highest total score over all sizes wins. A name that is not like the winner
	(another series under that size) keeps its own reading; a cell OCR missed is added."""
	lines = split_header(group_lines(boxes))
	header = header_lines(lines)
	if not header or header[1] is None:
		return boxes
	names, spans = size_spans(lines, header)
	width = max((len(span) for _size, span in spans), default=0)
	if not width:
		return boxes
	readings = {id(b): [(b["text"], 0.5)] for b in names}
	try:
		import cv2
		import numpy as np

		image = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_GRAYSCALE)
	except ImportError:
		image = None  # without OpenCV only the first readings vote
	if image is not None:
		for b in names:
			cell = image[max(0, int(b["y0"]) - 2) : int(b["y1"]) + 2, max(0, int(b["x0"]) - 6) : int(b["x1"]) + 6]
			if not cell.size:
				continue
			if np.median(cell) < 128:
				cell = 255 - cell  # white on a coloured band
			for scale, method in ((2, cv2.INTER_CUBIC), (3, cv2.INTER_CUBIC), (3, cv2.INTER_LINEAR)):
				big = cv2.cvtColor(cv2.resize(cell, None, fx=scale, fy=scale, interpolation=method), cv2.COLOR_GRAY2BGR)
				result = get_engine()(big, use_det=False, use_cls=False, use_rec=True)
				for text, score in zip(result.txts or [], result.scores or []):
					if has_letter(text) and not has_digit(text):
						readings[id(b)].append((" ".join(text.split()), float(score)))
	# where each place lies from the middle of its size, from the sizes with all their names read
	full = [(size, span) for size, span in spans if len(span) == width]
	offsets = [sum(center_x(span[p]) - center_x(size) for size, span in full) / len(full) for p in range(width)]
	at_place = [{} for _p in range(width)]  # place -> {size number: name box}
	for k, (size, span) in enumerate(spans):
		for b in span:
			place = min(range(width), key=lambda p: abs(center_x(b) - center_x(size) - offsets[p]))
			at_place[place][k] = b
	added = []
	for place, cells in enumerate(at_place):
		if not cells:
			continue
		votes = Counter()
		for b in cells.values():
			for text, score in readings[id(b)]:
				votes[text] += score
		winner = votes.most_common(1)[0][0]
		for b in cells.values():
			if any(SequenceMatcher(None, normalize(winner), normalize(t)).ratio() >= 0.5 for t, _score in readings[id(b)]):
				b["text"] = winner
		# a name OCR did not see at all is added at its place, when most sizes have all their names
		if 2 * len(full) > len(spans):
			sample = next(iter(cells.values()))
			half = (sample["x1"] - sample["x0"]) / 2
			for k, (size, _span) in enumerate(spans):
				if k not in cells:
					x = center_x(size) + offsets[place]
					added.append({"x0": x - half, "x1": x + half, "y0": sample["y0"], "y1": sample["y1"], "text": winner})
	return boxes + added


def read_specifications(image_bytes, model=""):
	"""Read the picture and return {item_code, item_description, specifications}."""
	return parse_boxes(ocr_boxes(image_bytes), model, image_bytes)


def detect_models(image_bytes):
	"""The model names in the picture's header, for the dialog's dropdown (see models_in)."""
	return models_in(split_header(group_lines(ocr_boxes(image_bytes))))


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


def split_header(lines):
	"""The lines, with a header line that is really two lines taken apart: a tall cell beside them
	("MODEL", next to "JVTC | JVTM" over "1000") touches both, so group_lines joined them. The
	tall cell becomes a line of its own."""
	for i, line in enumerate(lines):
		if len(line) >= 3:
			break
	else:
		return lines
	first, last = min(line, key=center_y), max(line, key=center_y)
	if v_overlap(first, last) >= 0.5:
		return lines  # one line
	upper = [b for b in line if v_overlap(b, first) >= 0.5 and v_overlap(b, last) < 0.5]
	lower = [b for b in line if v_overlap(b, last) >= 0.5 and v_overlap(b, first) < 0.5]
	tall = [b for b in line if b not in upper and b not in lower]
	parts = [tall, upper, lower] if tall else [upper, lower]
	split = lines[:i] + parts + lines[i + 1 :]
	# only names over numbers (or numbers over names) are two header lines; else leave it as it was
	header = header_lines(split)
	return split if header and header[1] is not None else lines


def size_spans(lines, header):
	"""For two header lines: (all name boxes, [(size box, [name boxes under / over that size])]).
	A size reaches halfway to its neighbours. The first reaches no further left than the distance to
	the second, so a label cell at the far left is under no size; the last has no limit at the
	right."""
	i, j = header
	names, sizes = (lines[i], lines[j]) if not has_digit(lines[i][0]["text"]) else (lines[j], lines[i])
	centers = [center_x(b) for b in sizes]
	spans = []
	for k, size in enumerate(sizes):
		if k > 0:
			left = (centers[k - 1] + centers[k]) / 2
		else:
			left = 2 * centers[0] - centers[1] if len(centers) > 1 else float("-inf")
		right = (centers[k] + centers[k + 1]) / 2 if k + 1 < len(sizes) else float("inf")
		spans.append((size, [b for b in names if left <= center_x(b) <= right]))
	return [b for _size, span in spans for b in span], spans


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


def header_of(index, model_boxes, x, name, columns=None, per_size=1):
	"""Where to read: the header line, the label column's right edge, the column's x, the model;
	`columns`: the middles of all sub-columns and `per_size`: how many a size has, only for two header
	lines (value_for_column)."""
	return {"index": index, "label_limit": min(b["x0"] for b in model_boxes) - 4, "x": x, "name": name, "columns": columns, "per_size": per_size}


def value_for_column(value_boxes, x, columns, per_size):
	"""The value box of one table line that counts for the column at `x`, or None when the values
	belong to other columns. `columns`: the middles of all sub-columns, left to right; `per_size`: how
	many sub-columns a size has (JVTC and JVTM: 2).
	- Text over our column, or nearest to it, is taken, but not when it stands in the middle of another
	  sub-column (JVTM's "1500" is not JVTC's).
	- A merged cell has its text in the middle, so it reaches as far to one side as to the other: not
	  past the table's edge ("Optional" under 1500-2000 is not for 1000), nor into the cell of the next
	  value, which is one sub-column wide when it stands in one, else at least one size wide."""
	spacing = (columns[-1] - columns[0]) / (len(columns) - 1)
	in_sub_column = lambda b: any(abs(center_x(b) - c) <= 0.25 * spacing for c in columns)

	def reaches(box):
		if box["x0"] <= x <= box["x1"]:
			return True
		middle = center_x(box)
		others = [b for b in value_boxes if b["x0"] >= box["x1"] or b["x1"] <= box["x0"]]
		# with 3, 5... sub-columns the middle of a size is a sub-column too: then only when a value
		# stands beside it
		beside = any(abs(center_x(b) - middle) <= 1.25 * spacing for b in others)
		if in_sub_column(box) and abs(middle - x) > 0.5 * spacing and (per_size % 2 == 0 or beside):
			return False
		reach = min(middle - (columns[0] - spacing / 2), columns[-1] + spacing / 2 - middle)
		for other in others:
			other_half = spacing / 2 if in_sub_column(other) else spacing * per_size / 2
			reach = min(reach, abs(center_x(other) - middle) - other_half)
		return abs(middle - x) <= reach + 0.25 * spacing

	# the nearest value that reaches our column; a wide merged cell may have its text further away
	for box in sorted(value_boxes, key=lambda b: abs(center_x(b) - x)):
		if reaches(box):
			# values right under each other (two table lines joined by a tall unit cell): the upper one
			return min((b for b in value_boxes if b["x0"] < box["x1"] and b["x1"] > box["x0"]), key=center_y)
	return None


def look_at_cell(image, x, spacing, y0, y1):
	"""What the picture shows at a cell for which OCR gave no value: "-" for a dash, a dot or an empty
	cell, "?" for anything taller (text that was not read; the user fills it in). `image`: gray
	picture or None."""
	if image is None:
		return "?"
	import numpy as np

	# a little inside the cell, so its border lines do not count
	cell = image[int(y0) + 3 : int(y1) - 2, max(0, int(x - 0.4 * spacing)) : int(x + 0.4 * spacing)]
	if not cell.size:
		return "?"
	ink = np.abs(cell.astype(int) - int(np.median(cell))) > 60
	rows = np.flatnonzero(ink.any(axis=1))
	height = rows[-1] - rows[0] + 1 if len(rows) else 0
	return "-" if height <= 0.35 * (y1 - y0) else "?"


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
				# 2026-12-31: a label cell left of the names ("MODEL") does not count as a model column
				header = header_lines(lines)
				names = size_spans(lines, header)[0] if header and set(header) == {i, j} else lines[j]
				columns = sorted(center_x(b) for b in names)
				per_size = max(1, round(len(columns) / len(line)))
				return header_of(max(i, j), line + names, x, " ".join(parts).upper(), columns if len(columns) > 1 else None, per_size)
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
	("JVTC 1000", "JVTM 1000", "JVTC 1200", ...)."""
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

	# 2026-12-31: each size with the names at its place (their spelling is settled in correct_names)
	_names, spans = size_spans(lines, header)
	return list(dict.fromkeys(f"{name['text']} {size['text']}" for size, span in spans for name in span))


def gray_image(image_bytes):
	"""The picture in gray for look_at_cell; None without a picture or OpenCV."""
	if not image_bytes:
		return None
	try:
		import cv2
		import numpy as np
	except ImportError:
		return None
	return cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_GRAYSCALE)


def parse_boxes(boxes, model="", image_bytes=None):
	"""Rebuild the specification lines from OCR boxes; see the module docstring. `image_bytes`: the
	picture, to look at cells OCR gave no value for (two header lines only)."""
	if not boxes:
		return {"item_code": "", "item_description": "", "specifications": []}
	lines = split_header(group_lines(boxes))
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

	columns = header["columns"]
	image = gray_image(image_bytes) if columns else None
	for row in rows:
		label = join_parts(row["label"]).rstrip(" :")
		if row.get("heading") and not row["lines"]:
			specs.append({"label": label, "values": [], "heading": True})
			continue
		parts = []
		for value_boxes in row["lines"]:
			if columns:
				# 2026-12-31: only a value whose cell reaches this model's column
				nearest = value_for_column(value_boxes, column_x, columns, header["per_size"])
				text = nearest["text"] if nearest else ""
				if len(text) <= 1 and text not in (".", "•", "·", "-"):
					# no value, or a lone character, which is often a misread dash: the picture decides
					y0, y1 = min(b["y0"] for b in value_boxes), max(b["y1"] for b in value_boxes)
					seen = look_at_cell(image, column_x, (columns[-1] - columns[0]) / (len(columns) - 1), y0, y1)
					parts.append(text if seen == "?" and text.isascii() and text.isalnum() else seen)
					continue
			else:
				# every model column takes the nearest value box of this line (merged cells span)
				nearest = min(value_boxes, key=lambda b: abs(center_x(b) - column_x))
			# a lone dot / bullet in a cell means "not available"
			parts.append("-" if nearest["text"] in (".", "•", "·") else nearest["text"])
		if len(parts) > 1:
			parts = [part for part in parts if part != "-"] or ["-"]  # one "-" for a wrapped row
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
