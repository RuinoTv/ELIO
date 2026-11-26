-- Настоящее существующее представление: объединяет бронирования, гостей и номера.
-- Оно не хранит отдельную копию: после фиксации операции в ELIO повторный SELECT видит изменения.
BEGIN READ ONLY;
SELECT current_database() AS database_name;
-- Дополнительные участники не дублируют основного гостя из bookings.gost_id.
-- Даты рождения, возраст, документы и имена участников здесь не раскрываются.
SELECT bron_id, count(*) AS additional_occupants,
       count(*) FILTER (WHERE occupant_kind = 'adult') AS additional_adults,
       count(*) FILTER (WHERE occupant_kind = 'child') AS children
FROM public.booking_occupants GROUP BY bron_id ORDER BY bron_id DESC LIMIT 50;
SELECT bron_id, bed_preference, sleeping_arrangement,
       child_separate_sleeping_place, requested_services
FROM public.booking_preferences ORDER BY bron_id DESC LIMIT 50;
SELECT bron_id, imya_gostya, familiya_gostya, nomer_komnaty, kategoriya,
       data_zaezda, data_viezda, itogovaya_cena, status_broni
FROM public.booking_details_view ORDER BY bron_id DESC LIMIT 50;
COMMIT;
