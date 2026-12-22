#!/bin/bash
# Installs the Care add-ons on Odoo Community, or updates them, and sets up users and payment journals. Safe to run again.
set -euo pipefail

FINANCE=care_connector,account_discounts,care_commission,care_custom_reports,care_insurance,care_partner_ssmmid,care_register_reports,cash_denomination,cash_voucher,grn_number_in_vendor_bill,partner_drug_license,payment_voucher,sales_journal_tax_selection,tds_rounding,care_vendor_payments
HR=care_hr,care_payroll,care_hr_roster,care_hr_lifecycle,care_hr_development
MODULES=${ODOO_MODULES:-$FINANCE,$HR}

run() { /entrypoint.sh odoo "$@"; }

# A new database: create it for an Indian company, so the Indian chart of accounts and GST are used
exists=$(PGPASSWORD=$PASSWORD psql -h "$HOST" -U "$USER" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$ODOO_DB'")
if [ -z "$exists" ]; then
    run -d "$ODOO_DB" -i base --stop-after-init
    echo 'env.company.country_id = env.ref("base.in"); env.cr.commit()' | run shell -d "$ODOO_DB" --no-http
fi
run -d "$ODOO_DB" -i "$MODULES" -u "$MODULES" --stop-after-init
run shell -d "$ODOO_DB" --no-http < /mnt/extra-addons/docker/setup.py
