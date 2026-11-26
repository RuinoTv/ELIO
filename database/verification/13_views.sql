-- Оба существующих представления и их определения. Данные зарплат из employee_details_view не выводятся.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT viewname AS "Представление",definition AS "SQL определение" FROM pg_views
WHERE schemaname='public' ORDER BY viewname;
SELECT bron_id AS "Бронь",imya_gostya AS "Имя гостя",familiya_gostya AS "Фамилия гостя",nomer_komnaty AS "Номер",
 kategoriya AS "Категория",data_zaezda AS "Заезд",data_viezda AS "Выезд",itogovaya_cena AS "Цена",status_broni AS "Статус"
FROM public.booking_details_view ORDER BY bron_id DESC LIMIT 100;
SELECT sotrudnik_id AS "Сотрудник",imya AS "Имя",familiya AS "Фамилия",dolzhnost AS "Должность",status_sotrudnika AS "Состояние"
FROM public.employee_details_view ORDER BY sotrudnik_id;
COMMIT;
