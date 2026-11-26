-- Два публичных учебных аккаунта. Только новые хэши AuthService; не данные исходной базы.
DO $guard$ BEGIN IF current_database() NOT IN ('elio_demo','elio_github_setup_test') THEN
 RAISE EXCEPTION 'Demo accounts require an isolated demo database'; END IF; END $guard$;
INSERT INTO elio_users(employee_id,username,password_hash,user_role,is_active,must_change_password,session_version) VALUES
(NULL,'TR','pbkdf2_sha256$600000$5caa924e0154d2ba0b58b74e8f2a0bcf$9e55d18a7dc2608f69c07ccbb53c8062239dc6b7be2cdf9c3941f702b46631a0','owner',true,false,0),
(1,'Timur','pbkdf2_sha256$600000$ef93df4c8b13fbdcaaa6e888160e4954$a0941742aeadbf1ba349463aec23727b520640016e1a016e5a0ed35af38ebdd6','employee',true,false,0);
