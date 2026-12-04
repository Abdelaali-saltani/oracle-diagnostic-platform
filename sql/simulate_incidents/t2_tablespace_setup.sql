-- T2 setup: create or reuse a local test tablespace and test user.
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
      FROM dba_tablespaces
     WHERE tablespace_name = 'DIAG_TS';

    IF v_count = 0 THEN
        -- Use a new filename so an existing/leftover DIAG_TS01.DBF is never reused.
        EXECUTE IMMEDIATE
            'CREATE TABLESPACE diag_ts ' ||
            'DATAFILE ''C:\ORACLE\ORADATA\ORCL\ORCLPDB\DIAG_TS02.DBF'' ' ||
            'SIZE 50M AUTOEXTEND OFF ' ||
            'EXTENT MANAGEMENT LOCAL UNIFORM SIZE 128K';
    END IF;

    SELECT COUNT(*)
      INTO v_count
      FROM dba_users
     WHERE username = 'DIAG_TEST';

    IF v_count = 0 THEN
        EXECUTE IMMEDIATE
            'CREATE USER diag_test IDENTIFIED BY "DiagTest2026!" ' ||
            'DEFAULT TABLESPACE diag_ts ACCOUNT UNLOCK';
    ELSE
        EXECUTE IMMEDIATE 'ALTER USER diag_test ACCOUNT UNLOCK';
    END IF;

    EXECUTE IMMEDIATE 'ALTER USER diag_test DEFAULT TABLESPACE diag_ts';
    EXECUTE IMMEDIATE 'ALTER USER diag_test QUOTA UNLIMITED ON diag_ts';
    EXECUTE IMMEDIATE 'GRANT CREATE SESSION, CREATE TABLE TO diag_test';

    SELECT COUNT(*)
      INTO v_count
      FROM dba_objects
     WHERE owner = 'DIAG_TEST'
       AND object_name = 'FILL_T'
       AND object_type = 'TABLE';

    IF v_count = 0 THEN
        EXECUTE IMMEDIATE
            'CREATE TABLE diag_test.fill_t ' ||
            '(id NUMBER, pad VARCHAR2(2000)) TABLESPACE diag_ts';
    ELSE
        EXECUTE IMMEDIATE 'TRUNCATE TABLE diag_test.fill_t';
    END IF;
END;
/

SELECT SYS_CONTEXT('USERENV', 'CON_NAME') AS container FROM dual;

SELECT tablespace_name, status, contents
  FROM dba_tablespaces
 WHERE tablespace_name = 'DIAG_TS';

SELECT username, account_status, default_tablespace
  FROM dba_users
 WHERE username = 'DIAG_TEST';

PROMPT T2 tablespace setup complete.
PROMPT Run t2_tablespace_fill.sql next.
