-- Обзор базы и расширений. Имя должно совпадать с базой запущенного ELIO. Числа строк ниже — оценка статистики, не точный счёт.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT current_database() AS "База данных", current_setting('server_version') AS "PostgreSQL",
       current_setting('server_encoding') AS "Кодировка", current_setting('TimeZone') AS "Часовой пояс";
SELECT tablename AS "Таблица" FROM pg_catalog.pg_tables WHERE schemaname='public' ORDER BY 1;
SELECT viewname AS "Представление" FROM pg_catalog.pg_views WHERE schemaname='public' ORDER BY 1;
SELECT relname AS "Таблица",n_live_tup AS "Оценка строк" FROM pg_stat_user_tables WHERE schemaname='public' ORDER BY 1;
SELECT extname AS "Расширение",extversion AS "Версия" FROM pg_extension ORDER BY 1;
COMMIT;
