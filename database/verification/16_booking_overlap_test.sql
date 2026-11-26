-- ВНИМАНИЕ: только изолированные elio_demo / elio_github_setup_test, НИКОГДА RRRT.
-- Откройте новый Query Tool без незавершённой транзакции и выполните ВЕСЬ файл.
-- Временно создаются синтетические комната, гость и брони. В конце всегда ROLLBACK.
-- Отрицательные ID и OVERRIDING SYSTEM VALUE не расходуют identity-последовательности.
-- Ожидается NOTICE PASS и SQLSTATE 23P01 от указанного exclusion constraint.
-- SKIP / FAIL не означают успех. При неожиданной ошибке проверяйте Messages.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '15s';
SELECT current_database() AS "Проверяемая база";
-- Сначала проверяем реальное определение: комната, полуинтервал [), активные статусы.
SELECT conname AS "Ограничение", pg_get_constraintdef(oid) AS "Определение",
       convalidated AS "Проверено"
FROM pg_catalog.pg_constraint
WHERE conrelid = 'public.bookings'::regclass
  AND conname = 'bookings_no_active_room_overlap' AND contype = 'x';

DO $test$
DECLARE
    probe_id integer := -1000000000 - (pg_backend_pid() % 90000000) * 10;
    suffix text := pg_backend_pid()::text || '-' || txid_current()::text;
    phone_digits text := lpad((pg_backend_pid() % 10000000)::text, 7, '0');
    rejected boolean := false;
    violated_constraint text;
BEGIN
    -- Проверка выполняется ДО любого INSERT. Другие имена не разрешены.
    IF current_database() NOT IN ('elio_demo', 'elio_github_setup_test') THEN
        RAISE WARNING 'SKIP: test allowed only on isolated elio_demo / elio_github_setup_test';
        RETURN;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_constraint
        WHERE conrelid = 'public.bookings'::regclass
          AND conname = 'bookings_no_active_room_overlap'
          AND contype = 'x' AND convalidated
    ) THEN
        RAISE WARNING 'FAIL: validated bookings_no_active_room_overlap is missing';
        RETURN;
    END IF;

    INSERT INTO public.rooms
        (komnata_id, nomer_komnaty, etazh, kategoriya, vmestimost,
         cena_za_noch, status, trebuemyi_uroven_dostupa)
    OVERRIDING SYSTEM VALUE VALUES
        (probe_id, 'VF' || pg_backend_pid()::text, 1, 'Economy', 2,
         10000, 'available', 1);

    -- Значения вымышленные; телефон — заполнитель формата схемы, не для связи.
    INSERT INTO public.guests
        (gost_id, imya, familiya, data_rozhdeniya, telefon, pochta,
         nomer_dokumenta, grazhdanstvo, gorod)
    OVERRIDING SYSTEM VALUE VALUES
        (probe_id, 'VERIFY', 'ROLLBACK', DATE '1990-01-01',
         '+7 799 ' || substr(phone_digits,1,3) || ' ' || substr(phone_digits,4,2)
                    || ' ' || substr(phone_digits,6,2),
         'verify-' || suffix || '@example.invalid', 'VERIFY-' || suffix, 'Demo', 'Demo');

    INSERT INTO public.bookings
        (bron_id, gost_id, komnata_id, data_zaezda, data_viezda, itogovaya_cena, status_broni)
    OVERRIDING SYSTEM VALUE VALUES
        (probe_id, probe_id, probe_id, CURRENT_DATE + 30, CURRENT_DATE + 32, 20000, 'reserved');

    -- Вложенный блок — под-транзакция: ожидаемая ошибка не ломает внешний ROLLBACK.
    BEGIN
        INSERT INTO public.bookings
            (bron_id, gost_id, komnata_id, data_zaezda, data_viezda, itogovaya_cena, status_broni)
        OVERRIDING SYSTEM VALUE VALUES
            (probe_id - 1, probe_id, probe_id, CURRENT_DATE + 31, CURRENT_DATE + 33, 20000, 'reserved');
    EXCEPTION WHEN exclusion_violation THEN
        GET STACKED DIAGNOSTICS violated_constraint = CONSTRAINT_NAME;
        IF violated_constraint <> 'bookings_no_active_room_overlap' THEN
            RAISE;
        END IF;
        rejected := true;
    END;

    IF NOT rejected THEN
        RAISE EXCEPTION 'Expected overlap rejection did not occur';
    END IF;
    RAISE NOTICE 'PASS: bookings_no_active_room_overlap rejected overlap (SQLSTATE 23P01); ROLLBACK follows';
EXCEPTION WHEN OTHERS THEN
    -- Ошибка откатывает весь DO-блок, включая фикстуры. Не выводим содержимое строк.
    RAISE WARNING 'FAIL: overlap test SQLSTATE %; all probe rows rolled back; inspect schema and permissions', SQLSTATE;
END
$test$;
ROLLBACK;
