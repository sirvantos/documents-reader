-- Feature 18 (specs/024-work-term-warranty, research R-6): the fields of the group
-- «Сроки и гарантия» — work_end_date, warranty_works_months, performance_security_amount.
--
-- Only the CHECKs on `field` change: they allow the six prototype names, the three of
-- «НДС и валюта» (0011), the four of «Оплата» (0012) and the three of the group. The
-- constraint names of 0011 and 0012 (<table>_field_check) are kept. No data changes.
-- Must match docreader.fields.EXTRACTED_NAMES (tests/integration/test_migration_0013.py).
ALTER TABLE field_value DROP CONSTRAINT field_value_field_check;
ALTER TABLE field_value ADD CONSTRAINT field_value_field_check CHECK (field IN (
    'contract_number', 'customer_name_short', 'contractor_name_short',
    'amount_without_vat', 'amount_with_vat', 'contract_end_date',
    'vat_rate', 'vat_amount', 'currency',
    'payment_days', 'payment_day_kind', 'advance_share', 'retention_share',
    'work_end_date', 'warranty_works_months', 'performance_security_amount'));

ALTER TABLE field_check DROP CONSTRAINT field_check_field_check;
ALTER TABLE field_check ADD CONSTRAINT field_check_field_check CHECK (field IN (
    'contract_number', 'customer_name_short', 'contractor_name_short',
    'amount_without_vat', 'amount_with_vat', 'contract_end_date',
    'vat_rate', 'vat_amount', 'currency',
    'payment_days', 'payment_day_kind', 'advance_share', 'retention_share',
    'work_end_date', 'warranty_works_months', 'performance_security_amount'));

ALTER TABLE field_status DROP CONSTRAINT field_status_field_check;
ALTER TABLE field_status ADD CONSTRAINT field_status_field_check CHECK (field IN (
    'contract_number', 'customer_name_short', 'contractor_name_short',
    'amount_without_vat', 'amount_with_vat', 'contract_end_date',
    'vat_rate', 'vat_amount', 'currency',
    'payment_days', 'payment_day_kind', 'advance_share', 'retention_share',
    'work_end_date', 'warranty_works_months', 'performance_security_amount'));

ALTER TABLE field_decision DROP CONSTRAINT field_decision_field_check;
ALTER TABLE field_decision ADD CONSTRAINT field_decision_field_check CHECK (field IN (
    'contract_number', 'customer_name_short', 'contractor_name_short',
    'amount_without_vat', 'amount_with_vat', 'contract_end_date',
    'vat_rate', 'vat_amount', 'currency',
    'payment_days', 'payment_day_kind', 'advance_share', 'retention_share',
    'work_end_date', 'warranty_works_months', 'performance_security_amount'));
