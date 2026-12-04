-- T3: create an invalid application procedure under APP_TEST.
-- Run as SYS from CDB$ROOT or directly in ORCLPDB.

BEGIN
    IF SYS_CONTEXT('USERENV', 'CON_ID') = '1' THEN
        EXECUTE IMMEDIATE 'ALTER SESSION SET CONTAINER = ORCLPDB';
    END IF;
END;
/

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*)
      INTO v_count
      FROM dba_users
     WHERE username = 'APP_TEST';

    IF v_count = 0 THEN
        EXECUTE IMMEDIATE
            'CREATE USER app_test IDENTIFIED BY "AppTest2026!" ' ||
            'DEFAULT TABLESPACE USERS ACCOUNT UNLOCK';
    ELSE
        EXECUTE IMMEDIATE 'ALTER USER app_test ACCOUNT UNLOCK';
    END IF;

    EXECUTE IMMEDIATE 'ALTER USER app_test DEFAULT TABLESPACE USERS';
    EXECUTE IMMEDIATE 'GRANT CREATE SESSION, CREATE PROCEDURE TO app_test';
END;
/

CREATE OR REPLACE PROCEDURE app_test.bad_proc AS
BEGIN
  v_missing := 1;
END;
/

SHOW ERRORS PROCEDURE app_test.bad_proc

SELECT owner, object_name, object_type, status
FROM dba_objects
WHERE owner = 'APP_TEST'
  AND object_name = 'BAD_PROC';

SELECT line, position, text
FROM dba_errors
WHERE owner = 'APP_TEST'
  AND name = 'BAD_PROC';

PROMPT
PROMPT T3 invalid object created for application schema APP_TEST.
PROMPT Run python scripts/run_collection_once.py to collect it.
PROMPT Cleanup with: @sql/simulate_incidents/t3_invalid_object_cleanup.sql
PROMPT
