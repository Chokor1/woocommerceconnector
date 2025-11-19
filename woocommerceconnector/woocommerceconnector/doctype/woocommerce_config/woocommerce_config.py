# -*- coding: utf-8 -*-
# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from __future__ import unicode_literals
import frappe
from frappe import _
import requests.exceptions
from frappe.model.document import Document
from woocommerceconnector.woocommerce_requests import get_request
from woocommerceconnector.exceptions import woocommerceSetupError

class WooCommerceConfig(Document):
    def validate(self):
        if self.enable_woocommerce == 1:
            self.validate_access_credentials()
            self.validate_access()

    def validate_access_credentials(self):
        if not (self.get_password(fieldname='api_secret', raise_exception=False) and self.api_key and self.woocommerce_url):
            frappe.msgprint(_("Missing value for Consumer Key, Consumer Secret, or woocommerce URL"), raise_exception=woocommerceSetupError)


    def validate_access(self):
        try:
            r = get_request('settings', {"api_key": self.api_key,
                "api_secret": self.get_password(fieldname='api_secret',raise_exception=False), "woocommerce_url": self.woocommerce_url, "verify_ssl": self.verify_ssl})

        except requests.exceptions.HTTPError:
            # disable woocommerce!
            frappe.db.rollback()
            self.set("enable_woocommerce", 0)
            frappe.db.commit()

            frappe.throw(_("""Error Validating API"""), woocommerceSetupError)


@frappe.whitelist()
def get_series():
        return {
            "sales_order_series" : frappe.get_meta("Sales Order").get_options("naming_series") or "SO-woocommerce-",
            "sales_invoice_series" : frappe.get_meta("Sales Invoice").get_options("naming_series")  or "SI-woocommerce-",
            "delivery_note_series" : frappe.get_meta("Delivery Note").get_options("naming_series")  or "DN-woocommerce-",
            "item_code_naming_series" : frappe.get_meta("Item").get_options("naming_series")  or "Item-woocommerce-"
        }

@frappe.whitelist()
def fetch_woocommerce_brands():
    """Fetch brands from WooCommerce and create Brand records if they don't exist"""
    from woocommerceconnector.woocommerce_requests import get_woocommerce_brands
    
    try:
        # Get WooCommerce brands
        wc_brands = get_woocommerce_brands()
        created_brands = []
        updated_brands = []
        
        for brand in wc_brands:
            brand_name = brand.get('name')
            if not brand_name:
                continue
                
            # Check if Brand already exists
            if frappe.db.exists("Brand", brand_name):
                updated_brands.append(brand_name)
                continue
                
            # Create new Brand
            try:
                brand_doc = frappe.new_doc("Brand")
                brand_doc.brand = brand_name
                
                # Set description if available
                if brand.get('description'):
                    brand_doc.description = brand.get('description')
                    
                brand_doc.insert()
                created_brands.append(brand_name)
                
            except Exception as e:
                frappe.log_error(f"Error creating Brand {brand_name}: {str(e)}", "WooCommerce Brand Sync")
                continue
        
        # Commit the transaction
        frappe.db.commit()
        
        # Return success message
        message = []
        if created_brands:
            message.append(f"Created {len(created_brands)} new Brands: {', '.join(created_brands[:5])}")
            if len(created_brands) > 5:
                message.append(f"... and {len(created_brands) - 5} more")
                
        if updated_brands:
            message.append(f"Found {len(updated_brands)} existing Brands")
            
        if not created_brands and not updated_brands:
            message.append("No brands found to sync")
            
        return {
            'success': True,
            'message': '. '.join(message),
            'created': len(created_brands),
            'existing': len(updated_brands)
        }
        
    except Exception as e:
        frappe.log_error(f"Error fetching WooCommerce brands: {str(e)}", "WooCommerce Brand Sync")
        return {
            'success': False,
            'message': f"Error fetching brands: {str(e)}"
        }

@frappe.whitelist()
def fetch_woocommerce_categories():
    """Fetch categories from WooCommerce and create Item Groups if they don't exist"""
    from woocommerceconnector.woocommerce_requests import get_woocommerce_categories
    
    try:
        # Get WooCommerce categories
        wc_categories = get_woocommerce_categories()
        created_groups = []
        updated_groups = []
        
        for category in wc_categories:
            category_name = category.get('name')
            if not category_name:
                continue
                
            # Check if Item Group already exists
            if frappe.db.exists("Item Group", category_name):
                updated_groups.append(category_name)
                continue
                
            # Create new Item Group
            try:
                item_group = frappe.new_doc("Item Group")
                item_group.item_group_name = category_name
                item_group.parent_item_group = "All Item Groups"  # Default parent
                item_group.is_group = 0  # Leaf node by default
                
                # Set description if available
                if category.get('description'):
                    item_group.description = category.get('description')
                    
                item_group.insert()
                created_groups.append(category_name)
                
            except Exception as e:
                frappe.log_error(f"Error creating Item Group {category_name}: {str(e)}", "WooCommerce Category Sync")
                continue
        
        # Commit the transaction
        frappe.db.commit()
        
        # Return success message
        message = []
        if created_groups:
            message.append(f"Created {len(created_groups)} new Item Groups: {', '.join(created_groups[:5])}")
            if len(created_groups) > 5:
                message.append(f"... and {len(created_groups) - 5} more")
                
        if updated_groups:
            message.append(f"Found {len(updated_groups)} existing Item Groups")
            
        if not created_groups and not updated_groups:
            message.append("No categories found to sync")
            
        return {
            'success': True,
            'message': '. '.join(message),
            'created': len(created_groups),
            'existing': len(updated_groups)
        }
        
    except Exception as e:
        frappe.log_error(f"Error fetching WooCommerce categories: {str(e)}", "WooCommerce Category Sync")
        return {
            'success': False,
            'message': f"Error fetching categories: {str(e)}"
        }
