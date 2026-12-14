/* WooCommerce Sync dashboard. Plain JS, no desk. Data: woocommerceconnector.console.* */
(function () {
"use strict";
const BOOT = window.WOO_BOOT, API = "/api/method/woocommerceconnector.console.";
const PT = BOOT.words || {};
const t = (s, ...a) => (PT[s] || s).replace(/\{(\d)\}/g, (_, i) => a[i]);
const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const $ = (s, el) => (el || document).querySelector(s), $$ = (s, el) => [...(el || document).querySelectorAll(s)];
const LOCALE = /^pt/.test(BOOT.lang) ? "pt-PT" : "en-GB";
const num = (v, d) => v == null ? "–" : Number(v).toLocaleString(LOCALE, { minimumFractionDigits: d || 0, maximumFractionDigits: d == null ? 0 : d, useGrouping: "always" });
const money = (v) => v == null ? "–" : num(v, 2);
const signed = (v, f) => (v > 0 ? "+" : v < 0 ? "−" : "") + f(Math.abs(v));

const PATHS = {
	gauge: "M12 14l4-4M3.3 17a9 9 0 1 1 17.4 0", box: "M21 8l-9-5-9 5v8l9 5 9-5V8zM3 8l9 5 9-5M12 13v8",
	split: "M16 3h5v5M8 3H3v5M21 3l-7 7M3 3l9 9v9", bag: "M6 7h12l1 14H5L6 7zM9 10V6a3 3 0 0 1 6 0v4", pulse: "M3 12h4l3-8 4 16 3-8h4",
	sliders: "M4 6h10M18 6h2M16 4v4M4 12h2M10 12h10M8 10v4M4 18h8M16 18h4M14 16v4",
	trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5", refresh: "M21 12a9 9 0 0 1-15.5 6.2L3 16M3 12a9 9 0 0 1 15.5-6.2L21 8M21 3v5h-5M3 21v-5h5", play: "M7 4l13 8-13 8V4z", check: "M4 12.5l5 5L20 6.5",
	alert: "M12 8.5v4.5M12 16.5v.01M10.3 3.9L2.4 17.6A2 2 0 0 0 4.1 20.6h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z", info: "M12 11v5M12 8v.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z",
	x: "M6 6l12 12M18 6L6 18", search: "M20 20l-4.3-4.3M18 11a7 7 0 1 1-14 0 7 7 0 0 1 14 0z", link: "M9.5 14.5l5-5M8 11l-2.5 2.5a3.5 3.5 0 0 0 5 5L13 16M16 13l2.5-2.5a3.5 3.5 0 0 0-5-5L11 8",
	out: "M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5", up: "M12 19V5M6 11l6-6 6 6", down: "M12 5v14M6 13l6 6 6-6", side: "M4 5h16v14H4zM9 5v14", back: "M19 12H5M11 6l-6 6 6 6",
	send: "M12 16V4M7 9l5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3", sync: "M4 7h13l-3-3M20 17H7l3 3", file: "M6 3h8l4 4v14H6zM14 3v4h4",
};
const icon = (n) => '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="' + PATHS[n] + '"/></svg>';

// ------------------------------------------------------------------ server
async function api(method, args, post) {
	const query = Object.entries(args || {}).filter(([, v]) => v != null).map(([k, v]) => [k, typeof v === "object" ? JSON.stringify(v) : v]);
	const body = new URLSearchParams(query), opts = { credentials: "same-origin", headers: { Accept: "application/json" } };
	if (post) Object.assign(opts, { method: "POST", body, headers: { ...opts.headers, "X-Frappe-CSRF-Token": BOOT.csrf } });
	let res, data;
	try { res = await fetch(API + method + (post || !query.length ? "" : "?" + body), opts); }
	catch (e) { throw new Error(t("ERPNext did not answer. Check your connection and try again.")); }
	try { data = await res.json(); } catch (e) { data = {}; }
	if (res.ok) return data.message;
	let text = "";
	try { text = JSON.parse(data._server_messages).map((m) => JSON.parse(m).message).join(" "); } catch (e) { /* no message */ }
	const tmp = document.createElement("div"); tmp.innerHTML = text;
	text = tmp.textContent || (data.exception || "").split(":").slice(1).join(":").trim();
	if (res.status === 403 && !text) text = t("Your session ended. Reload the page and log in again.");
	throw new Error(text || t("The request failed ({0}).", res.status));
}

// ------------------------------------------------------------------ time
const asDate = (s) => s ? new Date(String(s).replace(" ", "T").slice(0, 19)) : null;
let skew = 0; // server clock minus browser clock
const now = () => new Date(Date.now() + skew);
function when(s) {
	const d = asDate(s); if (!d) return "–";
	const hm = d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
	return d.toDateString() === now().toDateString() ? hm : d.toLocaleDateString(LOCALE, { day: "2-digit", month: "short" }) + " " + hm;
}
const hoursAgo = (s) => s ? (now() - asDate(s)) / 36e5 : Infinity;
const nextHour = () => { const d = now(); d.setHours(d.getHours() + 1, 0, 0, 0); return d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }); };

// ------------------------------------------------------------------ what an issue means
const STOCK = ["stock_over", "stock_under", "stock_untracked", "stock_sync_off"], PRICE = ["price_low", "price_high"];
const CONFLICT = ["broken_link", "duplicate_link", "sku_mismatch", "duplicate_sku", "disabled_live", "sync_off"];
const ISSUE = {
	broken_link: { tone: "bad", label: "Store product is gone", why: (r) => t("ERPNext updates store product {0}, which no longer exists. Remove the link, or link the item to another product.", r.product_id) },
	disabled_live: { tone: "bad", label: "Disabled, still on sale", why: () => t("The item is disabled in ERPNext, so the sync ignores it, but customers can still buy it. Hide it from the store.") },
	duplicate_link: { tone: "bad", label: "Two items, one product", why: (r) => t("Also linked to {0}. Each sync overwrites the other one's price and stock.", (r.shared_with || []).join(", ")) },
	stock_over: { tone: "bad", label: "Store shows more stock", why: (r) => t("The store offers {0}, ERPNext has {1}. Customers can buy what you do not have.", num(r.store_qty), num(r.erp_qty)) },
	stock_untracked: { tone: "warn", label: "Store does not count stock", why: () => t("Stock tracking is off for this product on the store, so it never runs out. Sending the stock switches it on.") },
	price_low: { tone: "bad", label: "Cheaper on the store", why: (r) => t("The store sells it {0} below the ERPNext price.", money(r.erp_price - r.store_price)) },
	stock_under: { tone: "warn", label: "Store shows less stock", why: (r) => t("ERPNext has {0}, the store offers {1}. You are selling less than you could.", num(r.erp_qty), num(r.store_qty)) },
	price_high: { tone: "warn", label: "Dearer on the store", why: (r) => t("The store asks {0} more than the ERPNext price.", money(r.store_price - r.erp_price)) },
	duplicate_sku: { tone: "warn", label: "SKU used twice on the store", why: (r) => t("More than one store product has SKU {0}.", r.sku) },
	sku_mismatch: { tone: "warn", label: "SKU does not match", why: (r) => r.sku_owner ? t("The linked product has SKU {0}, and store product {1} has this item's own SKU. The link probably points to the wrong product.", r.sku || "–", r.sku_owner) : t("The linked store product has SKU {0}. The next time the item changes, the sync sets it to {1}.", r.sku || "–", r.item_code) },
	sync_off: { tone: "warn", label: "Sync is off", why: () => t("The product is on sale but its item is not ticked to sync, so price and stock are never updated.") },
	stock_sync_off: { tone: "", label: "Stock not synced", why: (r) => t("Stock sync is off for this item. The store shows {0}, ERPNext has {1}.", r.store_qty == null ? t("no stock count") : num(r.store_qty), num(r.erp_qty)) },
	hidden_sellable: { tone: "warn", label: "Hidden, could be sold", why: (r) => t("It has a price and {0} in stock, but is not published on the store.", num(r.erp_qty)) },
	no_price: { tone: "", label: "No price in ERPNext", why: () => t("Without a price the sync keeps the product hidden. Add an Item Price and it is published again.") },
	promotion: { tone: "", label: "Promotion on the store", why: (r) => t("A sale price of {0} is set on the store. ERPNext only controls the regular price ({1}).", money(r.sale_price), money(r.erp_price)) },
	to_create: { tone: "info", label: "Waiting to be created", why: () => t("Ticked to sync, not on the store yet. The next sync that sees it change creates it as a draft.") },
	candidate: { tone: "", label: "Not sent to the store", why: (r) => t("{0} in stock, not ticked to sync.", num(r.erp_qty)) },
};
const ORDER_OF = Object.keys(ISSUE);
const has = (r, list) => r.issues.some((i) => list.includes(i));
const mainIssues = (r) => [...r.issues].sort((a, b) => ORDER_OF.indexOf(a) - ORDER_OF.indexOf(b));
const tag = (tone, text) => '<span class="tag ' + tone + '">' + esc(text) + "</span>";
function timing(r) {
	const x = [r.stock_timing, r.price_timing];
	if (has(r, ["duplicate_link"])) return ""; // two items take turns; no date to promise
	if (x.includes("off")) return t("Nothing sends this automatically");
	if (x.includes("stuck")) return S.auto ? t("Corrected after the next sync") : t("The daily refresh corrects it tonight");
	if (x.includes("next_sync")) return t("Goes out with the next sync");
	return "";
}
const STATUS = { publish: "Published", draft: "Draft", private: "Private", pending: "Pending review" };
const storeStatus = (r) => !r.on_store ? tag("bad", t("Missing")) : tag(r.status === "publish" ? "ok" : "", t(STATUS[r.status] || r.status));

// ------------------------------------------------------------------ state
const S = { view: "overview", tab: "", q: "", group: "", sort: null, desc: false, sel: new Set(), limit: 100, stocked: true, rows: null, over: null, auto: 0, busy: {}, live: false };
const TABS = {
	products: [["all", "All linked", () => true], ["stock", "Stock differs", (r) => has(r, STOCK)], ["price", "Price differs", (r) => has(r, PRICE)],
		["conflicts", "Conflicts", (r) => has(r, CONFLICT)], ["hidden", "Hidden on the store", (r) => r.on_store && !r.live && !r.disabled], ["promo", "Promotions", (r) => has(r, ["promotion"])],
		["same", "Identical", (r) => r.on_store && !has(r, STOCK.concat(PRICE, CONFLICT)) && !r.disabled]],
	oneside: [["store", "Only on the store", (r) => r.kind === "only_store"], ["erp", "Only in ERPNext", (r) => r.kind === "only_erp"]],
};
const HINT = {
	stock: "What ERPNext can sell (in stock minus reserved, in the sync warehouses) against what the store offers.",
	price: "The ERPNext selling price valid today against the store's regular price.",
	conflicts: "Links that would send the wrong data, or no data at all.",
	hidden: "Linked products customers cannot see. Products without an ERPNext price are kept hidden on purpose.",
	promo: "Products with a sale price set on the store. ERPNext never changes sale prices.",
	store: "Store products no ERPNext item updates. When the SKU matches an item, one click links them.",
	erp: "Items ticked to sync that are not on the store yet, and items in stock that were never sent.",
};
const NAV = [["overview", "gauge", "Overview"], ["products", "box", "Products"], ["oneside", "split", "One side only"], ["orders", "bag", "Orders"], ["activity", "pulse", "Activity"], ["controls", "sliders", "Controls"]];

// ------------------------------------------------------------------ shell
function shell() {
	const rail = localStorage.getItem("woo_rail") === "1";
	$("#app").innerHTML = '<div class="shell' + (rail ? " rail" : "") + '"><aside class="side"><div class="brand"><div class="mark">' + icon("sync") + "</div><div><b>WooCommerce</b><span id=\"shop\"></span></div></div><nav>" +
		NAV.map(([k, i, l]) => '<a class="nav" data-nav="' + k + '" href="#/' + k + '" title="' + esc(t(l)) + '">' + icon(i) + "<span>" + esc(t(l)) + '</span><em data-count="' + k + '" class="mute"></em></a>').join("") +
		'</nav><div class="foot"><a class="nav" href="/app" title="' + esc(t("Back to ERPNext")) + '">' + icon("back") + "<span>" + esc(t("Back to ERPNext")) + '</span></a><button class="nav fold" title="' + esc(t("Collapse")) + '">' + icon("side") + "<span>" + esc(t("Collapse")) + "</span></button></div></aside>" +
		'<div class="main"><div class="top"><h1 id="title"></h1><div class="fresh" id="fresh"></div><button class="btn" id="b-check" title="' + esc(t("Read all products and orders from the store and compare them again. Changes nothing.")) + '">' + icon("refresh") + "<span>" + esc(t("Check the store")) + '</span></button><button class="btn pri" id="b-sync" title="' + esc(t("Run the hourly sync now")) + '">' + icon("play") + "<span>" + esc(t("Sync now")) + '</span></button></div><div class="view" id="view"></div></div></div><div class="toasts" id="toasts" role="status"></div>';
	$(".fold").onclick = () => localStorage.setItem("woo_rail", $(".shell").classList.toggle("rail") ? "1" : "0");
	$("#b-check").onclick = startCheck;
	$("#b-sync").onclick = startSync;
}
function toast(text, bad) {
	const el = document.createElement("div");
	el.className = "toast" + (bad ? " bad" : ""); el.innerHTML = icon(bad ? "alert" : "check") + "<span>" + esc(text) + "</span>";
	$("#toasts").append(el); setTimeout(() => el.remove(), bad ? 9000 : 4000);
}
const fail = (e) => toast(e.message || String(e), true);
function counts(c, orders) {
	const set = (k, n, tone) => { const el = $('[data-count="' + k + '"]'); el.textContent = n ? num(n) : ""; el.className = n ? tone || "" : "mute"; };
	set("products", c.stock + c.price + c.conflicts ? c.linked - c.in_sync : 0, c.conflicts || c.oversell || c.cheap ? "bad" : "warn");
	set("oneside", c.only_store_live + c.matches ? Math.max(c.only_store_live, c.matches) : 0, "warn");
	if (orders) set("orders", (orders.due || 0) + (orders.lost || 0) + (orders.cancelled || 0) + (orders.different || 0), orders.due || orders.lost ? "bad" : "warn");
}
function fresh(check) {
	S.read = check && check.read_on;
	$("#fresh").innerHTML = S.read ? esc(t("Store read {0}", when(S.read))) + "<br>" + esc(t("ERPNext is live")) : "";
}
// nothing to compare until the store was read once: say so instead of showing false rows
function unread() {
	if (S.read) return false;
	$("#view").innerHTML = '<div class="empty">' + icon("refresh") + "<b>" + esc(t("The store has not been read yet")) + '</b><button class="btn pri" style="margin-top:12px" id="first">' + esc(t("Read the store now")) + "</button></div>";
	$("#first").onclick = startCheck; return true;
}
function progress(p) {
	const c = !!(p.check && p.check.running), s = !!(p.sync && p.sync.running);
	S.busy = { check: c, sync: s };
	const paint = (id, on, idle, run) => { const b = $(id); b.disabled = on; b.classList.toggle("busy", on); b.innerHTML = icon(on || id === "#b-check" ? "refresh" : "play") + "<span>" + esc(t(on ? run : idle)) + "</span>"; };
	paint("#b-check", c, "Check the store", "Reading the store…");
	paint("#b-sync", s, "Sync now", "Syncing…");
}
let timer;
function poll(soon) { clearTimeout(timer); timer = setTimeout(tick, soon ? 2500 : 60000); }
async function tick() {
	if (document.hidden) return poll();
	try {
		const was = S.busy, p = await api("get_progress"), seen = S.lastCheck;
		progress(p); S.lastCheck = p.last && p.last.name;
		const done = (was.check && !S.busy.check) || (was.sync && !S.busy.sync);
		if (done && p.last && p.last.status === "Failed") toast(t("The store could not be read. {0}", p.last.error), true);
		else if (was.check && !S.busy.check) toast(t("The store was read again."));
		// never pull the table away from someone working in it
		if (done || (seen !== S.lastCheck && !S.sel.size && !$(".drawer") && !$("dialog"))) refresh();
	} catch (e) { /* next tick tries again */ }
	poll(S.busy.check || S.busy.sync);
}
async function startCheck() { try { progress(await api("start_check", {}, true)); poll(true); } catch (e) { fail(e); } }
async function startSync() { try { progress(await api("start_sync", {}, true)); poll(true); toast(t("Sync started. The store is read again when it ends.")); } catch (e) { fail(e); } }

// ------------------------------------------------------------------ routing
function route() {
	const [view, tab] = location.hash.replace(/^#\//, "").split("/");
	const known = NAV.find((n) => n[0] === view);
	const changed = S.view !== (known ? view : "overview") || S.tab !== (tab || "");
	S.view = known ? view : "overview"; S.tab = tab || "";
	if (changed) { S.sel.clear(); S.limit = 100; S.sort = null; S.group = ""; S.calm = false; if (!tab) S.q = ""; }
	closeDrawer();
	$$("[data-nav]").forEach((a) => { const on = a.dataset.nav === S.view; a.classList.toggle("on", on); on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"); });
	$("#title").textContent = t(NAV.find((n) => n[0] === S.view)[2]);
	$("#view").className = "view" + (["products", "oneside"].includes(S.view) ? " fill" : ""); $("#view").scrollTop = 0;
	refresh(true);
}
const skeleton = () => { $("#view").innerHTML = '<div class="skel" style="height:56px"></div><div class="skel" style="height:220px"></div><div class="skel" style="height:160px"></div>'; };
async function refresh(first) {
	const view = S.view, load = { overview: overview, products: products, oneside: products, orders: orders, activity: activity, controls: controls }[view];
	if (first && !(S.rows && (view === "products" || view === "oneside"))) skeleton();
	else if (first) drawTable();
	try { await load(() => S.view === view); }
	catch (e) { if (S.view === view) { $("#view").innerHTML = '<div class="empty">' + icon("alert") + "<b>" + esc(t("This page could not be loaded")) + "</b><p>" + esc(e.message) + '</p><button class="btn">' + esc(t("Try again")) + "</button></div>"; $("#view .btn").onclick = () => refresh(true); } }
}

// ------------------------------------------------------------------ overview
function todo(d) {
	const c = d.counts, o = d.orders, list = [], add = (n, tone, title, text, href, fix) => n && list.push({ n, tone, title, text, href, fix });
	add(o.due, "bad", t("Orders not imported"), t("Paid on the store, no Sales Order in ERPNext yet."), "orders/open");
	add(o.lost, "bad", t("Orders closed without a Sales Order"), t("Completed on the store but never imported. The sync does not look at them again."), "orders/open");
	add(c.oversell, "bad", t("Products that can be oversold"), c.oversell_units ? t("The store offers {0} units more than ERPNext has.", num(c.oversell_units)) : t("The store offers stock that ERPNext does not have."), "products/stock", "oversell");
	add(c.disabled_live, "bad", t("Disabled items still on sale"), t("Disabled in ERPNext, so the sync no longer touches them, but still published."), "products/conflicts", "disabled_live");
	add(c.cheap, "bad", t("Products sold below your price"), t("Together {0} {1} under the ERPNext price, counting one unit of each.", money(c.cheap_amount), d.config.currency || ""), "products/price", "cheap");
	add(c.broken_link, "bad", t("Links to products that are gone"), t("Deleted on the store. These items are never updated."), "products/conflicts");
	add(c.conflicts - c.broken_link - c.disabled_live > 0 ? c.conflicts - c.broken_link - c.disabled_live : 0, "warn", t("Other link conflicts"), t("SKUs that do not match, shared links, or the sync switched off on a live product."), "products/conflicts");
	add(o.cancelled, "warn", t("Cancelled on the store, open in ERPNext"), t("The Sales Order is still active and keeps stock reserved."), "orders/open");
	add(o.different, "warn", t("Order totals that differ"), t("The Sales Order is not worth what the customer paid."), "orders/open");
	add(c.matches, "warn", t("Store products you can link in one click"), t("Their SKU matches an ERPNext item that is not linked."), "oneside/store", "matches");
	const rest = c.only_store_live - c.matches;
	add(rest > 0 ? rest : 0, "warn", t("Published products without an item"), t("ERPNext never updates their price or stock."), "oneside/store");
	const shown = c.oversell + c.cheap, other = c.different + 0 - shown;
	add(other > 0 ? other : 0, c.stuck ? "warn" : "", t("Other price and stock differences"), c.stuck ? t("In total {0} differences will not go out with the next sync.", num(c.stuck)) : t("All of them go out with the next sync."), "products/stock", "differences");
	add(c.hidden_sellable, "warn", t("In stock and priced, but hidden"), t("Linked products customers cannot see on the store."), "products/hidden", "hidden_sellable");
	add(c.to_create, "", t("Items waiting to be created on the store"), d.config.create ? t("Created as drafts by the sync.") : t("Creating products is switched off under Controls."), "oneside/erp");
	add(c.candidates, "", t("Items in stock that are not on the store"), t("Not ticked to sync. Send the ones you want to sell online."), "oneside/erp");
	add(c.no_price, "", t("Linked items without a price"), t("Kept hidden on the store until they have a price in {0}.", d.config.price_list || "–"), "products/hidden");
	return list;
}
function verdict(d, list) {
	const g = d.config, last = d.check.last, run = d.runs[0], v = (tone, title, text, btn) => ({ tone, title, text, btn });
	if (!d.check.read_on) return last && last.status === "Failed" ? v("bad", t("The store could not be read"), last.error, true) : v("warn", t("Read the store once to start"), t("The dashboard compares a copy of the store with ERPNext. Reading it changes nothing and takes about a minute."), true);
	if (!g.enabled) return v("bad", t("The connector is switched off"), t("Nothing is sent to the store and no orders come in. Switch it on under Controls."));
	if (last.status === "Failed") return v("bad", t("The store could not be read"), last.error + " " + t("The figures below are from {0}.", when(d.check.read_on)), true);
	if (run && (run.state === "failed" || run.state === "interrupted")) return v("bad", t("The last sync failed"), run.message || t("It started at {0} and never finished.", when(run.started)));
	if (g.hourly && hoursAgo(d.last_good_run && d.last_good_run.started) > 2.2) return v("bad", t("No sync has finished in the last two hours"), t("Check that the scheduler and the background workers are running."));
	const open = list.filter((x) => x.tone), bad = open.some((x) => x.tone === "bad");
	const same = t("{0} of {1} linked products are identical on both sides.", num(d.counts.in_sync), num(d.counts.linked)) + " " + (g.hourly ? t("Next sync around {0}.", nextHour()) : t("The hourly sync is switched off."));
	if (!open.length) return v("", t("The store matches ERPNext"), same);
	return v(bad ? "bad" : "warn", open.length === 1 ? t("One thing needs your attention") : t("{0} things need your attention", open.length), same);
}
async function overview(current) {
	const d = await api("get_overview"); if (!current()) return;
	S.over = d; S.auto = d.config.auto_correct; skew = asDate(d.now) - new Date(); S.lastCheck = d.check.last && d.check.last.name;
	progress(d.progress); if (S.busy.check || S.busy.sync) poll(true);
	counts(d.counts, d.orders); fresh(d.check); $("#shop").textContent = (d.config.store || "").replace(/^https?:\/\/|\/$/g, "");
	const list = d.check.read_on ? todo(d) : [], v = verdict(d, list), c = d.counts, g = d.config;
	const free = c.only_store, parts = [["s-same", c.in_sync, t("Identical"), "products/same"], ["s-diff", c.different, t("Price or stock differs"), "products/stock"], ["s-conf", c.conflicts, t("Conflict"), "products/conflicts"], ["s-free", free, t("Not linked to an item"), "oneside/store"]].filter((p) => p[1]);
	const row = (x) => '<li class="' + x.tone + '">' + icon(x.tone ? "alert" : "info") + '<span class="n">' + num(x.n) + "</span><div><b>" + esc(x.title) + "</b><p>" + esc(x.text) + '</p></div><div class="acts">' + (x.fix ? '<button class="btn sm" data-fix="' + x.fix + '">' + esc(FIX[x.fix].button()) + "</button>" : "") + '<a class="btn sm" href="#/' + x.href + '">' + esc(t("Review")) + "</a></div></li>";
	$("#view").innerHTML =
		'<div class="verdict ' + v.tone + '"><div class="sig">' + icon(v.tone ? "alert" : "check") + "</div><div><h2>" + esc(v.title) + "</h2><p>" + esc(v.text) + "</p>" + (v.btn ? '<button class="btn pri" style="margin-top:12px" id="first">' + icon("refresh") + esc(t("Read the store now")) + "</button>" : "") + "</div></div>" +
		'<div class="cols"><div class="stack">' +
		(d.check.read_on ? '<section class="panel"><header><h2>' + esc(t("What needs attention")) + "</h2></header>" + (list.length ? '<ul class="todo">' + list.map(row).join("") + "</ul>" : '<div class="empty">' + icon("check") + "<b>" + esc(t("Nothing to do")) + "</b><p>" + esc(t("Prices, stock, links and orders agree on both sides.")) + "</p></div>") + "</section>" +
		'<section class="panel"><header><h2>' + esc(t("Store catalogue")) + "</h2><p>" + esc(t("{0} products, {1} published", num(c.store), num(c.store_live))) + '</p></header><div class="body"><div class="bar">' + parts.map((p) => '<button class="' + p[0] + '" style="flex:' + p[1] + '" data-go="' + p[3] + '" data-tip="' + esc(p[2] + ": " + num(p[1])) + '" aria-label="' + esc(p[2] + ": " + num(p[1])) + '"></button>').join("") + '</div><div class="legend">' + parts.map((p) => '<a href="#/' + p[3] + '"><i class="dot ' + p[0] + '"></i>' + esc(p[2]) + " <b>" + num(p[1]) + "</b></a>").join("") + "</div></div></section>" +
		history(d.history) : problemsPanel(d)) + '</div><div class="stack">' + syncPanel(d) + (d.check.read_on ? ordersPanel(d) + problemsPanel(d) : "") + "</div></div>";
	$$("[data-go]").forEach((b) => b.onclick = () => location.hash = "#/" + b.dataset.go);
	$$("[data-fix]").forEach((b) => b.onclick = () => FIX[b.dataset.fix].run());
	$$("[data-log]").forEach((b) => b.onclick = () => openLog(b.dataset.log));
	if ($("#first")) $("#first").onclick = startCheck;
}
function syncPanel(d) {
	const g = d.config, good = d.last_good_run, on = (v) => v ? tag("ok", t("On")) : tag("", t("Off"));
	const cells = [], byHour = {}, top = now(); top.setMinutes(0, 0, 0);
	d.runs.forEach((r) => { const k = Math.floor(asDate(r.started) / 36e5); if (!byHour[k] || r.state !== "ok") byHour[k] = r; });
	const longest = Math.max(1, ...d.runs.map((r) => r.seconds || 0)), span = 48;
	for (let i = span - 1; i >= 0; i--) {
		const at = new Date(top - i * 36e5), r = byHour[Math.floor(at / 36e5)];
		const label = r ? when(r.started) + " · " + t(RUN[r.state]) + (r.seconds != null ? " · " + num(r.seconds) + " s" : "") : when(at.getFullYear() + "-" + String(at.getMonth() + 1).padStart(2, "0") + "-" + String(at.getDate()).padStart(2, "0") + " " + String(at.getHours()).padStart(2, "0") + ":00:00") + " · " + t("no sync");
		cells.push('<i class="' + (r ? r.state : "none") + '" style="height:' + (r ? Math.max(14, Math.round((r.seconds || 0) / longest * 100)) : 0) + '%" data-tip="' + esc(label) + '"></i>');
	}
	const failed = d.runs.filter((r) => r.state === "failed" || r.state === "interrupted").length;
	return '<section class="panel"><header><h2>' + esc(t("Automatic sync")) + '</h2><a href="#/controls">' + esc(t("Change")) + '</a></header><div class="body"><dl class="facts"><dt>' + esc(t("Hourly sync")) + "</dt><dd>" + on(g.enabled && g.hourly) + "</dd><dt>" + esc(t("Last finished")) + "</dt><dd>" + (good ? when(good.started) + " · " + num(good.seconds) + " s" : "–") + "</dd><dt>" + esc(t("Sends stock")) + "</dt><dd>" + on(g.stock) + "</dd><dt>" + esc(t("Price list")) + "</dt><dd>" + esc(g.price_list || "–") + "</dd><dt>" + esc(t("Warehouses")) + "</dt><dd>" + esc(g.warehouses.join(", ") || "–") + '</dd></dl><div class="runs" role="img" aria-label="' + esc(t("Syncs in the last 48 hours: {0}, failed: {1}", d.runs.length, failed)) + '">' + cells.join("") + '</div><div class="axis"><span>' + esc(t("48 hours ago")) + "</span><span>" + (failed ? '<span class="t-bad">' + esc(t("{0} failed", failed)) + "</span>" : esc(t("none failed"))) + "</span><span>" + esc(t("now")) + "</span></div></div></section>";
}
function ordersPanel(d) {
	return '<section class="panel"><header><h2>' + esc(t("Latest store orders")) + '</h2><a href="#/orders">' + esc(t("All orders")) + "</a></header>" + (d.recent_orders.length ? '<div class="body"><table class="mini"><tbody>' + d.recent_orders.map((o) => "<tr><td><b>#" + esc(o.order_number) + '</b><span class="why">' + when(o.placed_on) + "</span></td><td>" + orderTag(o) + '</td><td class="num">' + money(o.total) + "</td></tr>").join("") + "</tbody></table></div>" : '<div class="body dim">' + esc(t("No orders on the store in the last 90 days.")) + "</div>") + "</section>";
}
function problemsPanel(d) {
	if (!d.errors.length) return "";
	return '<section class="panel"><header><h2>' + esc(t("Problems this week")) + '</h2><a href="#/activity">' + esc(t("All activity")) + '</a></header><div class="body"><table class="mini"><tbody>' + d.errors.map((e) => '<tr class="go" data-log="' + esc(e.log) + '" tabindex="0"><td>' + tag(e.status === "Error" ? "bad" : "warn", t(e.status)) + '<span class="why" style="overflow-wrap:anywhere">' + esc(e.reason || e.title) + '</span></td><td class="num">' + num(e.count) + "×</td></tr>").join("") + "</tbody></table></div></section>";
}
function history(rows) {
	const val = (r) => Math.max(0, r.linked - r.in_sync), top = Math.max(1, ...rows.map(val));
	const day = (s) => asDate(s + " 12:00:00").toLocaleDateString(LOCALE, { day: "2-digit", month: "short" });
	return '<section class="panel"><header><h2>' + esc(t("Products that differed, per day")) + "</h2><p>" + esc(t("Last reading of each day")) + '</p></header><div class="body">' + (rows.length < 2 ? '<p class="dim">' + esc(t("The store is read after every sync. From tomorrow this shows whether differences are growing or shrinking.")) + "</p>" :
		'<div class="axis"><span>' + num(top) + '</span></div><div class="chart">' + rows.map((r) => '<div class="' + (val(r) ? "" : "zero") + '" style="height:' + Math.max(2, val(r) / top * 118) + 'px" data-tip="' + esc(day(r.day) + ": " + t("{0} of {1} differ", num(val(r)), num(r.linked)) + " · " + t("stock {0}, price {1}, conflicts {2}", r.stock_different, r.price_different, r.conflicts)) + '"></div>').join("") + '</div><div class="axis" style="margin-top:6px"><span>' + day(rows[0].day) + "</span><span>" + day(rows[rows.length - 1].day) + "</span></div>") + "</div></section>";
}

// ------------------------------------------------------------------ products
const COLS = {
	linked: [["item_code", "Item"], ["status", "On the store"], ["erp_qty", "ERPNext stock", 1], ["store_qty", "Store stock", 1], ["dq", "Difference", 1], ["erp_price", "ERPNext price", 1], ["store_price", "Store price", 1], ["dp", "Difference", 1], ["sit", "Situation"]],
	store: [["sku", "Store product"], ["status", "On the store"], ["store_qty", "Store stock", 1], ["store_price", "Store price", 1], ["match", "Matching ERPNext item"], ["act", ""]],
	erp: [["item_code", "Item"], ["item_group", "Item group"], ["erp_qty", "Can be sold", 1], ["erp_price", "ERPNext price", 1], ["sit", "Situation"], ["act", ""]],
};
const key = (r) => r.kind === "only_store" ? "p" + r.product_id : "i" + r.item_code;
const risk = (r) => { // what costs money first
	const i = ORDER_OF.indexOf(mainIssues(r)[0]), live = r.live ? 0 : 100;
	return (i < 0 ? 900 : i * 2) + live + (r.kind === "only_store" ? (r.match ? -50 : 0) : 0);
};
const value = (r, k) => k === "dq" ? (r.store_qty == null ? null : r.store_qty - r.erp_qty) : k === "dp" ? (r.store_price == null || !r.erp_price ? null : r.store_price - r.erp_price) : k === "sit" ? risk(r) : k === "match" ? (r.match ? r.match.item_code : "~") : k === "sku" ? r.sku || "~" : r[k];
async function products(current) {
	const d = await api("get_products"); if (!current()) return;
	S.rows = d.rows; S.copy = d.has_copy; S.counts = d.counts; counts(d.counts, S.over && S.over.orders); fresh(d.check); if (unread()) return;
	drawTable();
}
const tabOf = () => { const l = TABS[S.view]; return l.find((x) => x[0] === S.tab) || l[0]; };
// "with stock" counts both sides: an item sold out in ERPNext but offered by the store must stay visible
const stocked = (r) => r.erp_qty > 0 || r.store_qty > 0 || r.template || r.type === "variable" || has(r, ["stock_untracked"]);
const whole = () => S.rows.filter((r) => S.view === "products" ? r.kind === "linked" : r.kind !== "linked");
const base = () => S.stocked ? whole().filter(stocked) : whole();
function shownRows() {
	const q = S.q.trim().toLowerCase(), test = tabOf()[2];
	let rows = base().filter((r) => test(r) && (!S.group || r.item_group === S.group) && (!S.calm || r.live || r.kind === "only_erp") &&
		(!q || [r.item_code, r.item_name, r.store_name, r.sku, r.product_id, r.brand].some((v) => v && String(v).toLowerCase().includes(q))));
	const k = S.sort || "sit", dir = S.sort && S.desc ? -1 : 1;
	return rows.sort((a, b) => {
		const x = value(a, k), y = value(b, k);
		if (x == null || y == null) return (x == null) - (y == null);
		return dir * (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true })) || String(a.item_code || a.sku).localeCompare(String(b.item_code || b.sku));
	});
}
function drawTable() {
	const tab = tabOf(), all = base(), hidden = S.stocked ? whole().filter((r) => tab[2](r) && !stocked(r)).length : 0, groups = [...new Set(all.map((r) => r.item_group).filter(Boolean))].sort();
	const focus = document.activeElement && document.activeElement.id === "q";
	$("#view").innerHTML = '<div class="tabs" role="tablist">' + TABS[S.view].map((x) => '<a role="tab" aria-selected="' + (x === tab) + '" class="' + (x === tab ? "on" : "") + '" href="#/' + S.view + "/" + x[0] + '">' + esc(t(x[1])) + "<em>" + num(all.filter(x[2]).length) + "</em></a>").join("") + "</div>" +
		(HINT[tab[0]] ? '<p class="hint">' + esc(t(HINT[tab[0]])) + "</p>" : "") +
		'<div class="bar-tools"><label class="search">' + icon("search") + '<input id="q" class="field" type="search" placeholder="' + esc(t("Code, name, SKU or store ID")) + '" aria-label="' + esc(t("Search")) + '" value="' + esc(S.q) + '"></label>' +
		(tab[0] !== "store" ? '<select id="group" class="field" aria-label="' + esc(t("Item group")) + '"><option value="">' + esc(t("All item groups")) + "</option>" + groups.map((g) => "<option" + (g === S.group ? " selected" : "") + ">" + esc(g) + "</option>").join("") + "</select>" : "") +
		(tab[0] !== "erp" && tab[0] !== "hidden" ? '<label class="chk"><input type="checkbox" id="calm"' + (S.calm ? " checked" : "") + "> " + esc(t("Only published")) + "</label>" : "") +
		'<label class="chk" title="' + esc(t("Stock in ERPNext or on the store")) + '"><input type="checkbox" id="stocked"' + (S.stocked ? " checked" : "") + "> " + esc(t("Only with stock")) + "</label>" +
		(hidden ? '<span class="dim">' + esc(hidden === 1 ? t("1 without stock hidden") : t("{0} without stock hidden", num(hidden))) + "</span>" : "") +
		'<div class="end"><span id="shown"></span><button class="btn sm" id="csv">' + icon("file") + esc(t("Export")) + '</button></div></div><div id="bulk"></div><div class="table" id="table"></div>';
	$("#q").oninput = (e) => { S.q = e.target.value; S.limit = 100; drawRows(); };
	if (focus) { $("#q").focus(); $("#q").setSelectionRange(S.q.length, S.q.length); }
	if ($("#group")) $("#group").onchange = (e) => { S.group = e.target.value; S.limit = 100; drawRows(); };
	if ($("#calm")) $("#calm").onchange = (e) => { S.calm = e.target.checked; S.limit = 100; drawRows(); };
	$("#stocked").onchange = (e) => {
		S.stocked = e.target.checked; S.limit = 100;
		if (S.stocked) S.rows.forEach((r) => stocked(r) || S.sel.delete(key(r))); // never act on rows out of sight
		drawTable(); $("#stocked").focus();
	};
	$("#csv").onclick = exportRows;
	drawRows();
}
const colset = () => S.view === "products" ? "linked" : tabOf()[0];
// Each tab shows the figures it is about; the differences need the room on a small laptop.
const skip = () => ({ stock: ["erp_price", "store_price", "dp"], price: ["erp_qty", "store_qty", "dq"] }[S.view === "products" && tabOf()[0]] || ["dq", "dp"]);
const colsOf = (set) => set === "linked" ? COLS.linked.filter((c) => !skip().includes(c[0])) : COLS[set];
function situation(r) {
	const list = mainIssues(r);
	if (!list.length) return r.disabled ? tag("", t("Disabled in ERPNext")) : tag("ok", t("Identical"));
	const first = ISSUE[list[0]], more = list.length > 1 ? list.slice(1).map((i) => t(ISSUE[i].label)).join(", ") : "", late = timing(r);
	return tag(first.tone, t(first.label)) + (more ? '<span class="why">' + esc(more) + "</span>" : "") + (late ? '<span class="why">' + esc(late) + "</span>" : "");
}
function rowHtml(r, set) {
	const id = key(r), dq = value(r, "dq"), dp = value(r, "dp"), flag = (list) => has(r, list) ? ISSUE[mainIssues(r).find((i) => list.includes(i))].tone : "";
	const who = (a, b) => '<td class="who"><b>' + esc(a) + "</b><span>" + esc(b) + "</span></td>";
	const box = '<td><input type="checkbox" data-sel="' + esc(id) + '"' + (S.sel.has(id) ? " checked" : "") + ' aria-label="' + esc(t("Select")) + '"></td>';
	let cells;
	if (set === "linked") {
		const fig = (tone, v) => '<td class="num' + (tone ? " t-" + tone : "") + '">' + v + "</td>", s = flag(STOCK), p = flag(PRICE);
		const td = { item_code: who(r.item_code, r.item_name), status: "<td>" + storeStatus(r) + "</td>", erp_qty: fig("", num(r.erp_qty)),
			store_qty: fig(s, r.store_qty == null ? '<span class="dim">' + (r.on_store && !r.template ? esc(t("not counted")) : "–") + "</span>" : num(r.store_qty)), dq: fig(s, dq && !r.disabled ? signed(dq, num) : ""),
			erp_price: fig("", r.erp_price ? money(r.erp_price) : '<span class="dim">' + esc(t("none")) + "</span>"), store_price: fig(p, r.on_store && !r.template ? money(r.store_price) : "–"), dp: fig(p, dp && !r.disabled ? signed(dp, money) : ""), sit: '<td class="sit">' + situation(r) + "</td>" };
		cells = colsOf(set).map((c) => td[c[0]]).join("");
	}
	else if (set === "store") cells = who(r.sku || t("No SKU"), r.store_name) + "<td>" + storeStatus(r) + '</td><td class="num">' + (r.store_qty == null ? '<span class="dim">' + esc(t("not counted")) + "</span>" : num(r.store_qty)) + '</td><td class="num">' + money(r.store_price) + "</td><td>" + (r.match ? "<b>" + esc(r.match.item_code) + '</b><span class="why">' + esc(r.match.disabled ? t("disabled in ERPNext") : r.match.exact ? t("same SKU") : t("almost the same SKU, check it")) + "</span>" : r.taken_by ? '<span class="why">' + esc(t("{0} is linked to another store product ({1})", r.taken_by.item_code, r.taken_by.product_id)) + "</span>" : '<span class="dim">' + esc(t("none found")) + "</span>") + '</td><td class="num">' + (r.match && !r.match.disabled ? '<button class="btn sm" data-act="link">' + icon("link") + esc(t("Link")) + "</button> " : "") + (r.type === "variation" ? "" : '<button class="btn sm danger" data-act="trash" title="' + esc(t("Delete from the store")) + '" aria-label="' + esc(t("Delete {0} from the store", r.sku || r.store_name)) + '">' + icon("trash") + "</button>") + "</td>";
	else cells = who(r.item_code, r.item_name) + "<td>" + esc(r.item_group) + '</td><td class="num">' + num(r.erp_qty) + '</td><td class="num">' + (r.erp_price ? money(r.erp_price) : '<span class="dim">' + esc(t("none")) + "</span>") + '</td><td class="sit">' + situation(r) + '</td><td class="num"><button class="btn sm" data-act="create">' + icon("send") + esc(t("Create on the store")) + "</button></td>";
	return '<tr class="go' + (S.sel.has(id) ? " sel" : "") + '" data-key="' + esc(id) + '">' + box + cells + "</tr>";
}
function drawRows() {
	const rows = S.shown = shownRows(), set = colset(), box = $("#table");
	$("#shown").textContent = rows.length === 1 ? t("1 product") : t("{0} products", num(rows.length));
	if (!rows.length) {
		const filtered = S.q || S.group || S.calm, none = !S.copy && S.view !== "oneside", noStock = !filtered && !none && S.stocked && whole().some(tabOf()[2]);
		box.innerHTML = '<div class="empty">' + icon(filtered || none ? "search" : "check") + "<b>" + esc(filtered ? t("Nothing matches these filters") : none ? t("The store has not been read yet") : noStock ? t("Nothing with stock here") : t("Nothing here")) + "</b><p>" + esc(filtered ? t("Try a shorter search, or clear the filters.") : none ? t("Read it once to compare it with ERPNext.") : noStock ? t("The products in this list have no stock on either side.") : t("No product is in this situation right now.")) + "</p>" + (noStock ? '<button class="btn">' + esc(t("Show them")) + "</button>" : filtered ? '<button class="btn">' + esc(t("Clear filters")) + "</button>" : none ? '<button class="btn pri">' + esc(t("Read the store now")) + "</button>" : "") + "</div>";
		if ($(".btn", box)) $(".btn", box).onclick = noStock ? () => { S.stocked = false; drawTable(); } : filtered ? () => { S.q = S.group = ""; S.calm = false; drawTable(); } : startCheck;
		return bulk();
	}
	const sorted = (c) => S.sort === c[0] ? icon(S.desc ? "down" : "up") : "";
	box.innerHTML = '<table><thead><tr><th style="width:34px"><input type="checkbox" id="all" aria-label="' + esc(t("Select all shown")) + '"></th>' + colsOf(set).map((c) => '<th class="' + (c[2] ? "num" : "") + '"' + (S.sort === c[0] ? ' aria-sort="' + (S.desc ? "descending" : "ascending") + '"' : "") + ">" + (c[0] === "act" ? "" : '<button data-sort="' + c[0] + '">' + esc(t(c[1])) + sorted(c) + "</button>") + "</th>").join("") + "</tr></thead><tbody>" + rows.slice(0, S.limit).map((r) => rowHtml(r, set)).join("") + "</tbody></table>" + (rows.length > S.limit ? '<div class="more">' + esc(t("Showing {0} of {1}. Scroll for more.", num(S.limit), num(rows.length))) + "</div>" : "");
	box.onscroll = () => { if (S.limit < rows.length && box.scrollTop + box.clientHeight > box.scrollHeight - 400) { const at = box.scrollTop; S.limit += 200; drawRows(); box.scrollTop = at; } };
	$$("[data-sort]", box).forEach((b) => b.onclick = () => { const k = b.dataset.sort; if (S.sort === k) { if (S.desc) { S.sort = null; S.desc = false; } else S.desc = true; } else { S.sort = k; S.desc = false; } drawRows(); });
	const all = $("#all"); all.checked = rows.every((r) => S.sel.has(key(r))); all.indeterminate = !all.checked && rows.some((r) => S.sel.has(key(r)));
	all.onchange = () => { rows.forEach((r) => all.checked ? S.sel.add(key(r)) : S.sel.delete(key(r))); drawRows(); };
	$("tbody", box).onclick = (e) => {
		const tr = e.target.closest("tr"), r = rows.find((x) => key(x) === tr.dataset.key), act = e.target.closest("[data-act]");
		if (act) return act.dataset.act === "trash" ? removeProducts([r]) : act.dataset.act === "link" ? askLink(r, r.match.item_code) : createItems([r]);
		if (e.target.dataset.sel != null) { e.target.checked ? S.sel.add(key(r)) : S.sel.delete(key(r)); tr.classList.toggle("sel", e.target.checked); return bulk(); }
		if (e.target.closest("td").cellIndex === 0) return $("input", tr).click();
		openRow(r);
	};
	bulk();
}
const selected = () => S.rows.filter((r) => S.sel.has(key(r)));
function bulk() {
	const rows = selected(), set = colset(), box = $("#bulk");
	if (!rows.length) return box.innerHTML = "";
	const btn = (id, i, label, cls) => '<button class="btn sm ' + (cls || "") + '" data-b="' + id + '">' + (i ? icon(i) : "") + esc(t(label)) + "</button>";
	box.innerHTML = '<div class="bulk"><b>' + esc(rows.length === 1 ? t("1 selected") : t("{0} selected", num(rows.length))) + "</b>" + (set === "linked" ? btn("push", "send", "Send price and stock", "pri") + btn("price", "", "Price only") + btn("stock", "", "Stock only") + btn("publish", "", "Publish") + btn("hide", "", "Hide") + btn("on", "", "Sync on") + btn("off", "", "Sync off") : set === "store" ? btn("link", "link", "Link to the matching items", "pri") + btn("publish", "", "Publish") + btn("hide", "", "Hide") + btn("trash", "trash", "Delete from the store", "danger") : btn("create", "send", "Create on the store", "pri") + btn("off", "", "Do not sync")) + btn("clear", "", "Clear selection", "bare") + "</div>";
	const run = { push: () => sendItems(rows, 1, 1), price: () => sendItems(rows, 1, 0), stock: () => sendItems(rows, 0, 1), publish: () => visibility(rows, 1), hide: () => visibility(rows, 0), on: () => switchSync(rows, 1), off: () => switchSync(rows, 0), link: () => linkMatches(rows), trash: () => removeProducts(rows), create: () => createItems(rows), clear: () => { S.sel.clear(); drawRows(); } };
	$$("[data-b]", box).forEach((b) => b.onclick = run[b.dataset.b]);
}
function exportRows() {
	const set = colset(), cols = COLS[set].filter((c) => c[0] !== "act" && c[0] !== "sit" && c[0] !== "match"), cell = (v) => typeof v === "number" ? String(v) : '"' + String(v == null ? "" : v).replace(/"/g, '""').replace(/^([=+\-@])/, "'$1") + '"';
	const head = ["item_name", "store_name"].concat(cols.map((c) => c[0]), ["sku", "product_id", "situation"]);
	const lines = S.shown.map((r) => [r.item_name, r.store_name].concat(cols.map((c) => value(r, c[0])), [r.sku, r.product_id, mainIssues(r).map((i) => t(ISSUE[i].label)).join("; ") || (r.match ? r.match.item_code : "")]).map(cell).join(","));
	const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob(["﻿" + head.join(",") + "\n" + lines.join("\n")], { type: "text/csv" }));
	a.download = "woocommerce-" + S.view + "-" + tabOf()[0] + ".csv"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

// ------------------------------------------------------------------ dialogs and batches
function ask(title, lines, button, danger) {
	return new Promise((resolve) => {
		const d = document.createElement("dialog");
		d.innerHTML = '<div class="in"><h2>' + esc(title) + "</h2>" + [].concat(lines).filter(Boolean).map((l) => "<p>" + esc(l) + "</p>").join("") + '<div class="go"><button class="btn" data-no>' + esc(t("Cancel")) + '</button><button class="btn ' + (danger ? "danger" : "pri") + '" data-yes>' + esc(button) + "</button></div></div>";
		document.body.append(d); d.showModal();
		const end = (v) => { d.close(); d.remove(); resolve(v); };
		$("[data-yes]", d).onclick = () => end(true); $("[data-no]", d).onclick = () => end(false); d.oncancel = (e) => { e.preventDefault(); end(false); };
		$(danger ? "[data-no]" : "[data-yes]", d).focus(); // Enter must never confirm a risky step by accident
	});
}
// Small groups one after the other: progress is real, and it can be stopped in between.
async function batch(title, ids, size, call) {
	const d = document.createElement("dialog"), bad = []; let done = 0, good = 0, stop = false;
	d.innerHTML = '<div class="in"><h2>' + esc(title) + '</h2><p data-p></p><div class="meter"><i style="width:0"></i></div><ul data-bad></ul><div class="go"><button class="btn" data-x>' + esc(t("Stop")) + "</button></div></div>";
	document.body.append(d); d.showModal(); d.oncancel = (e) => e.preventDefault();
	const x = $("[data-x]", d), p = $("[data-p]", d);
	x.onclick = () => { stop = true; x.disabled = true; };
	for (let i = 0; i < ids.length && !stop; i += size) {
		p.textContent = t("{0} of {1}", num(done), num(ids.length));
		const part = ids.slice(i, i + size);
		try { const res = await call(part); res.forEach((r) => r.ok ? good++ : bad.push(r)); }
		catch (e) { part.forEach((id) => bad.push({ name: id, message: e.message })); if (bad.length >= size * 3 && !good) stop = true; }
		done += part.length; $(".meter i", d).style.width = done / ids.length * 100 + "%";
	}
	const left = ids.length - done;
	if (!bad.length && !left) { d.close(); d.remove(); toast(good === 1 ? t("Done: 1 product.") : t("Done: {0} products.", num(good))); }
	else {
		$("h2", d).textContent = good ? t("Partly done") : t("Nothing was changed");
		p.textContent = t("{0} done, {1} not done", num(good), num(bad.length)) + (left ? ", " + t("{0} not started", num(left)) : "") + ".";
		$("[data-bad]", d).innerHTML = bad.slice(0, 60).map((r) => "<li><b>" + esc(r.name) + "</b> " + esc(r.message) + "</li>").join("");
		await new Promise((r) => { x.disabled = false; x.textContent = t("Close"); x.onclick = r; d.oncancel = r; x.focus(); });
		d.close(); d.remove();
	}
	S.sel.clear(); closeDrawer(); await refresh();
}
const codeName = (r) => ({ ...r, name: r.item_code });
async function sendItems(rows, price, stock) {
	rows = rows.filter((r) => r.kind === "linked");
	const want = rows.filter((r) => (price && has(r, PRICE)) || (stock && has(r, STOCK)));
	if (!want.length) return toast(t("Nothing to send: these products already match."));
	const np = price ? want.filter((r) => has(r, PRICE)).length : 0, nq = stock ? want.filter((r) => has(r, STOCK)).length : 0;
	if (want.length > 1 && !await ask(t("Send {0} products to the store?", num(want.length)), [t("ERPNext's current figures replace the store's: {0} prices and {1} stock quantities.", num(np), num(nq))], t("Send"))) return;
	await batch(t("Sending to the store"), want.map((r) => r.item_code), 20, async (ids) => (await api("push", { items: ids, price, stock }, true)).results.map(codeName));
}
async function visibility(rows, on) {
	rows = rows.filter((r) => r.on_store && (on ? !r.live : r.live)); const byId = Object.fromEntries(rows.map((r) => [r.product_id, r.item_code || r.sku || r.store_name]));
	if (!rows.length) return toast(on ? t("These products are already published.") : t("These products are already hidden."));
	if (!await ask(on ? t("Publish on the store?") : t("Hide from the store?"), [rows.length === 1 ? byId[rows[0].product_id] : t("{0} products", num(rows.length)), on ? t("Customers can see and buy them straight away.") : t("They become drafts. Customers can no longer see them, and the sync does not publish them again.")], on ? t("Publish") : t("Hide"), !on)) return;
	await batch(on ? t("Publishing") : t("Hiding"), rows.map((r) => r.product_id), 50, async (ids) => (await api("set_visibility", { products: ids, visible: on }, true)).results.map((r) => ({ ...r, name: byId[r.id] })));
}
async function switchSync(rows, on) {
	rows = rows.filter((r) => r.item_code);
	if (!await ask(on ? t("Switch the sync on?") : t("Switch the sync off?"), [on ? t("From the next sync ERPNext sends name, description, price and stock of {0} items.", num(rows.length)) : t("ERPNext stops updating {0} items on the store. What the store shows now stays as it is.", num(rows.length))], on ? t("Switch on") : t("Switch off"))) return;
	const ids = rows.map((r) => r.item_code);
	await batch(t("Saving"), ids, 100, async (part) => { await api("set_sync", { items: part, on }, true); return part.map((name) => ({ name, ok: true })); });
}
async function askLink(row, code) {
	const r = row.kind === "only_store" ? row : null, pid = r ? r.product_id : row.product_id;
	if (!await ask(t("Link {0}?", code), [t("Store product: {0}", (row.sku || "–") + " · " + (row.store_name || "")), t("From the next sync ERPNext controls its name, description, price and stock.")], t("Link"))) return;
	try { await api("link_item", { item_code: code, product_id: pid }, true); toast(t("{0} is linked.", code)); S.sel.clear(); closeDrawer(); refresh(); } catch (e) { fail(e); }
}
async function removeProducts(rows) {
	rows = rows.filter((r) => r.kind === "only_store" && r.type !== "variation");
	if (!rows.length) return toast(t("Variations are deleted inside their main product in WordPress."), true);
	const name = (r) => r.sku ? r.sku + " · " + r.store_name : r.store_name, byId = Object.fromEntries(rows.map((r) => [r.product_id, r.sku || r.store_name]));
	const live = rows.filter((r) => r.live).length, match = rows.filter((r) => r.match && !r.match.disabled).length, more = rows.length - 6;
	if (!await ask(rows.length === 1 ? t("Delete this product from the store?") : t("Delete {0} products from the store?", num(rows.length)), [
		...rows.slice(0, more > 1 ? 6 : 7).map(name), more > 1 ? t("and {0} more", num(more)) : "",
		live ? (rows.length === 1 ? t("It is published: customers can no longer see or buy it.") : t("{0} of them are published: customers can no longer see or buy those.", num(live))) : "",
		match ? (rows.length === 1 ? t("ERPNext has a matching item ({0}). To keep selling it, link it instead.", rows[0].match.item_code) : t("{0} of them have a matching ERPNext item. To keep selling those, link them instead.", num(match))) : "",
		t("Deleted products go to the WordPress trash (Products, Trash). You can restore them there until WordPress empties it, normally after 30 days.")], t("Delete"), true)) return;
	await batch(t("Deleting"), rows.map((r) => r.product_id), 5, async (ids) => (await api("delete_from_store", { products: ids }, true)).results.map((r) => ({ ...r, name: byId[r.id] })));
}
async function linkMatches(rows) {
	const want = rows.filter((r) => r.match && !r.match.disabled && r.match.exact), skipped = rows.length - want.length;
	if (!want.length) return toast(t("None of these has an item with exactly the same SKU. Open one to choose the item yourself."), true);
	if (!await ask(want.length === 1 ? t("Link {0}?", want[0].match.item_code) : t("Link {0} products?", num(want.length)), [t("Each store product is linked to the item with the same SKU. From the next sync ERPNext controls its name, description, price and stock."), skipped ? t("{0} without an exact match are left out.", num(skipped)) : ""], t("Link"))) return;
	const item = Object.fromEntries(want.map((r) => [r.product_id, r.match.item_code]));
	await batch(t("Linking"), want.map((r) => r.product_id), 1, async ([id]) => { try { await api("link_item", { item_code: item[id], product_id: id }, true); return [{ ok: true }]; } catch (e) { return [{ name: item[id], message: e.message }]; } });
}
async function createItems(rows) {
	rows = rows.filter((r) => r.kind === "only_erp"); const bare = rows.filter((r) => !r.erp_price).length;
	if (!await ask(rows.length === 1 ? t("Create {0} on the store?", rows[0].item_code) : t("Create {0} products on the store?", num(rows.length)), [t("They are created as drafts with name, description, price, stock and picture, so you can check them before publishing."), bare ? t("{0} have no price in ERPNext and cannot be published until they do.", num(bare)) : ""], t("Create"))) return;
	await batch(t("Creating on the store"), rows.map((r) => r.item_code), 1, async ([code]) => { try { await api("create_on_store", { item_code: code }, true); return [{ ok: true }]; } catch (e) { return [{ name: code, message: e.message }]; } });
}
async function rowsFor(test) { if (!S.rows) { const d = await api("get_products"); S.rows = d.rows; S.copy = d.has_copy; } return S.rows.filter((r) => r.kind === "linked" ? test(r) : false); }
const FIX = {
	oversell: { button: () => t("Send stock"), run: async () => sendItems(await fetchRows((r) => r.live && has(r, ["stock_over", "stock_untracked"])), 0, 1) },
	cheap: { button: () => t("Send prices"), run: async () => sendItems(await fetchRows((r) => r.live && has(r, ["price_low"])), 1, 0) },
	differences: { button: () => t("Send all"), run: async () => sendItems(await fetchRows((r) => has(r, STOCK.concat(PRICE)) && !has(r, CONFLICT)), 1, 1) },
	disabled_live: { button: () => t("Hide them"), run: async () => visibility(await fetchRows((r) => has(r, ["disabled_live"])), 0) },
	hidden_sellable: { button: () => t("Publish"), run: async () => visibility(await fetchRows((r) => has(r, ["hidden_sellable"])), 1) },
	matches: { button: () => t("Link them"), run: async () => { await fetchRows(() => false); linkMatches(S.rows.filter((r) => r.kind === "only_store" && r.match && !r.match.disabled)); } },
};
async function fetchRows(test) { S.rows = null; try { return await rowsFor(test); } catch (e) { fail(e); return []; } }

// ------------------------------------------------------------------ side panel
function closeDrawer() { $$(".drawer, .shade").forEach((x) => x.remove()); }
function drawer(head, label) {
	closeDrawer();
	const back = document.activeElement, shade = document.createElement("div"), el = document.createElement("div");
	shade.className = "shade"; el.className = "drawer"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", label);
	el.innerHTML = "<header>" + head + '<button class="btn bare sm" data-close aria-label="' + esc(t("Close")) + '">' + icon("x") + '</button></header><div class="scroll"></div><footer hidden></footer>';
	document.body.append(shade, el);
	const close = () => { closeDrawer(); if (back && back.isConnected) back.focus(); };
	shade.onclick = close; $("[data-close]", el).onclick = close; $("[data-close]", el).focus();
	return el;
}
document.addEventListener("keydown", (e) => {
	if (e.key === "Escape" && !$("dialog")) closeDrawer();
	if (e.key === "Enter" && e.target.matches && e.target.matches("tr[data-log]")) e.target.click();
	if (e.key === "/" && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName) && $("#q")) { e.preventDefault(); $("#q").focus(); }
});
async function openRow(r) {
	const name = r.item_code || r.sku || r.store_name, linked = r.kind === "linked";
	const el = drawer('<div><h2>' + esc(name) + "</h2><p>" + esc(r.item_name || r.store_name) + '</p><p style="margin-top:4px;display:flex;gap:14px;flex-wrap:wrap" data-links></p></div>', name), body = $(".scroll", el);
	const row = (label, a, b, off) => '<tr class="' + (off ? "off" : "") + '"><td>' + esc(t(label)) + "</td><td>" + a + "</td><td>" + b + "</td></tr>", none = '<span class="dim">–</span>';
	const list = mainIssues(r);
	const compare = r.on_store || r.kind === "only_erp" ? '<section class="vs"><table><thead><tr><th></th><th>ERPNext</th><th>' + esc(t("Store")) + "</th></tr></thead><tbody>" +
		row("Price", r.item_code ? (r.erp_price ? money(r.erp_price) : esc(t("none"))) : none, r.on_store && !r.template ? money(r.store_price) + (r.sale_price ? " · " + esc(t("sale {0}", money(r.sale_price))) : "") : none, has(r, PRICE)) +
		row("Stock", r.item_code ? num(r.erp_qty) : none, r.on_store ? (r.store_qty == null ? esc(t("not counted")) : num(r.store_qty)) : none, has(r, STOCK)) +
		row("SKU", r.item_code ? esc(r.item_code) : none, r.on_store ? esc(r.sku || "–") : none, has(r, ["sku_mismatch", "duplicate_sku"])) +
		row("Name", esc(r.item_name || "–"), esc(r.store_name || "–")) +
		row("Status", r.item_code ? esc(r.disabled ? t("Disabled") : t("Enabled")) + " · " + esc(r.sync ? t("sync on") : t("sync off")) : none, r.on_store ? storeStatus(r) : none, has(r, ["disabled_live", "sync_off"])) + "</tbody></table></section>" : "";
	body.innerHTML = (list.length ? '<section><ul class="issues">' + list.map((i) => '<li class="' + ISSUE[i].tone + '">' + icon(ISSUE[i].tone === "bad" || ISSUE[i].tone === "warn" ? "alert" : "info") + "<div><b>" + esc(t(ISSUE[i].label)) + "</b><p>" + esc(ISSUE[i].why(r)) + "</p></div></li>").join("") + "</ul>" + (timing(r) ? '<p class="dim" style="margin:10px 0 0 27px">' + esc(timing(r)) + ".</p>" : "") + "</section>" : "") +
		compare + "<section data-link></section><section data-more><div class=\"skel\" style=\"height:90px\"></div></section>";
	actions(el, r);
	if (r.kind === "only_store" || (linked && has(r, ["broken_link", "sku_mismatch"]))) linkPicker($("[data-link]", el), r); else $("[data-link]", el).remove();
	try {
		const d = await api("get_detail", { item_code: r.item_code, product_id: r.on_store ? r.product_id : null }); if (!el.isConnected) return;
		if (d.product && d.product.image) { const img = new Image(); img.alt = ""; img.src = d.product.image; img.onload = () => $("header", el).prepend(img); }
		$("[data-links]", el).innerHTML = (r.item_code ? '<a target="_blank" href="/app/item/' + encodeURIComponent(r.item_code) + '">' + esc(t("Open item")) + "</a>" : "") + (r.on_store && r.link && /^https?:/.test(r.link) ? '<a target="_blank" rel="noopener" href="' + esc(r.link) + '">' + esc(t("See on the store")) + "</a>" : "") + (r.on_store && /^https?:/.test(d.admin_link || "") ? '<a target="_blank" rel="noopener" href="' + esc(d.admin_link) + '">' + esc(t("Edit in WordPress")) + "</a>" : "");
		const times = [];
		if (d.price) times.push([t("ERPNext price"), d.price.price_list + (d.price.valid_from ? " · " + t("valid from {0}", asDate(d.price.valid_from + " 12:00:00").toLocaleDateString(LOCALE)) : "") + " · " + t("changed {0}", when(d.price.modified))]);
		if (d.item) times.push([t("Item changed"), when(d.item.modified)]);
		if (d.product) times.push([t("Store product changed"), when(d.product.store_modified)], [t("Read from the store"), when(d.product.checked_on)]);
		$("[data-more]", el).outerHTML = (r.item_code ? "<section><h3>" + esc(t("Where the ERPNext stock comes from")) + "</h3>" + (d.stock.length ? '<table class="mini"><thead><tr><th>' + esc(t("Warehouse")) + '</th><th class="num">' + esc(t("In stock")) + '</th><th class="num">' + esc(t("Reserved")) + '</th><th class="num">' + esc(t("Changed")) + "</th></tr></thead><tbody>" + d.stock.map((b) => "<tr><td>" + esc(b.warehouse) + '</td><td class="num">' + num(b.actual_qty) + '</td><td class="num">' + num(b.reserved_qty) + '</td><td class="num dim">' + when(b.modified) + "</td></tr>").join("") + "</tbody></table>" : '<p class="dim">' + esc(t("It was never in a sync warehouse.")) + "</p>") + (d.other_stock ? '<p class="dim" style="margin-top:8px">' + esc(t("{0} more in warehouses that are not synced.", num(d.other_stock))) + "</p>" : "") + "</section>" : "") +
			(times.length ? "<section><h3>" + esc(t("Dates")) + '</h3><dl class="facts">' + times.map((x) => "<dt>" + esc(x[0]) + "</dt><dd>" + esc(x[1]) + "</dd>").join("") + "</dl></section>" : "") +
			(d.log.length ? "<section><h3>" + esc(t("Changed from this dashboard")) + '</h3><table class="mini"><tbody>' + d.log.map((l) => "<tr><td>" + esc(l.title) + '<span class="why">' + esc(l.owner) + " · " + when(l.creation) + "</span></td></tr>").join("") + "</tbody></table></section>" : "");
	} catch (e) { if (el.isConnected) $("[data-more]", el).innerHTML = '<p class="dim">' + esc(e.message) + "</p>"; }
}
function actions(el, r) {
	const list = [], add = (label, fn, cls) => list.push([label, fn, cls]);
	if (r.kind === "linked" && !r.disabled && r.on_store && has(r, STOCK.slice(0, 3).concat(PRICE)) && !has(r, ["duplicate_link"])) add(t("Send to the store"), () => sendItems([r], 1, 1), "pri");
	if (r.kind === "only_erp") add(t("Create on the store"), () => createItems([r]), "pri");
	if (r.kind === "only_store" && r.match && !r.match.disabled) add(t("Link to {0}", r.match.item_code), () => askLink(r, r.match.item_code), "pri");
	if (r.on_store && r.type !== "variation") add(r.live ? t("Hide from the store") : t("Publish"), () => visibility([r], r.live ? 0 : 1), has(r, ["disabled_live", "hidden_sellable"]) ? "pri" : "");
	if (has(r, ["stock_sync_off"]) && r.sync) add(t("Switch stock sync on"), async () => { try { await api("set_sync", { items: [r.item_code], on: 1, stock_only: 1 }, true); toast(t("Saved.")); closeDrawer(); refresh(); } catch (e) { fail(e); } });
	if (r.kind === "linked" && !r.disabled && !r.sync) add(t("Switch sync on"), () => switchSync([r], 1));
	if (r.on_store) add(t("Read again"), async () => { try { const x = await api("recheck", { product_id: r.product_id }, true); toast(x.gone ? t("This product no longer exists on the store.") : t("Read from the store.")); closeDrawer(); refresh(); } catch (e) { fail(e); } });
	if (r.kind === "only_store" && r.type !== "variation") add(t("Delete from the store"), () => removeProducts([r]), "danger");
	if (r.kind === "linked") add(t("Remove link"), async () => {
		if (!await ask(t("Remove the link of {0}?", r.item_code), [t("The item leaves the sync. Nothing is deleted on the store."), t("To link it to another store product, use “Link to another product” instead.")], t("Remove link"), true)) return;
		try { await api("unlink_item", { item_code: r.item_code }, true); toast(t("Link removed.")); closeDrawer(); refresh(); } catch (e) { fail(e); }
	}, "danger");
	const f = $("footer", el); f.hidden = !list.length; f.innerHTML = list.map((a, i) => '<button class="btn ' + (a[2] || "") + '" data-a="' + i + '">' + esc(a[0]) + "</button>").join("");
	$$("[data-a]", f).forEach((b) => b.onclick = list[b.dataset.a][1]);
}
function linkPicker(box, r) {
	const items = r.kind === "only_store"; let wait, turn = 0;
	box.innerHTML = "<h3>" + esc(items ? t("Link to an item") : t("Link to another product")) + '</h3><label class="search" style="max-width:none;display:block">' + icon("search") + '<input class="field" type="search" placeholder="' + esc(items ? t("Item code or name") : t("SKU, name or store ID")) + '"></label><div class="pick"></div>';
	const input = $("input", box), out = $(".pick", box);
	input.oninput = () => { clearTimeout(wait); const txt = input.value.trim(), mine = ++turn; if (txt.length < 2) return out.innerHTML = ""; wait = setTimeout(async () => {
		try {
			const found = await api(items ? "find_items" : "find_products", { txt }); if (mine !== turn) return;
			out.innerHTML = found.length ? found.map((f, i) => '<button data-i="' + i + '"><b>' + esc(items ? f.item_code : f.sku || f.product_id) + "</b><span>" + esc(items ? f.item_name : f.product_name + " · " + t(STATUS[f.status] || f.status)) + "</span></button>").join("") : '<p class="dim">' + esc(t("Nothing free to link was found.")) + "</p>";
			$$("[data-i]", out).forEach((b) => b.onclick = () => { const f = found[b.dataset.i]; items ? askLink(r, f.item_code) : askLink({ kind: "x", product_id: f.product_id, sku: f.sku, store_name: f.product_name }, r.item_code); });
		} catch (e) { fail(e); } }, 250); };
}

// ------------------------------------------------------------------ orders
const ORDER = { due: ["bad", "Not imported"], lost: ["bad", "Never imported"], cancelled: ["warn", "Cancelled on the store"], different: ["warn", "Totals differ"], so_cancelled: ["warn", "Sales Order cancelled"], handled: ["", "Handled"], imported: ["ok", "Imported"], not_due: ["", "Not for import"] };
const ORDER_STATUS = { processing: "Processing", completed: "Completed", pending: "Pending payment", "on-hold": "On hold", cancelled: "Cancelled", refunded: "Refunded", failed: "Payment failed", "checkout-draft": "Unfinished checkout" };
const orderTag = (o) => tag(ORDER[o.state][0], t(ORDER[o.state][1]));
async function orders(current) {
	const d = await api("get_orders"); if (!current()) return; fresh(d.check); if (unread()) return;
	const open = (o) => ["due", "lost", "cancelled", "different", "so_cancelled"].includes(o.state), tabs = [["all", "All", () => true], ["open", "Need attention", open], ["imported", "Imported", (o) => o.state === "imported" || o.state === "handled"], ["other", "Not for import", (o) => o.state === "not_due"]];
	const tab = tabs.find((x) => x[0] === S.tab) || tabs[0], rows = d.rows.filter(tab[2]);
	const why = (o) => o.unknown.length && !o.sales_order && o.state !== "handled" && o.state !== "not_due" ? t("No linked item for {0}", o.unknown.join(", ")) : o.state === "handled" ? t("by {0}", o.handled_by) : o.state === "due" ? t("The next sync tries again") : o.state === "lost" ? t("Already completed on the store, so the sync skips it") : o.state === "different" ? t("Sales Order total {0}", money(o.so_total)) : o.state === "not_due" ? t(ORDER_STATUS[o.status] || o.status) : "";
	$("#view").innerHTML = '<div class="tabs">' + tabs.map((x) => '<a class="' + (x === tab ? "on" : "") + '" href="#/orders/' + x[0] + '">' + esc(t(x[1])) + "<em>" + num(d.rows.filter(x[2]).length) + "</em></a>").join("") + '</div><p class="hint">' + esc(t("Store orders of the last {0} days beside their Sales Order.", d.days)) + "</p>" + (rows.length ? '<div class="table orders"><table><thead><tr><th>' + [["Order"], ["Customer"], ["Store status"], ["Store total", 1], ["Sales Order"], ["Situation"], [""]].map((c) => '<span data-th="' + (c[1] || "") + '">' + esc(c[0] && t(c[0])) + "</span>").join("</th><th>") + "</th></tr></thead><tbody>" + rows.map((o) => "<tr><td><b>#" + esc(o.order_number) + '</b><span class="why" style="white-space:nowrap">' + when(o.placed_on) + '</span></td><td class="who"><b>' + esc(o.customer_name || "–") + "</b><span>" + esc(o.lines.length === 1 ? o.lines[0].name : t("{0} products", o.lines.length)) + "</span></td><td>" + esc(t(ORDER_STATUS[o.status] || o.status)) + '<span class="why">' + esc(o.payment_method) + '</span></td><td class="num">' + money(o.total) + " " + esc(o.currency) + "</td><td>" + (o.sales_order ? '<a target="_blank" href="/app/sales-order/' + encodeURIComponent(o.sales_order) + '">' + esc(o.sales_order) + '</a><span class="why">' + esc(o.so_status) + "</span>" : '<span class="dim">–</span>') + '</td><td class="sit">' + orderTag(o) + '<span class="why">' + esc(why(o)) + '</span></td><td class="num acts">' + (o.state === "due" || o.state === "lost" ? '<button class="btn sm" data-import="' + esc(o.order_id) + '">' + esc(t("Import now")) + "</button> " : "") + (open(o) || o.state === "handled" ? '<button class="btn sm bare" data-handled="' + (open(o) ? 1 : 0) + '" data-id="' + esc(o.order_id) + '" title="' + esc(t("Dealt with outside the sync: stop warning about it")) + '">' + esc(open(o) ? t("Handled") : t("Undo")) + "</button>" : "") + "</td></tr>").join("") + "</tbody></table></div>" : '<div class="table"><div class="empty">' + icon(tab[0] === "open" ? "check" : "bag") + "<b>" + esc(tab[0] === "open" ? t("Every order is in ERPNext") : t("No orders here")) + "</b></div></div>");
	$$('[data-th="1"]').forEach((x) => x.parentNode.className = "num");
	$$("[data-handled]").forEach((b) => b.onclick = async () => { b.disabled = true; try { await api("mark_handled", { order_id: b.dataset.id, handled: b.dataset.handled }, true); refresh(); } catch (e) { fail(e); b.disabled = false; } });
	$$("[data-import]").forEach((b) => b.onclick = async () => {
		if (!await ask(t("Import order {0}?", b.dataset.import), [t("ERPNext creates the customer if needed and a submitted Sales Order. The order is then marked completed on the store, as the hourly sync does.")], t("Import"))) return;
		b.disabled = true; b.textContent = t("Importing…");
		try { const r = await api("import_order", { order_id: b.dataset.import }, true); toast(t("Imported as {0}.", r.sales_order)); refresh(); } catch (e) { fail(e); b.disabled = false; b.textContent = t("Import now"); }
	});
}

// ------------------------------------------------------------------ activity
const RUN = { ok: "Finished", failed: "Failed", interrupted: "Never finished", running: "Running" };
async function activity(current) {
	const days = S.days || 7, d = await api("get_activity", { days }); if (!current()) return;
	const runs = d.runs, bad = runs.filter((r) => r.state === "failed" || r.state === "interrupted").length;
	const panel = (title, note, head, rows, empty) => '<section class="panel"><header><h2>' + esc(title) + "</h2><p>" + esc(note) + "</p></header>" + (rows.length ? '<div style="max-height:380px;overflow:auto;border-top:1px solid var(--line)"><table><thead><tr>' + head.map((h) => '<th class="' + (h[1] || "") + '">' + esc(t(h[0])) + "</th>").join("") + "</tr></thead><tbody>" + rows.join("") + "</tbody></table></div>" : '<div class="body dim">' + esc(empty) + "</div>") + "</section>";
	$("#view").innerHTML = '<div class="bar-tools"><select class="field" id="days" aria-label="' + esc(t("Period")) + '">' + [1, 7, 30, 90].map((n) => '<option value="' + n + '"' + (n === days ? " selected" : "") + ">" + esc(n === 1 ? t("Last 24 hours") : t("Last {0} days", n)) + "</option>").join("") + '</select><span class="dim">' + esc(d.retention ? t("Logs older than {0} days are deleted.", d.retention) : "") + '</span></div><div class="stack">' +
		panel(t("Problems"), t("Grouped: the same problem is one line"), [["Problem"], ["Times", "num"], ["First"], ["Last"]], d.problems.map((p) => '<tr class="go" data-log="' + esc(p.log) + '" tabindex="0"><td style="overflow-wrap:anywhere">' + tag(p.status === "Error" ? "bad" : "warn", p.title) + (p.reason ? '<span class="why">' + esc(p.reason) + "</span>" : "") + '</td><td class="num">' + num(p.count) + '</td><td class="dim">' + when(p.first) + "</td><td>" + when(p.last) + "</td></tr>"), t("No errors or warnings in this period.")) +
		panel(t("Syncs"), bad ? t("{0} runs, {1} failed", num(runs.length), num(bad)) : t("{0} runs, none failed", num(runs.length)), [["Started"], ["Result"], ["Seconds", "num"], ["Details"]], runs.map((r) => '<tr class="go" data-log="' + esc(r.log) + '" tabindex="0"><td>' + when(r.started) + "</td><td>" + tag({ ok: "ok", running: "info" }[r.state] || "bad", t(RUN[r.state])) + '</td><td class="num">' + (r.seconds == null ? "–" : num(r.seconds)) + '</td><td class="dim" style="overflow-wrap:anywhere">' + esc(r.message || "") + "</td></tr>"), t("No sync ran in this period.")) +
		panel(t("Everything else"), t("Changes made here, daily refreshes, imports"), [["When"], ["What"], ["Who"]], d.logs.map((l) => '<tr class="go" data-log="' + esc(l.name) + '" tabindex="0"><td>' + when(l.creation) + '</td><td style="overflow-wrap:anywhere">' + tag({ Error: "bad", Warning: "warn", Success: "ok" }[l.status] || "", l.title) + '</td><td class="dim">' + esc(l.who) + "</td></tr>"), t("Nothing was logged in this period.")) + "</div>";
	$("#days").onchange = (e) => { S.days = +e.target.value; refresh(); };
	$$("[data-log]").forEach((b) => b.onclick = () => openLog(b.dataset.log));
}
async function openLog(name) {
	try {
		const l = await api("get_log", { name });
		const el = drawer("<div><h2>" + esc(l.title) + "</h2><p>" + esc(when(l.creation) + " · " + t(l.status) + (l.method ? " · " + l.method : "")) + "</p></div>", l.title);
		$(".scroll", el).innerHTML = "<section><pre>" + esc(l.message) + "</pre></section>" + (l.request_data && l.request_data !== "{}" ? "<section><h3>" + esc(t("Data sent or received")) + "</h3><pre>" + esc(pretty(l.request_data)) + "</pre></section>" : "");
	} catch (e) { fail(e); }
}
const pretty = (s) => { try { return JSON.stringify(JSON.parse(s), null, 2); } catch (e) { return s; } };

// ------------------------------------------------------------------ controls
async function controls(current) {
	const d = await api("get_controls"); if (!current()) return; drawControls(d);
}
function drawControls(d) {
	const sw = (f, title, text, off) => '<div class="ctl"><div><b>' + esc(title) + "</b><p>" + esc(text) + '</p></div><label class="sw"><input type="checkbox" data-sw="' + f + '"' + (d[f] ? " checked" : "") + (off ? " disabled" : "") + ' aria-label="' + esc(title) + '"><i></i></label></div>';
	const field = (f, title, text, type, w) => '<div class="ctl"><div><b>' + esc(title) + "</b><p>" + esc(text) + '</p></div><input class="field" style="width:' + w + 'px" type="' + type + '" data-f="' + f + '" value="' + esc(d[f] == null ? "" : d[f]) + '" aria-label="' + esc(title) + '"></div>';
	$("#view").innerHTML = '<div class="cols"><div class="stack"><section class="panel"><header><h2>' + esc(t("Sync")) + "</h2><p>" + esc(t("Saved as soon as you change them")) + "</p></header>" +
		sw("enable_woocommerce", t("Connector"), t("Master switch. Off: nothing is sent and no orders come in.")) +
		sw("hourly_sync", t("Hourly sync"), t("Every hour: new and changed items go out, orders and customers come in.")) +
		sw("sync_item_qty_from_erpnext_to_woocommerce", t("Send stock"), t("Stock minus reserved, from the sync warehouses, for items with stock sync on.")) +
		sw("if_not_exists_create_item_to_woocommerce", t("Send items"), t("New items ticked to sync are created as drafts, and changed ones send name, description and price. Off: only stock goes out.")) +
		sw("auto_correct_differences", t("Correct differences after every sync"), t("The hourly sync only sends what changed in ERPNext. This also corrects products changed on the store. Off: that waits for the daily refresh at night.")) +
		'</section><section class="panel"><header><h2>' + esc(t("Alerts and logs")) + "</h2></header>" +
		field("alert_email", t("Send problem alerts to"), t("E-mail when a sync fails or an order is not imported. The same problem at most every 6 hours. Empty: no e-mails."), "email", 240) +
		field("log_retention_days", t("Keep logs for (days)"), t("Older log entries are deleted every night. 0 keeps everything."), "number", 90) + "</section></div>" +
		'<div class="stack"><section class="panel"><header><h2>' + esc(t("Connection")) + '</h2></header><div class="body"><dl class="facts"><dt>' + esc(t("Store")) + "</dt><dd>" + esc(d.store || "–") + "</dd><dt>" + esc(t("Company")) + "</dt><dd>" + esc(d.company || "–") + "</dd><dt>" + esc(t("Price list")) + "</dt><dd>" + esc(d.price_list || "–") + "</dd><dt>" + esc(t("Warehouses")) + "</dt><dd>" + esc(d.warehouses.join(", ") || "–") + "</dd><dt>" + esc(t("Orders imported when")) + "</dt><dd>" + esc(d.order_statuses.map((s) => t(ORDER_STATUS[s] || s)).join(", ")) + "</dd><dt>" + esc(t("Sales Invoice")) + "</dt><dd>" + esc(d.import_invoice ? (d.import_payment ? t("created, with payment") : t("created")) : t("not created")) + "</dd><dt>" + esc(t("Last full sync")) + "</dt><dd>" + when(d.last_sync) + '</dd></dl><div style="display:flex;gap:8px;margin-top:16px;flex-wrap:wrap"><button class="btn" id="test">' + icon("pulse") + esc(t("Test connection")) + "</button>" + (d.can_edit_config ? '<a class="btn" href="/app/woocommerce-config" target="_blank">' + esc(t("All settings")) + icon("out") + "</a>" : "") + '</div><p id="tested" style="margin-top:12px" role="status"></p></div></section></div></div>';
	$$("[data-sw]").forEach((i) => i.onchange = async () => {
		const f = i.dataset.sw, on = i.checked;
		if (f === "enable_woocommerce" && !on && !await ask(t("Switch the connector off?"), [t("Stock and prices on the store freeze as they are, and new orders stay on the store until you switch it on again.")], t("Switch off"), true)) { i.checked = true; return; }
		save(f, on ? 1 : 0);
	});
	$$("[data-f]").forEach((i) => i.onchange = () => save(i.dataset.f, i.value));
	$("#test").onclick = async (e) => { const b = e.currentTarget, out = $("#tested"); b.disabled = true; out.className = "dim"; out.textContent = t("Asking the store…"); try { const r = await api("test_connection", {}, true); out.className = "t-ok"; out.textContent = t("It works: {0} products, answered in {1} s.", num(r.products), num(r.seconds, 1)); } catch (x) { out.className = "t-bad"; out.textContent = x.message; } b.disabled = false; };
	async function save(f, value) { try { drawControls(await api("save_control", { field: f, value }, true)); toast(t("Saved.")); } catch (e) { fail(e); refresh(); } }
}

// ------------------------------------------------------------------ tooltip
const tip = document.createElement("div"); tip.id = "tip"; tip.hidden = true; document.body.append(tip);
document.addEventListener("mousemove", (e) => {
	const el = e.target.closest && e.target.closest("[data-tip]"); tip.hidden = !el; if (!el) return;
	tip.textContent = el.dataset.tip; const w = tip.offsetWidth; tip.style.left = Math.max(8, Math.min(e.clientX - w / 2, innerWidth - w - 8)) + "px"; tip.style.top = e.clientY - tip.offsetHeight - 12 + "px";
});

shell();
addEventListener("hashchange", route);
document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });
route(); poll();
if (S.view !== "overview") api("get_overview").then((d) => { S.over = d; S.auto = d.config.auto_correct; skew = asDate(d.now) - new Date(); S.lastCheck = d.check.last && d.check.last.name; counts(d.counts, d.orders); progress(d.progress); fresh(d.check); $("#shop").textContent = (d.config.store || "").replace(/^https?:\/\/|\/$/g, ""); if (S.busy.check || S.busy.sync) poll(true); }).catch(() => {});
})();
