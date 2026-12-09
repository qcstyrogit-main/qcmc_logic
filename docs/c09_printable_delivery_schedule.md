# C09 - Printable Delivery Schedule Reports

2026-12-02: User accepted both current print layouts on local development site. Production deployment and full regression pending.

Both reports use the shared printable_delivery_schedule service and existing ERPNext schedules, SO, DN and SI. Print Preview uses compiled client HTML; keep HTML and JS synchronized. No transaction or legacy SQL writes.

The Delivery Schedule Workbench now opens Form View and Grouped View directly in their print preview layouts. Its print buttons request authorized rows and the accepted application template through `get_direct_print`; they do not navigate through Query Report.

Live Grouped View retrieved three QC rows on 2026-12-02; user confirmed preview works. Full PDF pagination, MC/provincial parity, exact legacy quantity semantics and coordinator labels remain unverified. Original single-underscore folders contain registration JSON; runtime triple-underscore folders contain accepted code. Consolidate before release without changing report names.

Read-only SQL metadata identified ARIS DeliverySchedNew, DeliverySchedNewDELME, DeliverySchedReportNew and dt_delsched; ARISMC DeliverySchedReportNew and dt_delsched. dt_delSchedMonitoring_rep is a textual false positive. C09 does not need T_DelSched or T_DelStatus synchronization. Verify external report callers, other databases and SQL Agent before excluding either table from EDI. No legacy changes authorized here.
