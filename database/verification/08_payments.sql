-- Только paid учитывается в оплаченной сумме. При refunded остаток неизвестен: схема не содержит связи возврата с исходной оплатой.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT platezh_id AS "ID платежа",bron_id AS "ID брони",summa AS "Сумма",sposob_oplaty AS "Способ",
 status_platezha AS "Статус",data_platezha AS "Время",nomer_tranzakcii IS NOT NULL AS "Есть ссылка транзакции"
FROM public.payments ORDER BY platezh_id DESC LIMIT 100;
WITH totals AS (SELECT bron_id,COALESCE(sum(summa) FILTER(WHERE status_platezha='paid'),0) AS paid,
 bool_or(status_platezha='refunded') AS refunds FROM public.payments GROUP BY bron_id)
SELECT b.bron_id AS "Бронь",b.itogovaya_cena AS "Стоимость",COALESCE(t.paid,0) AS "Оплачено",
 CASE WHEN t.refunds THEN NULL ELSE greatest(0,b.itogovaya_cena-COALESCE(t.paid,0)) END AS "Расчётный остаток",
 COALESCE(t.refunds,false) AS "Есть история возврата"
FROM public.bookings b LEFT JOIN totals t ON t.bron_id=b.bron_id ORDER BY b.bron_id;
COMMIT;
