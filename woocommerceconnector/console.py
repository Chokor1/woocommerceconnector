# -*- coding: utf-8 -*-
"""API behind the WooCommerce dashboard (/woocommerce).

Every call checks the role again (System Manager or WooCommerce Manager). Reads compare
the saved copy of the store with ERPNext (see store_check.py); writes go straight to the
store in small groups, so the person sees the answer for each product, and every one
leaves a woocommerce Log row with their name."""
from __future__ import unicode_literals

import re
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, get_datetime, now_datetime, time_diff_in_seconds
from frappe.utils.background_jobs import enqueue

from . import store_check
from .store_check import Comparison, StoreError, compare_orders, store_request, write_log
from .utils import get_log_retention_days

ROLES = {"System Manager", "WooCommerce Manager"}
MAX_PER_CALL = 100

SWITCHES = ("enable_woocommerce", "hourly_sync", "sync_item_qty_from_erpnext_to_woocommerce",
    "if_not_exists_create_item_to_woocommerce", "auto_correct_differences")
RUN_ENDS = ("Sync Completed", "sync has terminated", "woocommerce has suspended your account")


def guard():
    if not ROLES & set(frappe.get_roles()):
        frappe.throw(_("You need the role WooCommerce Manager to use this dashboard."), frappe.PermissionError)


def no_cache_console_page(response=None, request=None):
    """after_request hook: v13 sends no Cache-Control for www pages, so browsers would keep
    showing an old build of the dashboard after an update."""
    if response is not None and getattr(request, "path", "") == "/woocommerce":
        response.headers["Cache-Control"] = "no-store, max-age=0"


def add_search_entry(bootinfo):
    """Desk search ranks short titles first: typing "woocommerce" must show the dashboard on
    top, above the log lists. Only for users who may open its Page."""
    pages = bootinfo.get("page_info") or {}
    if "woocommerce-dashboard" in pages:
        pages["woocommerce"] = dict(pages["woocommerce-dashboard"], title="WooCommerce", route="woocommerce-dashboard")


@contextmanager
def as_administrator():
    """The sync always runs as Administrator; reused pieces of it need the same rights
    (a WooCommerce Manager may not be allowed to edit Items or submit Sales Orders)."""
    session, form_dict = frappe.local.session, frappe.local.form_dict
    user, sid, data = session.user, session.sid, session.data
    frappe.set_user("Administrator")
    # set_user empties form_dict, where the order import keeps its counters
    frappe.local.form_dict.count_dict = {"customers": 0, "products": 0, "orders": 0}
    try:
        yield
    finally:
        frappe.set_user(user)
        # set_user also overwrites the session id and data of the person logged in
        session.sid, session.data = sid, data
        frappe.local.form_dict = form_dict


def who():
    return frappe.utils.get_fullname(frappe.session.user)


def codes_from(value):
    codes = [cstr(c) for c in (frappe.parse_json(value) or []) if c]
    if not codes:
        frappe.throw(_("Nothing selected."))
    if len(codes) > MAX_PER_CALL:
        frappe.throw(_("At most {0} at a time.").format(MAX_PER_CALL))
    return codes


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def last_check():
    rows = frappe.get_all("WooCommerce Sync Check", fields=["name", "checked_on", "status", "error", "trigger_source", "duration"],
        order_by="checked_on desc", limit_page_length=1)
    good = frappe.get_all("WooCommerce Sync Check", filters={"status": "OK"}, fields=["checked_on"],
        order_by="checked_on desc", limit_page_length=1)
    return {"last": rows[0] if rows else None, "read_on": good[0].checked_on if good else None}


def progress():
    return {"check": store_check.get_state(store_check.CHECK_STATE_KEY),
        "sync": store_check.get_state(store_check.SYNC_STATE_KEY)}


@frappe.whitelist()
def get_progress():
    guard()
    return dict(progress(), **last_check())


@frappe.whitelist()
def get_overview():
    guard()
    s = frappe.get_doc("WooCommerce Config")
    comparison = Comparison()
    orders = compare_orders(comparison)
    runs = get_runs(days=2)
    states = {}
    for o in orders:
        states[o["state"]] = states.get(o["state"], 0) + 1
    return {
        "counts": comparison.counts(),
        "orders": states,
        "order_total": len(orders),
        "recent_orders": orders[:6],
        "check": last_check(),
        "progress": progress(),
        "runs": runs,
        "last_good_run": next((r for r in runs if r["state"] == "ok"), None),
        "history": get_history(),
        "errors": get_problem_groups(days=7)[:4],
        "now": now_datetime(),
        "config": {
            "store": s.woocommerce_url, "enabled": cint(s.enable_woocommerce), "hourly": cint(s.hourly_sync),
            "stock": comparison.stock_on, "create": cint(s.if_not_exists_create_item_to_woocommerce),
            "auto_correct": cint(s.auto_correct_differences), "price_list": s.price_list,
            "warehouses": comparison.warehouses, "last_sync": s.last_sync_datetime,
            "currency": frappe.db.get_value("Price List", s.price_list, "currency") if s.price_list else None,
        },
    }


def get_history(days=30):
    """The last good check of each day: how many linked products differed at the end of the day."""
    by_day = {}
    for row in frappe.get_all("WooCommerce Sync Check", filters={"status": "OK", "checked_on": [">=", add_days(now_datetime(), -days)]},
            fields=["checked_on", "linked", "in_sync", "stock_different", "price_different", "conflicts"],
            order_by="checked_on asc", limit_page_length=0):
        by_day[cstr(row.checked_on)[:10]] = row
    return [dict(row, day=day) for day, row in sorted(by_day.items())]


@frappe.whitelist()
def get_products():
    guard()
    comparison = Comparison()
    return {"rows": comparison.rows, "counts": comparison.counts(), "check": last_check(), "has_copy": comparison.has_copy}


@frappe.whitelist()
def get_orders():
    guard()
    return {"rows": compare_orders(Comparison()), "days": store_check.ORDER_DAYS, "check": last_check()}


@frappe.whitelist()
def get_detail(item_code=None, product_id=None):
    """Where the two sides' numbers come from, for the side panel."""
    guard()
    comparison = Comparison()
    result = {"stock": [], "price": None, "image": None, "item": None, "log": []}
    if item_code and frappe.db.exists("Item", item_code):
        result["item"] = frappe.db.get_value("Item", item_code, ["modified", "stock_uom", "stock_keeping_unit"], as_dict=True)
        if comparison.warehouses:
            result["stock"] = frappe.db.sql("""SELECT warehouse, actual_qty, reserved_qty, modified FROM `tabBin`
                WHERE item_code = %s AND warehouse IN %s ORDER BY actual_qty DESC""",
                (item_code, tuple(comparison.warehouses)), as_dict=True)
            result["other_stock"] = flt(frappe.db.sql("""SELECT SUM(actual_qty - reserved_qty) FROM `tabBin`
                WHERE item_code = %s AND warehouse NOT IN %s""", (item_code, tuple(comparison.warehouses)))[0][0])
        price = comparison.prices.get(item_code)
        result["price"] = dict(price, price_list=comparison.settings.price_list) if price else None
        # one line per item, starting with its code (codes like "0" or "A_1" must match exactly)
        line = item_code.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        result["log"] = frappe.db.sql("""SELECT name, title, status, owner, creation FROM `tabwoocommerce Log`
            WHERE (method = 'dashboard' AND (message LIKE %s OR message LIKE %s))
                OR (method = 'link_existing_sku_product' AND title LIKE %s)
            ORDER BY creation DESC LIMIT 5""",
            (line + " (%", "%\n" + line + " (%", "Linked item " + line + " to existing%"), as_dict=True)
        for row in result["log"]:
            row["owner"] = frappe.utils.get_fullname(row.owner)
    if product_id:
        product = frappe.db.get_value("WooCommerce Store Product", product_id,
            ["image", "store_modified", "checked_on", "stock_status", "hidden_by_erp", "parent_id"], as_dict=True)
        result["product"] = product
        base = cstr(comparison.settings.woocommerce_url).rstrip("/")
        result["admin_link"] = "{0}/wp-admin/post.php?post={1}&action=edit".format(base, (product or {}).get("parent_id") or product_id)
    return result


# -- activity ---------------------------------------------------------------

def get_runs(days=7):
    """Sync runs, newest first, rebuilt from the log's start and end rows."""
    rows = frappe.db.sql("""
        SELECT name, title, status, message, creation FROM `tabwoocommerce Log`
        WHERE creation >= %s AND (title = 'Sync Job Started' OR title IN %s OR title LIKE 'Sync finished with errors%%')
        ORDER BY creation ASC, name ASC""", (add_days(now_datetime(), -cint(days)), RUN_ENDS), as_dict=True)
    running = store_check.get_state(store_check.SYNC_STATE_KEY)
    runs, current = [], None
    for row in rows:
        if row.title == "Sync Job Started":
            if current:
                current["state"] = "interrupted"
            current = {"started": row.creation, "state": "running", "log": row.name, "message": None, "seconds": None}
            runs.append(current)
            continue
        if not current:
            current = {"started": row.creation, "seconds": None}
            runs.append(current)
        ok = row.title == "Sync Completed"
        current.update({"state": "ok" if ok else "failed", "log": row.name, "title": row.title,
            "message": row.message if ok else problem_line(row.message) or row.title})
        current["seconds"] = round(time_diff_in_seconds(row.creation, current["started"]), 1)
        current = None
    if current and not running:
        current["state"] = "interrupted"
    return runs[::-1]


def problem_line(message):
    """The last line of a traceback says what happened."""
    lines = [l.strip() for l in cstr(message).splitlines() if l.strip()]
    return lines[-1][:300] if lines else None


def get_problem_groups(days=7):
    """Errors and warnings, one row per kind of problem: numbers and ids are ignored when
    grouping, so 24 identical hourly failures read as one problem seen 24 times."""
    groups = {}
    for row in frappe.db.sql("""SELECT name, title, status, method, creation FROM `tabwoocommerce Log`
            WHERE status IN ('Error', 'Warning') AND creation >= %s ORDER BY creation DESC LIMIT 5000""",
            add_days(now_datetime(), -cint(days)), as_dict=True):
        key = (row.status, re.sub(r"\d+", "#", cstr(row.title))[:90])
        group = groups.setdefault(key, {"title": row.title, "status": row.status, "method": row.method,
            "log": row.name, "last": row.creation, "count": 0})
        group["count"] += 1
        group["first"] = row.creation
    result = sorted(groups.values(), key=lambda g: (g["status"] != "Error", -g["count"]))
    for group in result[:50]:
        # titles like "sync has terminated" say nothing; the log's last line does
        reason = problem_line(frappe.db.get_value("woocommerce Log", group["log"], "message"))
        group["reason"] = reason if reason and reason[:60] not in group["title"] else None
    return result


@frappe.whitelist()
def get_activity(days=7):
    guard()
    days = min(max(cint(days), 1), 90)
    logs = frappe.db.sql("""SELECT name, title, status, method, creation, owner FROM `tabwoocommerce Log`
        WHERE creation >= %s AND title NOT IN ('Sync Job Started', 'Sync Job Queued', 'Sync Completed')
        ORDER BY creation DESC LIMIT 300""", add_days(now_datetime(), -days), as_dict=True)
    names = {}
    for row in logs:
        row["who"] = names.setdefault(row.owner, frappe.utils.get_fullname(row.owner))
    return {"runs": get_runs(days), "problems": get_problem_groups(days), "logs": logs,
        "retention": get_log_retention_days()}


@frappe.whitelist()
def get_log(name):
    guard()
    log = frappe.db.get_value("woocommerce Log", name, ["name", "title", "status", "method", "message", "request_data", "creation", "owner"], as_dict=True)
    if not log:
        frappe.throw(_("This log entry was already deleted."))
    log["request_data"] = cstr(log.request_data)[:20000]
    return log


# ---------------------------------------------------------------------------
# Running things
# ---------------------------------------------------------------------------

@frappe.whitelist(methods=["POST"])
def start_check():
    guard()
    if not progress()["check"]:
        store_check.set_state(store_check.CHECK_STATE_KEY, running=1, queued=1, started_on=cstr(now_datetime()), ttl=300)
        enqueue("woocommerceconnector.store_check.run_check", queue="long", timeout=900, trigger=who())
    return progress()


@frappe.whitelist(methods=["POST"])
def start_sync():
    guard()
    settings = frappe.get_doc("WooCommerce Config")
    if not cint(settings.enable_woocommerce):
        frappe.throw(_("The connector is switched off. Switch it on under Controls first."))
    if progress()["sync"]:
        frappe.throw(_("A sync is already running."))
    timeout = max(cint(settings.sync_timeout) or 1500, 60)
    store_check.set_state(store_check.SYNC_STATE_KEY, running=1, queued=1, started_on=cstr(now_datetime()), ttl=min(timeout, 600))
    enqueue("woocommerceconnector.api.sync_woocommerce_resources", queue="long", timeout=timeout)
    return progress()


# ---------------------------------------------------------------------------
# Products: send, show/hide, link, flags, create
# ---------------------------------------------------------------------------

@frappe.whitelist(methods=["POST"])
def push(items, price=1, stock=1):
    guard()
    return {"results": store_check.push_items(codes_from(items), price=cint(price), stock=cint(stock), source=_("Sent to the store"))}


@frappe.whitelist(methods=["POST"])
def set_visibility(products, visible):
    """Publish store products or move them to draft. A linked product without an ERPNext
    price stays hidden: the sync would hide it again anyway."""
    guard()
    visible = cint(visible)
    comparison = Comparison()
    rows = {r["product_id"]: r for r in comparison.rows if r["product_id"] and r["on_store"]}
    results, updates = [], []
    for product_id in codes_from(products):
        row = rows.get(product_id)
        if not row or row["type"] == "variation":
            problem = _("Not found on the store") if not row else _("Variants follow their main product")
        elif visible and row["kind"] == "linked" and row["disabled"]:
            problem = _("The item is disabled in ERPNext")
        elif visible and "no_price" in row["issues"]:
            problem = _("No price in ERPNext")
        else:
            updates.append({"id": cint(product_id), "status": "publish" if visible else "draft"})
            continue
        results.append({"id": product_id, "ok": False, "message": problem})
    lines = []
    for product_id, error in store_check.send_batch("products/batch", updates).items() if updates else []:
        row = rows[product_id]
        results.append({"id": product_id, "ok": not error, "message": error or (_("Published") if visible else _("Hidden"))})
        lines.append("{0} (store id {1}): {2} -> {3}{4}".format(row["item_code"] or row["sku"] or row["store_name"], product_id,
            row["status"], "publish" if visible else "draft", " | FAILED: " + error if error else ""))
    if lines:
        write_log(_("Published on the store") if visible else _("Hidden from the store"), lines,
            failed=any("FAILED" in l for l in lines))
    return {"results": results}


@frappe.whitelist(methods=["POST"])
def link_item(item_code, product_id):
    """Link an item to an existing store product and switch its sync on."""
    guard()
    item = frappe.db.get_value("Item", item_code, ["name", "disabled", "variant_of", "has_variants", "woocommerce_product_id"], as_dict=True)
    if not item:
        frappe.throw(_("Item {0} does not exist.").format(item_code))
    if item.disabled:
        frappe.throw(_("Item {0} is disabled. Enable it first.").format(item_code))
    product = frappe.db.get_value("WooCommerce Store Product", cstr(product_id), ["name", "product_type", "sku", "product_name"], as_dict=True)
    if not product:
        frappe.throw(_("Store product {0} is not in the last check. Check the store again first.").format(product_id))
    if (product.product_type == "variation") != bool(item.variant_of):
        frappe.throw(_("A variant can only be linked to a variation, and a normal item to a normal product."))
    if (product.product_type == "variable") != bool(item.has_variants):
        frappe.throw(_("A product with variations can only be linked to an item that has variants."))
    other = frappe.db.sql_list("""SELECT name FROM `tabItem` WHERE name != %(item)s AND IFNULL(disabled, 0) = 0
        AND (woocommerce_product_id = %(id)s OR (IFNULL(variant_of, '') != '' AND woocommerce_variant_id = %(id)s))""",
        {"item": item.name, "id": product.name})
    if other:
        frappe.throw(_("Store product {0} is already linked to item {1}. Remove that link first.").format(product.name, other[0]))
    values = {"woocommerce_product_id": product.name, "sync_with_woocommerce": 1, "sync_qty_with_woocommerce": 1}
    if item.variant_of:
        values["woocommerce_variant_id"] = product.name
    frappe.db.set_value("Item", item.name, values)
    frappe.db.commit()
    write_log(_("Linked"), ["{0} (store id {1}): {2} | before: {3}".format(item.name, product.name,
        cstr(product.product_name)[:60], item.woocommerce_product_id or "not linked")])
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def unlink_item(item_code, stop_sync=1):
    """Forget the store product of an item. With stop_sync the item also leaves the sync;
    without it the next sync creates a new draft product for it."""
    guard()
    before = frappe.db.get_value("Item", item_code, "woocommerce_product_id")
    if not before:
        frappe.throw(_("Item {0} is not linked.").format(item_code))
    values = {"woocommerce_product_id": "", "woocommerce_variant_id": ""}
    if cint(stop_sync):
        values.update({"sync_with_woocommerce": 0, "sync_qty_with_woocommerce": 0})
    frappe.db.set_value("Item", item_code, values)
    frappe.db.commit()
    write_log(_("Link removed"), ["{0} (store id {1}): link removed{2}".format(item_code, before,
        ", sync switched off" if cint(stop_sync) else "")])
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def set_sync(items, on, stock_only=0):
    """Switch the sync (or only the stock part) on or off for items."""
    guard()
    on, codes = cint(on), codes_from(items)
    fields = ["sync_qty_with_woocommerce"] if cint(stock_only) else ["sync_with_woocommerce", "sync_qty_with_woocommerce"]
    for code in codes:
        if frappe.db.exists("Item", code):
            frappe.db.set_value("Item", code, {f: on for f in fields})
    frappe.db.commit()
    write_log(_("Stock sync switched") if cint(stock_only) else _("Sync switched"),
        ["{0} (item): {1}".format(code, "on" if on else "off") for code in codes])
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def create_on_store(item_code):
    """Create one item on the store now, exactly like the sync does (always as a draft)."""
    guard()
    from .sync_products import sync_item_with_woocommerce
    settings = frappe.get_doc("WooCommerce Config")
    if not cint(settings.enable_woocommerce):
        frappe.throw(_("The connector is switched off. Switch it on under Controls first."))
    item = frappe.db.get_value("Item", item_code, ["name", "item_code", "item_name", "item_group", "description", "woocommerce_description",
        "has_variants", "variant_of", "stock_uom", "image", "woocommerce_product_id", "woocommerce_variant_id",
        "sync_qty_with_woocommerce", "weight_per_unit", "weight_uom", "disabled"], as_dict=True)
    if not item or item.disabled:
        frappe.throw(_("Item {0} does not exist or is disabled.").format(item_code))
    if item.variant_of:
        frappe.throw(_("Create the main item; its variants go with it."))
    if item.woocommerce_product_id:
        frappe.throw(_("Item {0} is already linked.").format(item_code))
    store_request("get", "products?per_page=1&_fields=id")  # a clear message when the store is down
    frappe.db.set_value("Item", item.name, {"sync_with_woocommerce": 1, "sync_qty_with_woocommerce": 1})
    frappe.db.commit()
    item.sync_qty_with_woocommerce = 1
    with as_administrator():
        try:
            sync_item_with_woocommerce(item, settings.price_list, settings.warehouse)
        except Exception as e:
            frappe.db.rollback()
            if not frappe.db.get_value("Item", item.name, "woocommerce_product_id"):
                write_log(_("Not created on the store"), ["{0} (item): {1}".format(item.name, e)], failed=True)
                frappe.throw(cstr(e))
    product_id = cstr(frappe.db.get_value("Item", item.name, "woocommerce_product_id"))
    recheck(product_id)
    write_log(_("Created on the store"), ["{0} (store id {1}): created".format(item.name, product_id)])
    return {"ok": True, "product_id": product_id}


def linked_item(product_id):
    """Any ERPNext item (disabled ones too) that uses this store product or one of its variations."""
    found = frappe.db.sql("""SELECT name FROM `tabItem` WHERE woocommerce_product_id = %(id)s
        OR woocommerce_variant_id = %(id)s OR woocommerce_variant_id IN (
            SELECT name FROM `tabWooCommerce Store Product` WHERE parent_id = %(id)s) LIMIT 1""", {"id": product_id})
    return found[0][0] if found else None


def trash_product(client, product_id):
    """Move one product to the WordPress trash and make sure it got there.
    One by one on purpose: products/batch deletes permanently (it forces force=true)."""
    path = "products/{0}".format(cint(product_id))
    try:
        store_request("delete", path + "?force=false", client=client)
    except StoreError as e:
        if "404" not in cstr(e) and "410" not in cstr(e):  # 410 = already in the trash
            raise
    # a redirecting store can turn DELETE into GET and still answer 200
    try:
        status = store_request("get", path + "?_fields=id,status", client=client)[0].get("status")
    except StoreError as e:
        if "404" in cstr(e):
            return
        raise
    if status != "trash":
        raise StoreError(_("The store did not delete it"))


@frappe.whitelist(methods=["POST"])
def delete_from_store(products):
    """Move store products that no ERPNext item uses to the WordPress trash."""
    guard()
    products = codes_from(products)
    client = store_check.get_client()
    results, lines = [], []
    for product_id in products:
        row = frappe.db.get_value("WooCommerce Store Product", product_id,
            ["sku", "product_name", "status", "product_type"], as_dict=True)
        item = linked_item(product_id)
        if not row:
            problem = _("Not found on the store")
        elif row.product_type == "variation":
            problem = _("This is a variation; delete it inside its main product in WordPress")
        elif item:
            problem = _("Item {0} is linked to it. Remove that link first.").format(item)
        else:
            problem = None
        if problem:
            results.append({"id": product_id, "ok": False, "message": problem})
            continue
        error = None
        try:
            trash_product(client, product_id)
            frappe.db.sql("DELETE FROM `tabWooCommerce Store Product` WHERE name = %(id)s OR parent_id = %(id)s", {"id": product_id})
            frappe.db.commit()
        except StoreError as e:
            error = cstr(e)
        results.append({"id": product_id, "ok": not error, "message": error or _("Deleted")})
        lines.append("{0} (store id {1}): {2} | {3} -> trash{4}".format(row.sku or "-", product_id, row.product_name,
            row.status, " | FAILED: " + error if error else ""))
    if lines:
        write_log(_("Deleted from the store"), lines, failed=any(" | FAILED: " in l for l in lines))
    return {"results": results}


@frappe.whitelist(methods=["POST"])
def recheck(product_id):
    """Read one product from the store again."""
    guard()
    parent = frappe.db.get_value("WooCommerce Store Product", cstr(product_id), "parent_id")
    path = "products/{0}/variations/{1}".format(cint(parent), cint(product_id)) if parent else "products/{0}".format(cint(product_id))
    try:
        product = store_request("get", path)[0]
        if product.get("status") == "trash":
            raise StoreError("404")  # in the WordPress trash = no longer on the store
    except StoreError as e:
        if "404" in cstr(e) and frappe.db.exists("WooCommerce Store Product", cstr(product_id)):
            frappe.db.sql("DELETE FROM `tabWooCommerce Store Product` WHERE name = %s", cstr(product_id))
            frappe.db.commit()
            return {"gone": True}
        raise
    if parent:
        product["parent_id"] = parent
    store_check.save_product(product)
    frappe.db.commit()
    return {"ok": True}


@frappe.whitelist()
def find_products(txt=None):
    """Free store products for the link picker."""
    guard()
    like = "%{0}%".format(cstr(txt).strip())
    return frappe.db.sql("""SELECT p.product_id, p.sku, p.product_name, p.status FROM `tabWooCommerce Store Product` p
        WHERE (p.sku LIKE %(t)s OR p.product_name LIKE %(t)s OR p.product_id LIKE %(t)s)
          AND NOT EXISTS (SELECT 1 FROM `tabItem` i WHERE i.woocommerce_product_id = p.product_id AND IFNULL(i.disabled, 0) = 0)
        ORDER BY p.status = 'publish' DESC, p.sku LIMIT 12""", {"t": like}, as_dict=True)


@frappe.whitelist()
def find_items(txt=None):
    """Enabled items that are not linked yet, for the link picker."""
    guard()
    like = "%{0}%".format(cstr(txt).strip())
    return frappe.db.sql("""SELECT name AS item_code, item_name FROM `tabItem`
        WHERE IFNULL(disabled, 0) = 0 AND IFNULL(woocommerce_product_id, '') = '' AND (name LIKE %(t)s OR item_name LIKE %(t)s)
        ORDER BY name LIMIT 12""", {"t": like}, as_dict=True)


# ---------------------------------------------------------------------------
# Orders
# ---------------------------------------------------------------------------

@frappe.whitelist(methods=["POST"])
def import_order(order_id):
    """Import one store order now, with the same code as the hourly sync."""
    guard()
    from .sync_orders import import_woocommerce_order
    order = store_request("get", "orders/{0}".format(cint(order_id)))[0]
    if order.get("status") in store_check.NOT_A_SALE:
        frappe.throw(_("The order is {0} on the store, so it is not imported.").format(order.get("status")))
    started = now_datetime()
    with as_administrator():
        name = import_woocommerce_order(order, frappe.get_doc("WooCommerce Config"))
    if not name:
        reason = frappe.db.sql("""SELECT title, message FROM `tabwoocommerce Log` WHERE status = 'Error' AND creation >= %s
            ORDER BY creation DESC LIMIT 1""", started)
        # an item that is missing explains itself in the message, the others in the title
        text = (reason[0][1] if "missing" in cstr(reason[0][0]).lower() else reason[0][0]) if reason else _("See the Activity page for the reason.")
        frappe.throw(_("Order {0} was not imported. {1}").format(order_id, cstr(text)[:400]))
    write_log(_("Order imported"), ["{0} (store order): {1}".format(order_id, name)])
    frappe.db.set_value("WooCommerce Store Order", cstr(order_id), "status", "completed")
    frappe.db.commit()
    return {"sales_order": name}


@frappe.whitelist(methods=["POST"])
def mark_handled(order_id, handled=1):
    """Stop warning about an order that was dealt with outside the sync (or undo that)."""
    guard()
    if not frappe.db.exists("WooCommerce Store Order", cstr(order_id)):
        frappe.throw(_("Order {0} is not in the last check.").format(order_id))
    frappe.db.set_value("WooCommerce Store Order", cstr(order_id), "handled_by", who() if cint(handled) else None)
    frappe.db.commit()
    write_log(_("Order marked as handled") if cint(handled) else _("Order no longer marked as handled"), ["{0} (store order)".format(order_id)])
    return {"ok": True}


# ---------------------------------------------------------------------------
# Controls
# ---------------------------------------------------------------------------

@frappe.whitelist()
def get_controls():
    guard()
    s = frappe.get_doc("WooCommerce Config")
    data = {f: cint(s.get(f)) for f in SWITCHES}
    data.update({
        "alert_email": s.alert_email, "log_retention_days": get_log_retention_days(), "store": s.woocommerce_url,
        "price_list": s.price_list, "warehouses": store_check.get_refresh_warehouses(s), "company": s.company,
        "last_sync": s.last_sync_datetime, "can_edit_config": "System Manager" in frappe.get_roles(),
        "order_statuses": [r.status for r in s.woocommerce_so_status] or ["processing"],
        "import_invoice": cint(s.sync_sales_invoice), "import_payment": cint(s.import_payment),
    })
    return data


@frappe.whitelist(methods=["POST"])
def save_control(field, value=None):
    guard()
    if field in SWITCHES:
        value = cint(value)
    elif field == "log_retention_days":
        value = max(cint(value), 0)
    elif field == "alert_email":
        value = cstr(value).strip()
        if value:
            frappe.utils.validate_email_address(value, throw=True)
    else:
        frappe.throw(_("Not allowed"))
    before = frappe.db.get_single_value("WooCommerce Config", field)
    frappe.db.set_value("WooCommerce Config", None, field, value)
    frappe.db.commit()
    write_log(_("Setting changed"), ["{0}: {1} -> {2}".format(field, before, value)])
    return get_controls()


@frappe.whitelist(methods=["POST"])
def test_connection():
    guard()
    started = now_datetime()
    headers = store_request("get", "products?per_page=1&_fields=id", client=store_check.get_client(timeout=20))[1]
    return {"products": cint(headers.get("X-WP-Total")), "seconds": round(time_diff_in_seconds(now_datetime(), started), 1)}
