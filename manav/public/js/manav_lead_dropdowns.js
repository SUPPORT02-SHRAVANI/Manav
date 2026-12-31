// File: manav_lead_dropdowns.js
// Purpose: The Lead Management dropdown masters in the browser: a new lead / visit gets the masters'
//          default values, and the lists show each value in the colour and icon set in its master.
//          Data: manav.manav.lead_dropdowns.get_dropdown_info. Included by the form and list
//          scripts of Manav Lead and Manav Visit.
// Created: 2026-12-31
// Reason: The user asked that every small dropdown of Lead Management is a master.

frappe.provide("manav.lead_dropdowns"); // 2026-12-31: one shared object for forms and lists

// 2026-12-31: fetch the masters once per page load; later calls get the same answer.
manav.lead_dropdowns.load = function () {
	const me = manav.lead_dropdowns; // 2026-12-31: short name
	if (!me.request) { // 2026-12-31: not asked yet
		me.request = frappe.xcall("manav.manav.lead_dropdowns.get_dropdown_info").then( // 2026-12-31: ask the server
			(data) => (me.data = data || {}), // 2026-12-31: kept for the lists
			() => { // 2026-12-31: failed, e.g. no connection
				me.request = null; // 2026-12-31: the next call tries again
				return {}; // 2026-12-31: the form / list still works, without defaults and colours
			}
		);
	}
	return me.request; // 2026-12-31: a promise of the masters
};

// 2026-12-31: one value of a master with its settings; empty while loading or when unknown.
manav.lead_dropdowns.info = function (doctype, name) {
	const master = (manav.lead_dropdowns.data || {})[doctype]; // 2026-12-31: the master, if loaded
	return ((master && master.rows) || []).find((row) => row.name === name) || {}; // 2026-12-31: the value
};

// 2026-12-31: coloured label of a value for a list column.
manav.lead_dropdowns.badge = function (doctype, name) {
	if (!name) return ""; // 2026-12-31: nothing chosen
	const row = manav.lead_dropdowns.info(doctype, name); // 2026-12-31: its colour and icon
	const text = frappe.utils.escape_html(`${row.icon || ""} ${__(name)}`.trim()); // 2026-12-31: icon first
	const colour = row.hex || "var(--text-muted)"; // 2026-12-31: gray until loaded
	const back = row.hex ? `${row.hex}22` : "var(--subtle-fg)"; // 2026-12-31: the same colour, very light
	return `<span style="display:inline-block;padding:2px 10px;border-radius:10px;font-weight:600;font-size:12px;white-space:nowrap;background:${back};color:${colour};">${text}</span>`; // 2026-12-31
};

// 2026-12-31: a list draws its rows before the colours arrive; draw them again once they are there.
manav.lead_dropdowns.colour_list = function (listview) {
	if (manav.lead_dropdowns.data) return; // 2026-12-31: already loaded, the first drawing has them
	manav.lead_dropdowns.load().then(() => listview.refresh()); // 2026-12-31: draw again
};

// 2026-12-31: a form: its dropdowns list the values by Sequence, and on a new document the empty mandatory
// ones get the value with Default ticked.
manav.lead_dropdowns.setup_form = function (frm) {
	const name = frm.doc.name; // 2026-12-31: to notice when another document was opened meanwhile
	manav.lead_dropdowns.load().then((masters) => { // 2026-12-31: when the masters are there
		if (frm.doc.name !== name) return; // 2026-12-31: the user went on to another document
		Object.values(masters).forEach((master) => { // 2026-12-31: every master
			const row = frm.is_new() && master.rows.find((r) => r.is_default); // 2026-12-31: a saved one keeps its values
			master.used_in.forEach(([doctype, fieldname]) => { // 2026-12-31: every field using it
				const field = doctype === frm.doctype && frm.fields_dict[fieldname]; // 2026-12-31: on this form
				if (!field) return; // 2026-12-31: not a field of this form
				frm.set_query(fieldname, () => ({ query: "manav.manav.lead_dropdowns.dropdown_query" })); // 2026-12-31: by Sequence
				if (!row || !field.df.reqd || frm.doc[fieldname]) return; // 2026-12-31: optional or filled
				frm.set_value(fieldname, row.name); // 2026-12-31: put the default
			});
		});
	});
};
