-- Метаданные четырёх функций и одной процедуры. Процедура здесь НЕ вызывается; тело показывается для проверки зависимости только от учебной таблицы.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT p.proname AS "Объект",CASE p.prokind WHEN 'p' THEN 'процедура' ELSE 'функция' END AS "Вид",
 pg_get_function_arguments(p.oid) AS "Аргументы",pg_get_function_result(p.oid) AS "Возвращает",pg_get_functiondef(p.oid) AS "Определение"
FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.proname IN ('ulken_san','bagany_anyqtau','sandar_kosyndysy','shitat_so_skidkoi','bagany_zhangartu') ORDER BY p.proname;
SELECT student_id AS "ID учебной записи",bagasy AS "Учебная оценка" FROM public.sql_studentter_demo ORDER BY student_id;
COMMIT;
