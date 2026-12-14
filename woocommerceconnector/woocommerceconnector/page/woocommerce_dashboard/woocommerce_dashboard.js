// Only here so the desk search finds the dashboard, which lives at /woocommerce.
// replace() keeps the browser's Back button working.
frappe.pages["woocommerce-dashboard"].on_page_show = function () {
	window.location.replace("/woocommerce");
};
