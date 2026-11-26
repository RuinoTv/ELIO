-- Только пустая изолированная демонстрационная база. Никогда не запускать на рабочей базе.
DO $guard$ BEGIN
 IF current_database() NOT IN ('elio_demo','elio_github_setup_test') THEN
  RAISE EXCEPTION 'Setup permitted only on isolated demo databases';
 END IF;
END $guard$;
SET LOCAL search_path = public, pg_catalog;
CREATE TABLE public."sql_studentter_demo" (
    "student_id" integer NOT NULL,
    "aty" text,
    "bagasy" integer
);

ALTER TABLE public."sql_studentter_demo" ADD CONSTRAINT "sql_studentter_demo_pkey" PRIMARY KEY (student_id);
INSERT INTO public.sql_studentter_demo(student_id,aty,bagasy) VALUES (1,'Student Demo 1',85),(2,'Student Demo 2',70),(3,'Student Demo 3',95);
