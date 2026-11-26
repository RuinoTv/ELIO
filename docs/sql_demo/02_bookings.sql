-- Запускайте после создания, заселения или выезда; сравнивайте одну строку по bron_id.
-- Связи: bookings.gost_id -> guests.gost_id; bookings.komnata_id -> rooms.komnata_id.
BEGIN READ ONLY;
SELECT current_database() AS database_name;
SELECT b.bron_id, b.gost_id, concat_ws(' ', g.familiya, g.imya) AS guest_name,
       b.komnata_id, r.nomer_komnaty, b.data_broni, b.data_zaezda, b.data_viezda,
       b.vzroslye, b.deti, b.itogovaya_cena, b.status_broni
FROM public.bookings b
JOIN public.guests g ON g.gost_id = b.gost_id
JOIN public.rooms r ON r.komnata_id = b.komnata_id
ORDER BY b.bron_id DESC LIMIT 50;
COMMIT;
