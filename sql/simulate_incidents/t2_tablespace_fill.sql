-- T2 fill: switch to ORCLPDB when launched from CDB$ROOT.
BEGIN
    IF SYS_CONTEXT('USERENV', 'CON_ID') = '1' THEN
        EXECUTE IMMEDIATE 'ALTER SESSION SET CONTAINER = ORCLPDB';
    END IF;
END;
/

TRUNCATE TABLE diag_test.fill_t;

BEGIN
    FOR r IN 1..20 LOOP
        INSERT /*+ APPEND */ INTO diag_test.fill_t
        SELECT LEVEL + (r - 1) * 1000,
               RPAD('x', 2000, 'x')
        FROM dual
        CONNECT BY LEVEL <= 1000;
        COMMIT;
    END LOOP;
EXCEPTION
    WHEN OTHERS THEN
        COMMIT;
        DBMS_OUTPUT.PUT_LINE('T2 fill stopped: ' || SQLERRM);
END;
/

SELECT COUNT(*) AS row_count,
       ROUND(SUM(LENGTH(pad)) / 1024 / 1024, 2) AS pad_mb
FROM diag_test.fill_t;

SELECT tablespace_name,
       ROUND(tablespace_size * 8192 / 1024 / 1024, 2) AS total_mb,
       ROUND(used_space * 8192 / 1024 / 1024, 2) AS used_mb,
       ROUND(used_percent, 2) AS used_pct
FROM dba_tablespace_usage_metrics
WHERE tablespace_name = 'DIAG_TS';
