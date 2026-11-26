-- Связь гостя и комнаты, даты, цена и статус. Вторая выборка должна быть пустой: неверные даты или количество гостей.
-- Выполняйте файл целиком. Все выборки используют один снимок данных.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_database() AS "Проверяемая база";
SELECT b.bron_id AS "ID брони",b.gost_id AS "ID гостя",concat_ws(' ',g.familiya,g.imya) AS "Гость",
 r.nomer_komnaty AS "Номер",b.data_broni AS "Создана",b.data_zaezda AS "Заезд",b.data_viezda AS "Выезд",
 b.vzroslye AS "Взрослые",b.deti AS "Дети",b.itogovaya_cena AS "Стоимость",b.status_broni AS "Статус"
FROM public.bookings b JOIN public.guests g ON g.gost_id=b.gost_id JOIN public.rooms r ON r.komnata_id=b.komnata_id
ORDER BY b.bron_id DESC LIMIT 100;
SELECT bron_id AS "Проблемная бронь" FROM public.bookings
WHERE data_viezda<=data_zaezda OR data_broni>data_zaezda OR vzroslye<1 OR deti<0;
SELECT status_broni AS "Статус",count(*) AS "Количество" FROM public.bookings GROUP BY 1 ORDER BY 1;
COMMIT;
