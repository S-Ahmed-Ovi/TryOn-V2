-- TryOn database, revision 0006 (TryOn 3.2.1): platform admins no longer own a store.
-- Before 3.2.1, scripts/create_admin.py made an empty store called "TryOn Platform" for every platform admin. This removes
-- such a store ONLY when every member is a platform admin and it has no products, models, try-on sessions or events.
-- Any store with data is left alone (the admin console lists it). Safe to run again; TryOn 3.2.0 runs after it.
DELETE FROM tenants t
 WHERE t.name = 'TryOn Platform'
   AND NOT EXISTS (SELECT 1 FROM tenant_members m JOIN users u ON u.id = m.user_id
                    WHERE m.tenant_id = t.id AND NOT u.is_platform_admin)
   AND NOT EXISTS (SELECT 1 FROM products p WHERE p.tenant_id = t.id)
   AND NOT EXISTS (SELECT 1 FROM assets a WHERE a.tenant_id = t.id)
   AND NOT EXISTS (SELECT 1 FROM tryon_sessions x WHERE x.tenant_id = t.id)
   AND NOT EXISTS (SELECT 1 FROM events e WHERE e.tenant_id = t.id)
