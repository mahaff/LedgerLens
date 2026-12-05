-- Golden harness seed. Run manually in Supabase SQL Editor.
-- Assumes Step 16 auth users already exist. Safe to re-run (upserts by fixed UUIDs).

insert into vendors(id, name, name_ar, vat_number, iban) values
  ('a1111111-1111-1111-1111-111111111101', 'Al Noor Supplies', 'شركة النور للتوريدات',
   '300000000000003', 'SA0380000000608010167519')
on conflict (id) do update set name = excluded.name, vat_number = excluded.vat_number;

-- 01_clean_under_limit
insert into purchase_orders(id, po_number, vendor_id) values
  ('a2222222-2222-2222-2222-000000000001', 'PO-G-UNDER', 'a1111111-1111-1111-1111-111111111101')
on conflict (po_number) do update set vendor_id = excluded.vendor_id;
insert into po_lines(id, po_id, sku, description, qty, unit_price)
select 'a3333333-3333-3333-3333-000000000001', id, 'LAP-01', 'Laptop', 4, 1000.00
from purchase_orders where po_number = 'PO-G-UNDER'
on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;
insert into goods_receipts(id, gr_number, po_id)
select 'a4444444-4444-4444-4444-000000000001', 'GR-G-0001', id from purchase_orders where po_number = 'PO-G-UNDER'
on conflict (gr_number) do nothing;
insert into gr_lines(gr_id, po_line_id, qty_received)
select 'a4444444-4444-4444-4444-000000000001', 'a3333333-3333-3333-3333-000000000001', 4
where not exists (select 1 from gr_lines where gr_id = 'a4444444-4444-4444-4444-000000000001' and po_line_id = 'a3333333-3333-3333-3333-000000000001');

-- 02_clean_over_limit
insert into purchase_orders(id, po_number, vendor_id) values
  ('a2222222-2222-2222-2222-000000000002', 'PO-G-OVER', 'a1111111-1111-1111-1111-111111111101')
on conflict (po_number) do update set vendor_id = excluded.vendor_id;
insert into po_lines(id, po_id, sku, description, qty, unit_price)
select 'a3333333-3333-3333-3333-000000000002', id, 'LAP-01', 'Laptop', 10, 3000.00
from purchase_orders where po_number = 'PO-G-OVER'
on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;
insert into goods_receipts(id, gr_number, po_id)
select 'a4444444-4444-4444-4444-000000000002', 'GR-G-0002', id from purchase_orders where po_number = 'PO-G-OVER'
on conflict (gr_number) do nothing;
insert into gr_lines(gr_id, po_line_id, qty_received)
select 'a4444444-4444-4444-4444-000000000002', 'a3333333-3333-3333-3333-000000000002', 10
where not exists (select 1 from gr_lines where gr_id = 'a4444444-4444-4444-4444-000000000002' and po_line_id = 'a3333333-3333-3333-3333-000000000002');

-- 03_price_plus_12
insert into purchase_orders(id, po_number, vendor_id) values
  ('a2222222-2222-2222-2222-000000000003', 'PO-G-PRICE', 'a1111111-1111-1111-1111-111111111101')
on conflict (po_number) do update set vendor_id = excluded.vendor_id;
insert into po_lines(id, po_id, sku, description, qty, unit_price)
select 'a3333333-3333-3333-3333-000000000003', id, 'LAP-01', 'Laptop', 10, 3000.00
from purchase_orders where po_number = 'PO-G-PRICE'
on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;
insert into goods_receipts(id, gr_number, po_id)
select 'a4444444-4444-4444-4444-000000000003', 'GR-G-0003', id from purchase_orders where po_number = 'PO-G-PRICE'
on conflict (gr_number) do nothing;
insert into gr_lines(gr_id, po_line_id, qty_received)
select 'a4444444-4444-4444-4444-000000000003', 'a3333333-3333-3333-3333-000000000003', 10
where not exists (select 1 from gr_lines where gr_id = 'a4444444-4444-4444-4444-000000000003' and po_line_id = 'a3333333-3333-3333-3333-000000000003');

-- 04_exact_duplicate
insert into purchase_orders(id, po_number, vendor_id) values
  ('a2222222-2222-2222-2222-000000000004', 'PO-G-DUP', 'a1111111-1111-1111-1111-111111111101')
on conflict (po_number) do update set vendor_id = excluded.vendor_id;
insert into po_lines(id, po_id, sku, description, qty, unit_price)
select 'a3333333-3333-3333-3333-000000000004', id, 'LAP-01', 'Laptop', 4, 1000.00
from purchase_orders where po_number = 'PO-G-DUP'
on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;
insert into goods_receipts(id, gr_number, po_id)
select 'a4444444-4444-4444-4444-000000000004', 'GR-G-0004', id from purchase_orders where po_number = 'PO-G-DUP'
on conflict (gr_number) do nothing;
insert into gr_lines(gr_id, po_line_id, qty_received)
select 'a4444444-4444-4444-4444-000000000004', 'a3333333-3333-3333-3333-000000000004', 4
where not exists (select 1 from gr_lines where gr_id = 'a4444444-4444-4444-4444-000000000004' and po_line_id = 'a3333333-3333-3333-3333-000000000004');

-- 05_no_receipt
insert into purchase_orders(id, po_number, vendor_id) values
  ('a2222222-2222-2222-2222-000000000005', 'PO-G-NORECEIPT', 'a1111111-1111-1111-1111-111111111101')
on conflict (po_number) do update set vendor_id = excluded.vendor_id;
insert into po_lines(id, po_id, sku, description, qty, unit_price)
select 'a3333333-3333-3333-3333-000000000005', id, 'LAP-01', 'Laptop', 4, 1000.00
from purchase_orders where po_number = 'PO-G-NORECEIPT'
on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;

-- 06_invalid_vat
insert into purchase_orders(id, po_number, vendor_id) values
  ('a2222222-2222-2222-2222-000000000006', 'PO-G-VAT', 'a1111111-1111-1111-1111-111111111101')
on conflict (po_number) do update set vendor_id = excluded.vendor_id;
insert into po_lines(id, po_id, sku, description, qty, unit_price)
select 'a3333333-3333-3333-3333-000000000006', id, 'LAP-01', 'Laptop', 4, 1000.00
from purchase_orders where po_number = 'PO-G-VAT'
on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;
insert into goods_receipts(id, gr_number, po_id)
select 'a4444444-4444-4444-4444-000000000006', 'GR-G-0006', id from purchase_orders where po_number = 'PO-G-VAT'
on conflict (gr_number) do nothing;
insert into gr_lines(gr_id, po_line_id, qty_received)
select 'a4444444-4444-4444-4444-000000000006', 'a3333333-3333-3333-3333-000000000006', 4
where not exists (select 1 from gr_lines where gr_id = 'a4444444-4444-4444-4444-000000000006' and po_line_id = 'a3333333-3333-3333-3333-000000000006');

-- 07_just_under_threshold
insert into purchase_orders(id, po_number, vendor_id) values
  ('a2222222-2222-2222-2222-000000000007', 'PO-G-THRESH', 'a1111111-1111-1111-1111-111111111101')
on conflict (po_number) do update set vendor_id = excluded.vendor_id;
insert into po_lines(id, po_id, sku, description, qty, unit_price)
select 'a3333333-3333-3333-3333-000000000007', id, 'MON-07', 'Monitor', 1, 8521.74
from purchase_orders where po_number = 'PO-G-THRESH'
on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;
insert into goods_receipts(id, gr_number, po_id)
select 'a4444444-4444-4444-4444-000000000007', 'GR-G-0007', id from purchase_orders where po_number = 'PO-G-THRESH'
on conflict (gr_number) do nothing;
insert into gr_lines(gr_id, po_line_id, qty_received)
select 'a4444444-4444-4444-4444-000000000007', 'a3333333-3333-3333-3333-000000000007', 1
where not exists (select 1 from gr_lines where gr_id = 'a4444444-4444-4444-4444-000000000007' and po_line_id = 'a3333333-3333-3333-3333-000000000007');

-- 09_rotated_noisy
insert into purchase_orders(id, po_number, vendor_id) values
  ('a2222222-2222-2222-2222-000000000008', 'PO-G-ROT', 'a1111111-1111-1111-1111-111111111101')
on conflict (po_number) do update set vendor_id = excluded.vendor_id;
insert into po_lines(id, po_id, sku, description, qty, unit_price)
select 'a3333333-3333-3333-3333-000000000008', id, 'LAP-01', 'Laptop', 4, 1000.00
from purchase_orders where po_number = 'PO-G-ROT'
on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;
insert into goods_receipts(id, gr_number, po_id)
select 'a4444444-4444-4444-4444-000000000008', 'GR-G-0008', id from purchase_orders where po_number = 'PO-G-ROT'
on conflict (gr_number) do nothing;
insert into gr_lines(gr_id, po_line_id, qty_received)
select 'a4444444-4444-4444-4444-000000000008', 'a3333333-3333-3333-3333-000000000008', 4
where not exists (select 1 from gr_lines where gr_id = 'a4444444-4444-4444-4444-000000000008' and po_line_id = 'a3333333-3333-3333-3333-000000000008');

-- 10_arabic
insert into purchase_orders(id, po_number, vendor_id) values
  ('a2222222-2222-2222-2222-000000000009', 'PO-G-AR', 'a1111111-1111-1111-1111-111111111101')
on conflict (po_number) do update set vendor_id = excluded.vendor_id;
insert into po_lines(id, po_id, sku, description, qty, unit_price)
select 'a3333333-3333-3333-3333-000000000009', id, 'LAP-01', 'حاسوب', 4, 1000.00
from purchase_orders where po_number = 'PO-G-AR'
on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;
insert into goods_receipts(id, gr_number, po_id)
select 'a4444444-4444-4444-4444-000000000009', 'GR-G-0009', id from purchase_orders where po_number = 'PO-G-AR'
on conflict (gr_number) do nothing;
insert into gr_lines(gr_id, po_line_id, qty_received)
select 'a4444444-4444-4444-4444-000000000009', 'a3333333-3333-3333-3333-000000000009', 4
where not exists (select 1 from gr_lines where gr_id = 'a4444444-4444-4444-4444-000000000009' and po_line_id = 'a3333333-3333-3333-3333-000000000009');

-- 11_bilingual
insert into purchase_orders(id, po_number, vendor_id) values
  ('a2222222-2222-2222-2222-000000000010', 'PO-G-BI', 'a1111111-1111-1111-1111-111111111101')
on conflict (po_number) do update set vendor_id = excluded.vendor_id;
insert into po_lines(id, po_id, sku, description, qty, unit_price)
select 'a3333333-3333-3333-3333-000000000010', id, 'LAP-01', 'Laptop / حاسوب', 4, 1000.00
from purchase_orders where po_number = 'PO-G-BI'
on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;
insert into goods_receipts(id, gr_number, po_id)
select 'a4444444-4444-4444-4444-000000000010', 'GR-G-0010', id from purchase_orders where po_number = 'PO-G-BI'
on conflict (gr_number) do nothing;
insert into gr_lines(gr_id, po_line_id, qty_received)
select 'a4444444-4444-4444-4444-000000000010', 'a3333333-3333-3333-3333-000000000010', 4
where not exists (select 1 from gr_lines where gr_id = 'a4444444-4444-4444-4444-000000000010' and po_line_id = 'a3333333-3333-3333-3333-000000000010');

-- 12_qr_totals
insert into purchase_orders(id, po_number, vendor_id) values
  ('a2222222-2222-2222-2222-000000000011', 'PO-G-QR', 'a1111111-1111-1111-1111-111111111101')
on conflict (po_number) do update set vendor_id = excluded.vendor_id;
insert into po_lines(id, po_id, sku, description, qty, unit_price)
select 'a3333333-3333-3333-3333-000000000011', id, 'LAP-01', 'Laptop', 4, 1000.00
from purchase_orders where po_number = 'PO-G-QR'
on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;
insert into goods_receipts(id, gr_number, po_id)
select 'a4444444-4444-4444-4444-000000000011', 'GR-G-0011', id from purchase_orders where po_number = 'PO-G-QR'
on conflict (gr_number) do nothing;
insert into gr_lines(gr_id, po_line_id, qty_received)
select 'a4444444-4444-4444-4444-000000000011', 'a3333333-3333-3333-3333-000000000011', 4
where not exists (select 1 from gr_lines where gr_id = 'a4444444-4444-4444-4444-000000000011' and po_line_id = 'a3333333-3333-3333-3333-000000000011');

-- Consents for test role users (processing_invoices required to upload).
insert into consents(user_id, purpose)
select u.id, p.purpose
from auth.users u
cross join (values ('processing_invoices'), ('llm_processing')) as p(purpose)
where u.email in (
  'clerk@test.com','buyer@test.com','wh@test.com','approver@test.com',
  'fm@test.com','admin@test.com'
)
and not exists (
  select 1 from consents c
  where c.user_id = u.id and c.purpose = p.purpose and c.withdrawn_at is null
);
