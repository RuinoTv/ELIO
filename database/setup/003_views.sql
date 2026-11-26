-- Только пустая изолированная демонстрационная база. Никогда не запускать на рабочей базе.
DO $guard$ BEGIN
 IF current_database() NOT IN ('elio_demo','elio_github_setup_test') THEN
  RAISE EXCEPTION 'Setup permitted only on isolated demo databases';
 END IF;
END $guard$;
SET LOCAL search_path = public, pg_catalog;

CREATE VIEW public."booking_details_view" AS
 SELECT b.bron_id,
    g.imya AS imya_gostya,
    g.familiya AS familiya_gostya,
    r.nomer_komnaty,
    r.kategoriya,
    b.data_zaezda,
    b.data_viezda,
    b.itogovaya_cena,
    b.status_broni
   FROM ((bookings b
     JOIN guests g ON ((g.gost_id = b.gost_id)))
     JOIN rooms r ON ((r.komnata_id = b.komnata_id)));
CREATE VIEW public."employee_details_view" AS
 SELECT sotrudnik_id,
    imya,
    familiya,
    dolzhnost,
    zarplata,
    uroven_dostupa,
    data_priema,
    status_sotrudnika
   FROM employees;