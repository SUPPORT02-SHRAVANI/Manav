// File: manav_visit_list.js
// Purpose: Visit list - each visit shows the lead stage it moved the lead to.
// Created: 2026-10-29
// CHANGE NOTE
// Date: 2026-10-30
// Change: Statuses are now Checked In (orange) / Checked Out (green), and visits still checked in have a
//         red Check Out button in their row (manav.visit_position, public/js/manav_visit_position.js).
// Reason: Visits were rebuilt like My Visit Monitor's visit entries.
// CHANGE NOTE
// Date: 2026-11-03
// Change: No Checked In / Checked Out status and no Check Out button; the indicator is the visit's stage.
// Reason: The user asked to remove the whole check-in and check-out system.
// CHANGE NOTE
// Date: 2026-11-12
// Change: Visit No. is a coloured "Visit #N" badge (same colour scale as the lead list's Visits:
//         1-2 orange, 3-4 blue, 5+ green) and Reason of Visit a badge with one colour per reason.
// Reason: The user asked to highlight the visit number and the reason of visit in the visit list.

// 2026-12-31: the colours and icons of Visit Type and Reason of Visit are in their masters now
// (Manav Visit Type, Manav Visit Reason), read by public/js/manav_lead_dropdowns.js.
// 2026-12-31: the shared dropdown functions (Frappe puts the file's content here)
{% include "manav/public/js/manav_lead_dropdowns.js" %}

// [background, text] for a visit number.
function manav_visit_no_colours(n) {
	if (n <= 0) return ["#ECEEF1", "#4B5563"];
	if (n <= 2) return ["#FFF0D9", "#B9640A"];
	if (n <= 4) return ["#DCEBFF", "#1D5FBF"];
	return ["#D9F5E3", "#16804A"];
}

function manav_badge(text, [bg, fg], min_width) {
	return `<span style="display:inline-block;${min_width ? `min-width:${min_width}px;text-align:center;` : ""}padding:2px 10px;border-radius:10px;font-weight:600;font-size:12px;white-space:nowrap;background:${bg};color:${fg};">${text}</span>`;
}

frappe.listview_settings["Manav Visit"] = {
	add_fields: ["stage", "visit_no", "visit_purpose", "visit_type"],
	// 2026-12-31: load the colours of the masters, then draw the list with them
	onload(listview) {
		manav.lead_dropdowns.colour_list(listview); // 2026-12-31: public/js/manav_lead_dropdowns.js
	},
	get_indicator(doc) {
		return doc.stage ? [__(doc.stage), "blue", `stage,=,${doc.stage}`] : [__("No stage"), "gray", "stage,is,not set"];
	},
	formatters: {
		visit_no(value) {
			const n = cint(value);
			// 2026-11-12: "Visit 6", no "#" (the user asked to remove it)
			return manav_badge(n ? __("Visit {0}", [n]) : "-", manav_visit_no_colours(n), 70);
		},
		visit_type(value) {
			return manav.lead_dropdowns.badge("Manav Visit Type", value); // 2026-12-31: colour and icon of the master
		},
		visit_purpose(value) {
			return manav.lead_dropdowns.badge("Manav Visit Reason", value); // 2026-12-31: colour of the master
		},
	},
};
