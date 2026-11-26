-- Последние гости и число их бронирований. Документы, даты рождения, телефон и почта намеренно не выводятся.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT g.gost_id AS "ID гостя",concat_ws(' ',g.familiya,g.imya) AS "Гость",
 g.data_registracii AS "Дата регистрации",g.vip_status AS "VIP",count(b.bron_id) AS "Бронирований"
FROM public.guests g LEFT JOIN public.bookings b ON b.gost_id=g.gost_id
GROUP BY g.gost_id ORDER BY g.gost_id DESC LIMIT 100;
COMMIT;
