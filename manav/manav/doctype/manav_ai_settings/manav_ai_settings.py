# Copyright (c) 2026, milind and contributors
# For license information, please see license.txt

"""Manav AI Settings: the OpenAI key, model and reasoning effort used by Draft with AI
(manav/manav/quotation_agent.py).

Why: on Frappe Cloud the site_config.json of a site cannot always be edited (the Site Config
screen depends on the plan and on the account), so the key can be entered here in the site
itself instead. The key is a Password field, so Frappe stores it encrypted. The agent reads
these settings first and falls back to site_config (openai_api_key, openai_model,
openai_reasoning_effort), which is how manav.local was set up.

Only System Managers can open this page.

Created: 2026-10-21.

CHANGE NOTE
Date: 2026-12-12
Change: On save, the Model (empty = the default of quotation_agent.py) is checked at OpenAI with
the key (check_openai_model). A model that does not exist or was shut down, or a key OpenAI does
not accept, stops the save with a message; when OpenAI cannot be reached the settings are saved
with an orange warning; a found model shows a green note.
Reason: gpt-5-mini was shut down by OpenAI on 2026-12-11 and every AI feature failed with a 404;
the user asked that the model is checked first.
"""

import frappe
from frappe import _
from frappe.model.document import Document


class ManavAISettings(Document):
	def validate(self):
		self.check_model()

	def check_model(self):
		"""Ask OpenAI whether the model exists for the key (see CHANGE NOTE)."""
		from manav.manav.quotation_agent import DEFAULT_MODEL, check_openai_model

		# A Password field arrives as "*****" when it was not changed: then use the stored key.
		api_key = self.openai_api_key
		if not api_key or set(api_key) == {"*"}:
			api_key = self.get_password("openai_api_key", raise_exception=False)
		if not api_key:
			return  # nothing to check with; the features say "key missing" when used
		model = (self.openai_model or "").strip() or DEFAULT_MODEL

		problem = check_openai_model(api_key, model, use_cache=False)
		if not problem:
			frappe.msgprint(_("Model {0} is available at OpenAI.").format(frappe.bold(model)), indicator="green", alert=True)
			return
		if problem["code"] in ("not_found", "bad_key"):
			frappe.throw(problem["message"], title=_("Model not available"))
		# OpenAI not reachable / other answer: save anyway, but say the model could not be checked
		frappe.msgprint(problem["message"], title=_("Model not checked"), indicator="orange")
