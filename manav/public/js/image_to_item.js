// Copyright (c) 2026, milind and contributors
// For license information, please see license.txt

// "Image to Item" button on the Item form and on the Quotation Item Master form (loaded through
// `doctype_js` in hooks.py for both).
//
// Working: the dialog takes a picture of a spec sheet / catalog page / brochure, an optional model
// (for a table of several models) and, when the form already has specifications, Replace or Add
// below. manav.manav.item_image_reader.read_item_image sends the picture to OpenAI and returns
// item_code, item_description and specification lines ("Label : value", headings flagged bold).
// The answer is copied into the form; nothing is saved, the user checks it and saves.
//   Quotation Item Master: rows of the Standard Specifications table (heading -> Bold ticked);
//     Item Code and Item Description only when empty.
//   Item: the Description (labelled "Standard Accessories", the field the prints read) becomes a
//     title line and a bullet list, the same form as catalog_import.py writes; a heading is a bold
//     point, which the prints show bold (macro describe). Item Code and Item Name only on a new
//     item when empty. Specifications (custom_specifications) is hidden since 2026-11-02, so it is
//     not used.
// The button is shown only to a user who may change the record (every read is paid on the key).
//
// Created: 2026-12-12, the user asked for an Image to Item button on Quotation Item Master and
// then on the Item form as well.
//
// CHANGE NOTE
// Date: 2026-12-12
// Change: The Item list also has the button (item_list.js; this file is loaded there through
// doctype_list_js too). From the list there is no record yet, so the picture is read and a new
// Item opens with Item Code, Item Name and the Description filled (new_item_from_image). The
// dialog is shared as window.manav_image_to_item.
// Reason: The user asked for the button beside "Sub-Items Tree" on the Item list.
//
// CHANGE NOTE
// Date: 2026-12-12
// Change: Every failure is shown in a red box inside the dialog, which stays open: the server's
// message (frappe.throw), an exception name, "no answer" (time-out / restart), "nothing found", or
// a browser error while filling the form (show_error, server_error_text). The Model field has a
// clearer label and an example.
// Reason: The user got an error but no message was visible.
//
// CHANGE NOTE
// Date: 2026-12-12
// Change: A failure without a JSON answer shows its HTTP status (0 = connection lost, 502/504 =
// time-out) instead of only "no answer" (no_answer_text; .fail on frappe.call's jQuery request).
// Reason: The first try on manav.local showed only "No answer from the server".
//
// CHANGE NOTE
// Date: 2026-12-12
// Change: An HTML error page (the Werkzeug debugger page of `bench start`) is read for its error
// title and the last lines of its traceback, shown in the red box (error_page_text).
// Reason: The next try showed "HTTP 500 without a message": the error escaped Frappe's handler, and
// was neither logged nor shown.
//
// CHANGE NOTE
// Date: 2026-12-12
// Change: The server returns {error: message} for an expected failure; it is shown in the red box.
// Reason: The 500 was a BrokenPipeError: Frappe could not print the traceback of a raised error to
// the closed bench start terminal, which hid every message (item_image_reader.py CHANGE NOTE).
//
// CHANGE NOTE
// Date: 2026-12-12
// Change: From the Item list: when an Item with the same code already exists (the server compares
// without case and separators, so "MS 400" finds "MS-400"), the user chooses to fill that item
// (it opens, then Replace / Add below for its Standard Accessories) or to create a new one anyway.
// A new Item opens in the full form (frappe.model.get_new_doc + set_route), not ERPNext's Quick
// Entry, which does not show the Description, so the lines read were not visible.
// Reason: The user got a new "MS 400" in Quick Entry although "MS-400" was already there.
//
// CHANGE NOTE
// Date: 2026-12-12
// Change: "Read with" in the dialog: Offline (default; RapidOCR and our table logic on the server,
// spec_ocr.py, free, the picture stays on the server) or AI (OpenAI, paid), sent as `reader`.
// Reason: The user asked to read the picture with our own logic instead of the API.
//
// CHANGE NOTE
// Date: 2026-12-12
// Change: Model name is a dropdown (Autocomplete; typing still works) of the models found in the
// picture: as soon as it is uploaded, detect_image_models reads it offline (the result is cached
// for the read). The model matching the form's item code is chosen, else the first one.
// Reason: The user asked for a dropdown of the models detected in the picture.
//
// CHANGE NOTE
// Date: 2026-12-31
// Change: A new, unsaved Item no longer has the button; a saved Item, the Item list and Quotation
// Item Master keep it.
// Reason: The user asked why it shows again inside a new item; the Item list already has it.

(function () {
	// hooks.py loads this file once per form; set the handlers up only once
	if (window.manav_image_to_item_loaded) return;
	window.manav_image_to_item_loaded = true;

	// Per form: what it already has, the model to suggest, and how the answer is copied in.
	const FORMS = {
		"Quotation Item Master": {
			has_specs: (frm) => (frm.doc.specifications || []).length > 0,
			model: (frm) => (frm.doc.item_code || "").trim(),
			fill: fill_quotation_item_master,
		},
		Item: {
			has_specs: (frm) => !!strip_html(frm.doc.description),
			model: (frm) => (frm.doc.item_code || frm.doc.name || "").trim(),
			fill: fill_item,
		},
	};

	Object.keys(FORMS).forEach((doctype) => {
		frappe.ui.form.on(doctype, {
			refresh(frm) {
				if (doctype === "Item") fill_pending_item(frm);
				if (!(frm.perm[0] && frm.perm[0].write)) return;
				// 2026-12-31: not on a new Item: the Item list's own button already makes one from a picture
				if (doctype === "Item" && frm.is_new()) return;
				frm.add_custom_button(__("Image to Item"), () =>
					open_dialog({
						doctype: frm.doctype,
						model: FORMS[doctype].model(frm),
						has_specs: FORMS[doctype].has_specs(frm),
						on_result: (data, replace) => FORMS[doctype].fill(frm, data, replace),
					})
				);
			},
		});
	});

	// Used by the Item list (item_list.js).
	window.manav_image_to_item = { new_item_from_image };

	// From the Item list: read the picture, then open a new Item with what was read.
	function new_item_from_image() {
		open_dialog({
			doctype: "Item",
			model: "",
			has_specs: false,
			on_result(data) {
				const existing = data.existing_items || [];
				if (existing.length) {
					choose_existing_item(data, existing);
					return "later";
				}
				open_new_item(data);
			},
		});
	}

	// What was read, waiting for the existing Item that is being opened (see fill_pending_item).
	let pending_fill = null;

	// The code read is already an Item: fill that one, or make a new item anyway.
	function choose_existing_item(data, existing) {
		const esc = frappe.utils.escape_html;
		const first = existing[0];
		const list = existing
			.map((r) => `<li><b>${esc(r.name)}</b>${r.item_name && r.item_name !== r.name ? " - " + esc(r.item_name) : ""}</li>`)
			.join("");
		const d = new frappe.ui.Dialog({
			title: __("Item already exists"),
			fields: [
				{
					fieldtype: "HTML",
					options: `<p>${__("The code read from the picture is {0}. These items already have this code:", [
						"<b>" + esc(data.item_code) + "</b>",
					])}</p><ul>${list}</ul><p>${__("Put the {0} specification lines into {1}, or create a new item anyway?", [
						(data.specifications || []).length,
						"<b>" + esc(first.name) + "</b>",
					])}</p>`,
				},
			],
			primary_action_label: __("Fill {0}", [first.name]),
			primary_action() {
				d.hide();
				pending_fill = { name: first.name, data };
				frappe.set_route("Form", "Item", first.name);
			},
			secondary_action_label: __("Create New Item"),
			secondary_action() {
				d.hide();
				open_new_item(data);
			},
		});
		d.show();
	}

	// When the existing Item opened from choose_existing_item is shown: ask Replace / Add below
	// when it already has Standard Accessories, then fill it. Nothing is saved.
	function fill_pending_item(frm) {
		if (!pending_fill || frm.is_new() || frm.doc.name !== pending_fill.name) return;
		const data = pending_fill.data;
		pending_fill = null;
		const count = (data.specifications || []).length;
		const done = (replace) => {
			fill_item(frm, data, replace);
			frappe.show_alert({ message: __("{0} specification lines filled. Check them and save.", [count]), indicator: "green" });
		};
		if (!strip_html(frm.doc.description)) return done(true);
		const d = new frappe.ui.Dialog({
			title: __("{0} already has Standard Accessories", [frm.doc.name]),
			fields: [
				{
					fieldname: "mode",
					fieldtype: "Select",
					label: __("The {0} lines read from the picture", [count]),
					options: [__("Replace"), __("Add below")].join("\n"),
					default: __("Replace"),
				},
			],
			primary_action_label: __("Fill"),
			primary_action(values) {
				d.hide();
				done(values.mode !== __("Add below"));
			},
		});
		d.show();
	}

	// A new Item in the full form (not Quick Entry, which hides the Description), filled with what
	// was read; the user completes Item Group etc. and saves.
	function open_new_item(data) {
		frappe.model.with_doctype("Item", () => {
			const doc = frappe.model.get_new_doc("Item");
			if (data.item_code) doc.item_code = data.item_code;
			if (data.item_description) doc.item_name = data.item_description;
			if ((data.specifications || []).length) {
				doc.description = description_html(data.item_description, data.specifications);
			}
			frappe.set_route("Form", "Item", doc.name);
		});
	}

	// The dialog. opts: doctype (for the permission check), model (suggested), has_specs (show
	// Replace / Add below), on_result(data, replace) to copy the answer in.
	function open_dialog(opts) {
		const dialog = new frappe.ui.Dialog({
			title: __("Image to Item"),
			fields: [
				{
					fieldname: "image",
					fieldtype: "Attach Image",
					label: __("Picture of the specifications"),
					reqd: 1,
					description: __("Spec sheet, catalog page or brochure (JPEG / PNG). For a PDF, upload a screenshot of the page."),
					// find the models as soon as the picture is there
					onchange: () => detect_models(dialog, opts),
				},
				{
					fieldname: "model",
					fieldtype: "Autocomplete",
					label: __("Model name (optional)"),
					options: [],
					// keep a typed name that is not in the list (Autocomplete would clear it)
					ignore_validation: 1,
					default: opts.model,
					placeholder: __("e.g. VF-2"),
					description: __("Upload the picture first: the models found in it are offered here. Leave empty for a picture of one machine."),
				},
				{
					fieldname: "reader",
					fieldtype: "Select",
					label: __("Read with"),
					options: [
						{ value: "offline", label: __("Offline (free, on this server)") },
						{ value: "ai", label: __("AI (OpenAI, paid)") },
					],
					default: "offline",
					description: __("Offline reads tables and lists of specifications. Use AI for brochures or pictures the offline reader gets wrong."),
				},
				{
					fieldname: "mode",
					fieldtype: "Select",
					label: __("Specifications already in the item"),
					options: [__("Replace"), __("Add below")].join("\n"),
					default: __("Replace"),
					hidden: opts.has_specs ? 0 : 1,
				},
				// the error of the last try, in red, so it can be read without any popup
				{ fieldname: "error_box", fieldtype: "HTML" },
			],
			primary_action_label: __("Read Picture"),
			primary_action(values) {
				dialog.disable_primary_action();
				show_error(dialog, "");
				let finished = false;
				// frappe.call returns the jQuery request ($.ajax; no .finally): .always re-enables the
				// button, .fail shows the server's message or, when the answer is not JSON (time-out,
				// worker killed, connection lost), the HTTP status, so the cause can be told.
				const request = frappe.call({
					method: "manav.manav.item_image_reader.read_item_image",
					args: { file_url: values.image, model: values.model || "", doctype: opts.doctype, reader: values.reader || "offline" },
					freeze: true,
					freeze_message: values.reader === "ai" ? __("Reading the picture with AI. This can take up to a minute...") : __("Reading the picture..."),
					callback(r) {
						if (r.exc) {
							finished = true;
							return show_error(dialog, server_error_text(r));
						}
						try {
							const data = r.message || {};
							// an expected failure comes back as {error} (item_image_reader.py)
							if (data.error) {
								finished = true;
								return show_error(dialog, data.error);
							}
							const specs = data.specifications || [];
							if (!specs.length && !data.item_code && !data.item_description) {
								finished = true;
								show_error(dialog, __("No specifications were found in the picture. Check that it is a specification sheet, or try a sharper / larger screenshot."));
								return;
							}
							// on_result returns "later" when the user still has to choose (existing item)
							const later = opts.on_result(data, values.mode !== __("Add below")) === "later";
							finished = true;
							dialog.hide();
							if (!later) frappe.show_alert({
								message: __("{0} specification lines filled. Check them and save.", [specs.length]),
								indicator: "green",
							});
						} catch (e) {
							// an error in the browser while filling the form
							finished = true;
							console.error(e);
							show_error(dialog, __("The answer was read but could not be put into the form: {0}", [e.message || e]));
						}
					},
				});
				if (!request || !request.fail) return dialog.enable_primary_action();
				request.always(() => dialog.enable_primary_action());
				request.fail((xhr, text_status) => {
					if (finished) return;
					let data = null;
					try {
						data = JSON.parse(xhr.responseText);
					} catch (e) {
						// not JSON: a gateway / time-out page or no answer at all
					}
					show_error(dialog, data ? server_error_text(data) : no_answer_text(xhr, text_status));
				});
			},
		});
		dialog.show();
	}

	// Read the uploaded picture's header (offline) and offer its models in Model name.
	function detect_models(dialog, opts) {
		const url = dialog.get_value("image");
		if (!url || url === dialog.manav_detected_for) return;
		dialog.manav_detected_for = url;
		const field = dialog.fields_dict.model;
		const describe = (text) => dialog.set_df_property("model", "description", text);
		describe(__("Finding the models in the picture..."));
		frappe.call({
			method: "manav.manav.item_image_reader.detect_image_models",
			args: { file_url: url, doctype: opts.doctype },
			callback(r) {
				// another picture may have been chosen meanwhile
				if (dialog.get_value("image") !== url) return;
				const data = r.message || {};
				if (data.error) return describe(__("Models could not be found: {0} You can still type the model name.", [data.error]));
				const models = data.models || [];
				field.df.options = models;
				if (field.set_data) field.set_data(models);
				if (!models.length) {
					return describe(__("No model columns found: this looks like a sheet of one machine. Leave Model name empty."));
				}
				// the form's own item ("MS-400") when it is in the picture, else the first model
				const key = (text) => (text || "").toLowerCase().replace(/[\s\-_./]/g, "");
				const current = dialog.get_value("model");
				const match = models.find((m) => key(m) === key(current));
				if (match || !current) dialog.set_value("model", match || models[0]);
				describe(__("{0} models found in the picture. Pick the one to read.", [models.length]));
			},
		});
	}

	// Red box at the foot of the dialog; empty text hides it.
	function show_error(dialog, text) {
		const $box = dialog.fields_dict.error_box.$wrapper;
		if (!text) return $box.empty();
		$box.html(
			`<div style="margin-top:8px;padding:10px 12px;border-radius:8px;background:var(--red-50,#fff5f5);color:var(--red-700,#c53030);border:1px solid var(--red-200,#fed7d7);white-space:pre-wrap;word-break:break-word;">${frappe.utils.escape_html(text)}</div>`
		);
	}

	// The message of a failed call: the server's own messages (frappe.throw), else the exception,
	// else a note for no answer at all (time-out, server down).
	function server_error_text(data) {
		const texts = [];
		try {
			JSON.parse(data._server_messages || "[]").forEach((m) => {
				const msg = typeof m === "string" ? JSON.parse(m) : m;
				const text = $("<div>").html(msg.message || "").text().trim();
				if (text) texts.push((msg.title ? msg.title + ": " : "") + text);
			});
		} catch (e) {
			// messages not in the usual shape; fall back to the exception below
		}
		if (!texts.length && data.exception) texts.push(String(data.exception));
		if (!texts.length && data.exc_type) texts.push(String(data.exc_type));
		if (!texts.length && data.exc) texts.push(__("Server error. See Error Log for the details."));
		if (!texts.length && data.message === undefined) texts.push(__("Unknown error from the server."));
		return texts.join("\n");
	}

	// A failed call without a JSON answer: say which kind, with the HTTP status.
	function no_answer_text(xhr, text_status) {
		const status = xhr && xhr.status;
		if (!status) {
			return __("The connection to the server was lost before it answered ({0}). The server may have restarted (bench start reloads when a Python file changes) or stopped. Try again; if it repeats, see the bench start terminal for the error.", [text_status || "no response"]);
		}
		if (status === 502 || status === 504) {
			return __("The server took too long and the request was stopped (HTTP {0}). Try again; a smaller or cropped picture is read faster.", [status]);
		}
		const page = error_page_text(xhr.responseText);
		if (page) return __("The server answered HTTP {0}:", [status]) + "\n" + page;
		return __("The server answered HTTP {0} {1} without a message. See the bench start terminal or Error Log for the error.", [status, (xhr.statusText || "").trim()]);
	}

	// The error inside an HTML error page: under `bench start` an exception that escapes Frappe's
	// handler comes back as the Werkzeug debugger page, whose <title> is "Type: message // Werkzeug
	// Debugger" and whose textarea.plain holds the whole traceback; keep the title and the last lines.
	function error_page_text(html) {
		if (!html || typeof DOMParser === "undefined") return "";
		try {
			const doc = new DOMParser().parseFromString(html, "text/html");
			const title = (doc.title || "").replace(/\s*\/\/\s*Werkzeug Debugger\s*$/, "").trim();
			const plain = doc.querySelector("textarea.plain, textarea");
			const tail = plain ? plain.value.trim().split("\n").slice(-8).join("\n") : "";
			return [title, tail].filter(Boolean).join("\n\n").slice(0, 2000);
		} catch (e) {
			return "";
		}
	}

	function fill_quotation_item_master(frm, data, replace) {
		const specs = data.specifications || [];
		// what the user typed is never overwritten
		if (!(frm.doc.item_code || "").trim() && data.item_code) frm.set_value("item_code", data.item_code);
		if (!(frm.doc.item_description || "").trim() && data.item_description) {
			frm.set_value("item_description", data.item_description);
		}
		if (!specs.length) return;
		if (replace) frm.clear_table("specifications");
		specs.forEach((s) => {
			const row = frm.add_child("specifications");
			row.specification = s.specification;
			row.highlight = s.highlight ? 1 : 0;
		});
		frm.refresh_field("specifications");
		frm.dirty();
	}

	function fill_item(frm, data, replace) {
		const specs = data.specifications || [];
		// Item Code is the record's name: it can only be set before the first save
		if (frm.is_new()) {
			if (!(frm.doc.item_code || "").trim() && data.item_code) frm.set_value("item_code", data.item_code);
			if (!(frm.doc.item_name || "").trim() && data.item_description) frm.set_value("item_name", data.item_description);
		}
		if (!specs.length) return;
		const before = frm.doc.description || "";
		const html =
			replace || !strip_html(before)
				? description_html(data.item_description || frm.doc.item_name, specs)
				: before + description_html("", specs);
		frm.set_value("description", html);
	}

	// Title line (when given) and the bullet list, as catalog_import.py writes it; a heading is a
	// bold point: the prints read <strong> in the list as a bold line.
	function description_html(title, specs) {
		const esc = frappe.utils.escape_html;
		const points = specs
			.map((s) => `<li>${s.highlight ? "<strong>" + esc(s.specification) + "</strong>" : esc(s.specification)}</li>`)
			.join("");
		return (title ? `<p>${esc(title)}</p>` : "") + `<ul>${points}</ul>`;
	}

	// The text of an HTML value, to tell an empty editor ("<p><br></p>") from a filled one.
	function strip_html(value) {
		return $("<div>").html(value || "").text().trim();
	}
})();
