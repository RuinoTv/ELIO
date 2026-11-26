-- Запустите после регистрации платежа в карточке бронирования.
-- Связь с бронированием: payments.bron_id -> bookings.bron_id.
BEGIN READ ONLY;
SELECT current_database() AS database_name;
SELECT platezh_id, bron_id, summa, sposob_oplaty, status_platezha, data_platezha
FROM public.payments ORDER BY platezh_id DESC LIMIT 50;
COMMIT;
