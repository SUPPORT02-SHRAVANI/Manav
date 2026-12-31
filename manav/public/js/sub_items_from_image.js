// Copyright (c) 2026, milind and contributors
// For license information, please see license.txt

// "Sub-Items from Image" button on the Item form (loaded through `doctype_js` in hooks.py).
//
// Working: the first dialog takes a picture of an options / accessories price list and
// manav.manav.sub_item_image.read_sub_item_image reads its rows (nothing is saved). The second
// dialog shows them in a table to correct, delete or add; "Add Sub-Items" calls add_sub_items.
// Sub-items are records of their own that need the item's code, so on a new, unsaved item the checked
// rows wait in this page and are added right after the item is saved.
// The button is shown to a user who may create Quotation Sub Item Master.
//
// Created: 2026-12-31, the user asked to give the sub-items from an image when adding a new item.

(function () {
	if (window.manav_sub_items_from_image_loaded) return;
	window.manav_sub_items_from_image_loaded = true;

	const API = "manav.manav.sub_item_image";
	// Rows waiting for a new item to be saved, by the item's temporary name (the form object is shared
	// by all Items, so they cannot be kept on it).
	const waiting = {};
	let saving = null;

	frappe.ui.form.on("Item", {
		refresh(frm) {
			if (!frappe.model.can_create("Quotation Sub Item Master")) return;
			frm.add_custom_button(__("Sub-Items from Image"), () => {
				const data = waiting[frm.doc.name];
				// rows already read for this new item: show them again instead of a new picture
				if (data) check_dialog(frm, data);
				else picture_dialog(frm);
			});
			show_waiting(frm);
		},
		before_save(frm) {
			saving = frm.doc.name; // the temporary name of a new item changes on saving
		},
		after_save(frm) {
			const data = waiting[saving];
			if (!data) return;
			delete waiting[saving];
			// not added (e.g. an HSN code is needed): show the rows again, now for the saved item
			add_rows(frm, data).catch((error) => check_dialog(frm, data, error));
		},
	});

	function show_waiting(frm) {
		const data = frm.is_new() && waiting[frm.doc.name];
		if (data) frm.set_intro(__("{0} sub-items read from the image will be added when you save this item.", [data.rows.length]), "blue");
	}

	function picture_dialog(frm) {
		const dialog = new frappe.ui.Dialog({
			title: __("Sub-Items from Image"),
			fields: [
				{
					fieldname: "image",
					fieldtype: "Attach Image",
					label: __("Picture of the options / accessories list"),
					reqd: 1,
					description: __("A table with code, description and price reads best (JPEG / PNG). For a PDF, upload a screenshot of the page."),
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
				},
				{ fieldname: "error_box", fieldtype: "HTML" },
			],
			primary_action_label: __("Read Picture"),
			primary_action(values) {
				show_error(dialog, "");
				call("read_sub_item_image", { file_url: values.image, reader: values.reader }, __("Reading the picture..."))
					.then((data) => {
						if (!(data.rows || []).length) {
							throw __("No sub-items were found in the picture. Try a sharper screenshot of only the table, or read with AI.");
						}
						dialog.hide();
						check_dialog(frm, { rows: data.rows });
					})
					.catch((error) => show_error(dialog, error));
			},
		});
		dialog.show();
	}

	// The rows read, to check before they are added. data: {rows, create_items, item_group, ...}.
	function check_dialog(frm, data, error) {
		const rows = data.rows.map((row, i) => ({
			idx: i + 1,
			code: row.code,
			description: row.description,
			qty: row.qty,
			rate: row.rate,
			found: row.is_new ? __("New") : __("Yes"),
		}));
		const new_count = data.rows.filter((row) => row.is_new).length;
		// 0 can be right ("Included") or a price that could not be read: name the rows to look at
		const no_price = data.rows.filter((row) => !flt(row.rate)).map((row) => frappe.utils.escape_html(row.code || row.description));
		const column = (fieldname, fieldtype, label, columns, more) => ({ fieldname, fieldtype, label, columns, in_list_view: 1, ...more });
		const dialog = new frappe.ui.Dialog({
			title: __("Check the sub-items"),
			size: "extra-large",
			fields: [
				{
					fieldtype: "HTML",
					fieldname: "note",
					options: `<p class="text-muted">${__("{0} rows read, {1} of them not in the Item list yet. Correct the codes and prices, and delete the rows you do not want.", [data.rows.length, new_count])}</p>${
						no_price.length ? `<p class="text-danger">${__("No price read, please check: {0}", [no_price.join(", ")])}</p>` : ""
					}`,
				},
				{
					fieldname: "rows",
					fieldtype: "Table",
					label: __("Sub-Items"),
					in_place_edit: true,
					data: rows,
					fields: [
						column("code", "Data", __("Code"), 2, { reqd: 1 }),
						column("description", "Data", __("Description"), 4),
						column("qty", "Float", __("Qty"), 1),
						column("rate", "Float", __("Rate"), 2),
						column("found", "Data", __("Item exists"), 1, { read_only: 1 }),
					],
				},
				{ fieldtype: "Section Break" },
				{
					fieldname: "create_items",
					fieldtype: "Check",
					label: __("Create the codes that are not Items yet"),
					default: data.create_items === undefined ? 1 : data.create_items,
				},
				{
					fieldname: "item_group",
					fieldtype: "Link",
					options: "Item Group",
					label: __("Item Group of the new Items"),
					default: data.item_group || "Options",
					depends_on: "create_items",
				},
				{ fieldtype: "Column Break" },
				{ fieldname: "sub_item_type", fieldtype: "Data", label: __("Type"), default: data.sub_item_type, description: __("For all rows, e.g. Options, Tooling") },
				// India Compliance's field, required on Items when its settings say so
				...(frappe.meta.has_field("Item", "gst_hsn_code")
					? [{ fieldname: "hsn_code", fieldtype: "Link", options: "GST HSN Code", label: __("HSN/SAC of the new Items"), default: data.hsn_code, depends_on: "create_items" }]
					: []),
				{ fieldtype: "Section Break" },
				{ fieldname: "error_box", fieldtype: "HTML" },
			],
			primary_action_label: frm.is_new() ? __("Keep for Saving") : __("Add Sub-Items"),
			primary_action(values) {
				const read = {};
				data.rows.forEach((row) => (read[row.code] = row.is_new));
				const checked = {
					...values,
					rows: (values.rows || [])
						.filter((row) => (row.code || "").trim() || (row.description || "").trim())
						.map((row) => ({
							code: (row.code || "").trim(),
							description: row.description,
							qty: row.qty,
							rate: row.rate,
							// a code typed by the user is looked up on the server when it is added
							is_new: read[(row.code || "").trim()] ?? 1,
						})),
				};
				if (!checked.rows.length) return show_error(dialog, __("There are no sub-items to add."));
				const empty = checked.rows.findIndex((row) => !row.code);
				if (empty >= 0) return show_error(dialog, __("Row {0} has no code. Type one or delete the row.", [empty + 1]));
				if (frm.is_new()) {
					waiting[frm.doc.name] = checked;
					dialog.hide();
					return show_waiting(frm);
				}
				add_rows(frm, checked)
					.then(() => dialog.hide())
					.catch((message) => show_error(dialog, message));
			},
			secondary_action_label: __("Cancel"),
			secondary_action() {
				// on a new item: these rows are not wanted any more
				if (frm.is_new() && waiting[frm.doc.name]) {
					delete waiting[frm.doc.name];
					frm.set_intro("");
				}
				dialog.hide();
			},
		});
		dialog.show();
		if (error) show_error(dialog, error);
	}

	function add_rows(frm, data) {
		const args = {
			item_code: frm.doc.name,
			rows: JSON.stringify(data.rows),
			create_items: data.create_items ? 1 : 0,
			item_group: data.item_group || "",
			hsn_code: data.hsn_code || "",
			sub_item_type: data.sub_item_type || "",
		};
		return call("add_sub_items", args, __("Adding the sub-items...")).then((result) => {
			const esc = frappe.utils.escape_html;
			const lines = [__("{0} sub-items added to {1}.", [result.created.length, esc(args.item_code)])];
			if (result.new_items.length) lines.push(__("New Items: {0}", [result.new_items.map(esc).join(", ")]));
			if (result.skipped.length) lines.push(__("Already there, skipped: {0}", [result.skipped.map(esc).join(", ")]));
			frappe.msgprint({ title: __("Sub-Items from Image"), message: lines.join("<br>"), indicator: "green" });
			// the Sub-Items table of the form shows the new rows; other changes on the form are kept
			if (frm.doc.name === args.item_code) frm.refresh();
		});
	}

	// A server call that fails with a readable text, also for {error} answers and lost connections.
	function call(method, args, freeze_message) {
		return new Promise((resolve, reject) => {
			const no_answer = __("The server gave no answer. Try again; a smaller picture is read faster.");
			const request = frappe.call({
				method: `${API}.${method}`,
				args,
				freeze: true,
				freeze_message,
				callback(r) {
					const data = r.message;
					if (!data) reject(no_answer);
					else if (data.error) reject(data.error);
					else resolve(data);
				},
			});
			if (request && request.fail) request.fail(() => reject(no_answer));
		});
	}

	function show_error(dialog, error) {
		const $box = dialog.fields_dict.error_box.$wrapper.empty();
		const text = (error && error.message) || error;
		if (!text) return;
		$(`<div style="margin-top:8px;padding:10px 12px;border-radius:8px;background:var(--red-50,#fff5f5);color:var(--red-700,#c53030);border:1px solid var(--red-200,#fed7d7);white-space:pre-wrap;"></div>`)
			.text(text)
			.appendTo($box);
	}
})();
