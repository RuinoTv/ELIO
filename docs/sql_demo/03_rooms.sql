-- Наблюдайте текущий физический статус выбранного номера, а не доступность всех будущих дат.
-- Создание бронирования само по себе не меняет rooms.status.
BEGIN READ ONLY;
SELECT current_database() AS database_name;
SELECT komnata_id, nomer_komnaty, kategoriya, etazh, vmestimost,
       cena_za_noch, status, data_poslednei_uborki
FROM public.rooms ORDER BY nomer_komnaty, komnata_id;
COMMIT;
