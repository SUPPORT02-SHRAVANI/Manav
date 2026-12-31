# Copyright (c) 2026, milind and contributors
# For license information, please see license.txt

"""Image to Item: reads a picture of a machine's specification sheet / catalog page / brochure and
returns the item code, a description and the specification lines for the Quotation Item Master
form.

Working: the "Image to Item" button of the Quotation Item Master form (quotation_item_master.js)
uploads the picture and calls read_item_image() with its file URL. The picture is sent to OpenAI's
model in one request. The answer has a fixed JSON shape (Structured Outputs): item_code,
item_description and a list of specifications, each written "label : value" like the catalog
items (catalog_import.py), with a flag for heading lines that print bold. Nothing is saved here:
the form copies the answer into its fields and the user checks it and saves.

When the picture is a table of several models (one column per model), `model` names the column
to read; empty = the first model.

Setup: the same OpenAI key, model and reasoning effort as Draft with AI and the visiting card
reader (get_ai_settings in quotation_agent.py: Manav AI Settings, else site_config). The key is
never in the code. The picture leaves the server: it is sent to OpenAI, and every read is paid for
on that key.

Created: 2026-12-12, the user asked for a button that turns a picture of the specifications into
the Item Master's Standard Specifications.

CHANGE NOTE
Date: 2026-12-12
Change: read_item_image takes `doctype` (Quotation Item Master or Item) and checks the user's
permission on that doctype; the button is shared by both forms and the Item list
(public/js/image_to_item.js).
Reason: The user asked for the same button on the Item form and the Item list.

CHANGE NOTE
Date: 2026-12-12
Change: INSTRUCTIONS: a value in a merged cell spanning several model columns is read for each of
those models; a label wrapped over two lines is one label.
Reason: The user's first sheet (MS 400 - MS 700 wire-cut table) has such merged cells and labels.

CHANGE NOTE
Date: 2026-12-12
Change: An unexpected error (not a frappe.throw message) is saved in Error Log, titled "Image to
Item", and shown to the user as a readable message instead of a bare server error. The dialog
shows every error in a red box (image_to_item.js).
Reason: The user got an error whose message was not visible.

CHANGE NOTE
Date: 2026-12-12
Change: read_item_image returns {"error": message} for an expected failure (frappe.throw /
permission) instead of raising it; the work is in _read_item_image.
Reason: On manav.local (bench start, developer mode) Frappe prints the traceback of every raised
error to the terminal (frappe.errprint); that terminal's pipe was broken, so the print itself
failed (BrokenPipeError) and the user got a bare HTTP 500 that hid the real message. A returned
error needs no print, so the message reaches the dialog in any case.

CHANGE NOTE
Date: 2026-12-12
Change: Before the picture is sent, the model in Manav AI Settings is checked at OpenAI
(check_openai_model in quotation_agent.py); a missing or shut-down model gives a clear message
naming it. When the real call is refused with 404, the cached "model exists" answer is dropped.
Reason: gpt-5-mini was shut down by OpenAI; the user asked that the model is checked first.

CHANGE NOTE
Date: 2026-12-12
Change: For the Item form / list the answer also has existing_items: Items whose code equals the
code read, compared without case, spaces, hyphens, dots, underscores and slashes ("MS 400" finds
"MS-400"), so the user can fill the existing item instead of making a duplicate.
Reason: The user read the MS 400 sheet from the Item list and got a new item "MS 400" although
"MS-400" was already there (made by catalog_import.py).

CHANGE NOTE
Date: 2026-12-12
Change: `reader` argument: "offline" (default) reads the picture on this server with RapidOCR and
our own table logic (spec_ocr.py), with no API key, model check or cost; "ai" is the OpenAI read
as before. read_image returns the picture's bytes and type; the data URL is made only for AI.
Reason: The user asked to read the picture with our own logic instead of the API.

CHANGE NOTE
Date: 2026-12-12
Change: detect_image_models(): the models found in the picture's header (spec_ocr.detect_models,
offline, free), for the dialog's Model name dropdown. Same permission check as read_item_image;
errors are returned as {"error"} for the same reason.
Reason: The user asked for a dropdown of the models detected in the picture.

CHANGE NOTE
Date: 2026-12-31
Change: read_with_ai / call_openai take an optional `task` (question, instructions, answer schema and
cleaning), so sub_item_image.py uses the same checks and call for a picture of sub-items. Without
it they read specifications as before.
Reason: The user asked for a button that reads the sub-items from an image.
"""

import base64
import json
import mimetypes

import frappe
import requests
from frappe import _
from frappe.utils import strip_html_tags

from manav.manav.quotation_agent import OPENAI_URL, check_openai_model, forget_openai_model, get_ai_settings
from manav.manav.spec_ocr import detect_models, read_specifications
from manav.manav.visiting_card import IMAGE_TYPES, MAX_IMAGE_BYTES

# Frappe stops a web request after 120 seconds (gunicorn timeout); a long sheet takes the model
# longer than a visiting card.
REQUEST_TIMEOUT = 90

# The forms that have the button; the user needs create or write on the one the call comes from.
ALLOWED_DOCTYPES = ("Quotation Item Master", "Item")

# A sheet longer than this is cut, so a bad answer cannot flood the table.
MAX_SPECIFICATIONS = 80

SCHEMA = {
	"type": "object",
	"properties": {
		"item_code": {
			"type": "string",
			"description": "The model name / number of the machine as printed (e.g. MS 400), '' if none.",
		},
		"item_description": {
			"type": "string",
			"description": "A short title of the item: the kind of machine and its model, e.g. 'CNC EDM Machine MS 400'.",
		},
		"specifications": {
			"type": "array",
			"items": {
				"type": "object",
				"properties": {
					"specification": {
						"type": "string",
						"description": "One line: 'Label : value with unit', or a heading on its own.",
					},
					"highlight": {
						"type": "boolean",
						"description": "true only for a heading / group title line (printed bold).",
					},
				},
				"required": ["specification", "highlight"],
				"additionalProperties": False,
			},
		},
	},
	"required": ["item_code", "item_description", "specifications"],
	"additionalProperties": False,
}

INSTRUCTIONS = """You read pictures of machine specification sheets, catalog pages and brochures for Manav Marketing, an Indian dealer of machine tools, and turn them into the standard specification lines of a quotation item.
Rules:
- Copy the values exactly as printed, with their units; do not guess, convert or invent anything. Skip what cannot be read.
- Write every specification as one line "Label : value", e.g. "Table Size : 600 x 400 mm" or "X / Y / Z Travel : 400 / 300 / 300 mm".
- Keep the order of the picture. When the sheet groups the rows under headings (e.g. "Machine", "Generator"), give each heading as its own line with highlight true; every other line has highlight false.
- When the picture is a table with several models (one column per model), read only the column of the requested model (or the first model when none is requested), and put that model in item_code. A value written once across several model columns (a merged cell) belongs to every model it spans; include it for the requested model.
- A label cell wrapped over two lines is one label (e.g. "X and Y axis stroke of worktable").
- List features printed as bullet points as lines of their own (no "Label :" needed).
- Leave out prices, addresses, phone numbers, logos and marketing slogans.
- If the picture holds no specifications, return empty strings and an empty list."""


@frappe.whitelist(methods=["POST"])
def read_item_image(file_url, model=None, doctype="Quotation Item Master", reader="offline"):
	"""Return {item_code, item_description, specifications: [{specification, highlight}]} read from
	the picture at `file_url`, or {"error": message} when it could not be read. `reader`: "offline"
	(RapidOCR on this server, free) or "ai" (OpenAI, paid). Only a user who may create or change
	`doctype` (Quotation Item Master or Item) can use it."""
	try:
		return _read_item_image(file_url, model, doctype, reader)
	except (frappe.ValidationError, frappe.PermissionError) as e:
		# Returned, not raised: a raised error makes Frappe print its traceback (developer mode),
		# which fails when the server's terminal is gone and hides the message (see CHANGE NOTE).
		# The msgprint queued by frappe.throw is dropped, so the message is not shown twice.
		frappe.local.message_log = []
		message = strip_html_tags(str(e)).strip()
		return {"error": message or _("The picture could not be read.")}


@frappe.whitelist(methods=["POST"])
def detect_image_models(file_url, doctype="Quotation Item Master"):
	"""{"models": [names]} found in the picture's header (offline OCR, the result is cached for the
	read that follows), or {"error": message}. An empty list: no model columns (one machine)."""
	try:
		check_access(file_url, doctype)
		content, _media_type = read_image(file_url)
		return {"models": detect_models(content)}
	except (frappe.ValidationError, frappe.PermissionError) as e:
		frappe.local.message_log = []
		return {"error": strip_html_tags(str(e)).strip() or _("The picture could not be read.")}
	except Exception as e:
		frappe.log_error(title="Image to Item: detect models")
		return {"error": _("Finding the models failed: {0}: {1}. The details are in Error Log.").format(type(e).__name__, e)}


def check_access(file_url, doctype):
	"""Only the forms with the button, for a user who may create or change that doctype."""
	if doctype not in ALLOWED_DOCTYPES:
		frappe.throw(_("Image to Item is not available for {0}.").format(doctype))
	if not (frappe.has_permission(doctype, "create") or frappe.has_permission(doctype, "write")):
		frappe.throw(_("You are not allowed to create or change {0}.").format(_(doctype)), frappe.PermissionError)
	if not file_url:
		frappe.throw(_("Upload a picture first."))


def _read_item_image(file_url, model, doctype, reader):
	"""The work of read_item_image; problems are raised with frappe.throw."""
	check_access(file_url, doctype)

	content, media_type = read_image(file_url)
	model = (model or "").strip()
	try:
		if reader == "ai":
			result = read_with_ai(content, media_type, model)
		else:
			# our own reading on this server: OCR + table logic, same answer shape as the AI
			result = clean_answer(read_specifications(content, model))
		result["existing_items"] = find_existing_items(result["item_code"]) if doctype == "Item" else []
		return result
	except (frappe.ValidationError, frappe.PermissionError):
		# our own messages (frappe.throw) already say what is wrong
		raise
	except Exception as e:
		# anything else: keep the traceback in Error Log and tell the user in plain words
		frappe.log_error(title="Image to Item")
		frappe.throw(
			_("Image to Item failed: {0}: {1}. The details are in Error Log.").format(type(e).__name__, e),
			title=_("Picture not read"),
		)


def read_with_ai(content, media_type, model, task=None):
	"""The OpenAI read: key and model checked first, then the picture is sent as a data URL. `task`:
	see call_openai."""
	settings = get_ai_settings()
	if not settings["api_key"]:
		frappe.throw(
			_("The OpenAI key is not set for this site. A System Manager can enter it in Manav AI Settings."),
			title=_("OpenAI key missing"),
		)
	# Is the model there at all? Checked before the picture is uploaded to OpenAI (cached for hours).
	problem = check_openai_model(settings["api_key"], settings["model"])
	if problem:
		frappe.throw(problem["message"], title=_("Model not available"))
	data_url = f"data:{media_type};base64,{base64.standard_b64encode(content).decode('ascii')}"
	return call_openai(settings, data_url, model, task)


def read_image(file_url):
	"""Check the uploaded picture (permission, type, size); returns (bytes, media type)."""
	file_name = frappe.db.get_value("File", {"file_url": file_url}, "name")
	if not file_name:
		frappe.throw(_("The picture was not found. Upload it again."))
	file_doc = frappe.get_doc("File", file_name)
	# File's own permission check: the uploader, or someone who may read the document it is attached to
	file_doc.check_permission("read")

	media_type = mimetypes.guess_type(file_doc.file_name or file_doc.file_url or "")[0]
	if media_type not in IMAGE_TYPES:
		frappe.throw(_("The file has to be a picture (JPEG, PNG, GIF or WebP). For a PDF, take a screenshot of the page."))
	content = file_doc.get_content()
	# get_content returns text when the bytes happen to decode as text; a picture never does.
	if not isinstance(content, bytes):
		frappe.throw(_("The file is not a picture."))
	if len(content) > MAX_IMAGE_BYTES:
		frappe.throw(_("The picture is larger than 8 MB. Crop it to the specifications."))
	return content, media_type


def call_openai(settings, data_url, model, task=None):
	"""One Chat Completions call with the picture; returns the cleaned answer. API errors are shown
	with OpenAI's own message (never the key). `task` {ask, instructions, name, schema, clean} asks
	for something else than the specifications (sub_item_image.py)."""
	task = task or {
		"ask": "Read the specifications in this picture.",
		"instructions": INSTRUCTIONS,
		"name": "item_specifications",
		"schema": SCHEMA,
		"clean": clean_answer,
	}
	ask = task["ask"]
	if model:
		ask += f" Read only the model: {model}."
	body = {
		"model": settings["model"],
		"messages": [
			{"role": "system", "content": task["instructions"]},
			{
				"role": "user",
				"content": [
					{"type": "text", "text": ask},
					# "high" detail so the small print of a spec table is read
					{"type": "image_url", "image_url": {"url": data_url, "detail": "high"}},
				],
			},
		],
		"response_format": {
			"type": "json_schema",
			"json_schema": {"name": task["name"], "strict": True, "schema": task["schema"]},
		},
	}
	if settings["effort"]:
		body["reasoning_effort"] = settings["effort"]

	title = _("Picture not read")
	try:
		response = requests.post(
			OPENAI_URL,
			headers={"Authorization": f"Bearer {settings['api_key']}"},
			json=body,
			timeout=REQUEST_TIMEOUT,
		)
	except requests.RequestException as e:
		frappe.throw(_("OpenAI could not be reached: {0}").format(e), title=title)

	if response.status_code != 200:
		if response.status_code == 404:
			# the model went away since it was checked: look it up again next time
			forget_openai_model(settings["api_key"], settings["model"])
		try:
			detail = response.json().get("error", {}).get("message")
		except ValueError:
			detail = None
		frappe.throw(_("OpenAI answered {0}: {1}").format(response.status_code, detail or response.reason), title=title)

	message = response.json()["choices"][0]["message"]
	if message.get("refusal"):
		frappe.throw(_("The AI declined to read this picture: {0}").format(message["refusal"]), title=title)
	try:
		answer = json.loads(message.get("content") or "{}")
	except ValueError:
		frappe.throw(_("The AI's answer could not be read. Try again."), title=title)
	return task["clean"](answer)


def normalize_code(code):
	"""An item code without case and separators: "MS-400", "ms 400" and "MS.400" are all "ms400"."""
	return "".join(ch for ch in (code or "").lower() if ch not in " -_./")


def find_existing_items(item_code):
	"""Up to 5 Items (name, item_name) whose code is item_code without case and separators; only
	those the user may read (frappe.get_list applies permissions)."""
	wanted = normalize_code(item_code)
	if not wanted:
		return []
	# The same normalising in SQL: lower case, and the separators of normalize_code removed.
	expr = "lower(`tabItem`.name)"
	for ch in " -_./":
		expr = f"replace({expr}, '{ch}', '')"
	names = frappe.db.sql(f"select name from `tabItem` where {expr} = %s limit 5", (wanted,), pluck=True)
	if not names:
		return []
	return frappe.get_list("Item", filters={"name": ["in", names]}, fields=["name", "item_name"], limit=5)


def clean_answer(answer):
	"""Only the known keys, trimmed; empty spec lines dropped; at most MAX_SPECIFICATIONS lines. The
	child field is Data (140 characters), so a longer line is cut there."""
	specs = []
	for row in answer.get("specifications") or []:
		if not isinstance(row, dict):
			continue
		text = " ".join(str(row.get("specification") or "").split())[:140]
		if text:
			specs.append({"specification": text, "highlight": 1 if row.get("highlight") else 0})
	return {
		"item_code": str(answer.get("item_code") or "").strip(),
		"item_description": str(answer.get("item_description") or "").strip(),
		"specifications": specs[:MAX_SPECIFICATIONS],
	}
