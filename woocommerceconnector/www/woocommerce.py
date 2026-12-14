# -*- coding: utf-8 -*-
"""The WooCommerce dashboard, served at /woocommerce as a bare full-screen page (no desk,
no website header). Script and style are inlined from templates/includes, so a deploy
needs no `bench build`. The API (woocommerceconnector.console) checks the role again."""
from __future__ import unicode_literals

import json

import frappe
from frappe import _

from woocommerceconnector.console import ROLES

no_cache = 1


def get_context(context):
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?redirect-to=/woocommerce"
        raise frappe.Redirect
    if not ROLES & set(frappe.get_roles()):
        frappe.throw(_("You need the role WooCommerce Manager to open this page."), frappe.PermissionError)

    user = frappe.db.get_value("User", frappe.session.user, ["desk_theme", "language", "full_name"], as_dict=True)
    theme = (user.desk_theme or "Light").lower()
    context.no_cache = 1
    context.theme = theme if theme in ("light", "dark") else "light"
    context.lang = user.language or frappe.db.get_single_value("System Settings", "language") or "en"
    context.console_css = read_asset("woo_console.css")
    context.console_js = read_asset("woo_console.js")
    words = json.loads(read_asset("woo_console_pt.json")) if context.lang.startswith("pt") else {}
    # "</" would close the script tag early
    context.boot = json.dumps({
        "csrf": frappe.sessions.get_csrf_token(), "lang": context.lang, "words": words,
    }).replace("</", "<\\/")
    context.favicon = frappe.db.get_single_value("Website Settings", "favicon") or "/assets/frappe/images/frappe-favicon.svg"
    frappe.db.commit()  # get_csrf_token may have stored a new token
    return context


def read_asset(name):
    with open(frappe.get_app_path("woocommerceconnector", "templates", "includes", name), encoding="utf-8") as f:
        return f.read()
