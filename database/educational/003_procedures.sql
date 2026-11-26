-- Только пустая изолированная демонстрационная база. Никогда не запускать на рабочей базе.
DO $guard$ BEGIN
 IF current_database() NOT IN ('elio_demo','elio_github_setup_test') THEN
  RAISE EXCEPTION 'Setup permitted only on isolated demo databases';
 END IF;
END $guard$;
SET LOCAL search_path = public, pg_catalog;

CREATE OR REPLACE PROCEDURE public.bagany_zhangartu(IN p_student_id integer, IN p_zhana_baga integer)
 LANGUAGE plpgsql
AS $procedure$
BEGIN
    UPDATE sql_studentter_demo
    SET bagasy = p_zhana_baga
    WHERE student_id = p_student_id;
END;
$procedure$
;