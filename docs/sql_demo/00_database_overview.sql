-- Обзор текущей базы. Сначала проверьте имя: это должна быть база запущенного ELIO.
-- На защите выберите изолированную elio_demo; рабочая база не нужна.
BEGIN READ ONLY;
SELECT current_database() AS database_name;
SELECT schemaname, tablename FROM pg_catalog.pg_tables
WHERE schemaname = 'public' ORDER BY tablename;
SELECT schemaname, viewname FROM pg_catalog.pg_views
WHERE schemaname = 'public' ORDER BY viewname;
-- Дополнительные таблицы находятся автоматически: их существование в другой копии не предполагается.
-- n_live_tup — оценка статистики, она обновляется не мгновенно.
SELECT relname AS additional_table, n_live_tup AS estimated_rows
FROM pg_catalog.pg_stat_all_tables
WHERE schemaname = 'public' AND relname NOT IN
  ('booking_occupants','booking_preferences','bookings','elio_users','employees',
   'guests','payments','room_cleaning','rooms','work_shifts')
ORDER BY relname;
-- Точные количества строк на момент запуска; содержимое аккаунтов не раскрывается.
SELECT 'booking_occupants' AS table_name, count(*) AS row_count FROM public.booking_occupants
UNION ALL SELECT 'booking_preferences', count(*) FROM public.booking_preferences
UNION ALL SELECT 'bookings', count(*) FROM public.bookings
UNION ALL SELECT 'elio_users', count(*) FROM public.elio_users
UNION ALL SELECT 'employees', count(*) FROM public.employees
UNION ALL SELECT 'guests', count(*) FROM public.guests
UNION ALL SELECT 'payments', count(*) FROM public.payments
UNION ALL SELECT 'room_cleaning', count(*) FROM public.room_cleaning
UNION ALL SELECT 'rooms', count(*) FROM public.rooms
UNION ALL SELECT 'work_shifts', count(*) FROM public.work_shifts
ORDER BY table_name;
COMMIT;
