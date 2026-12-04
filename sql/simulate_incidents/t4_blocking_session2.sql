-- T4 victim session: run in a second SQL*Plus connection.
-- Run only after t4_blocking_session1.sql completes and remains uncommitted.

BEGIN
    IF SYS_CONTEXT('USERENV', 'CON_ID') = '1' THEN
        EXECUTE IMMEDIATE 'ALTER SESSION SET CONTAINER = ORCLPDB';
    END IF;
END;
/

SELECT SYS_CONTEXT('USERENV', 'SID') AS victim_sid FROM dual;

SET TIMING ON
UPDATE lock_test.lock_demo
SET val = 'victim waiting'
WHERE id = 1;

PROMPT
PROMPT If this command waits, T4 blocking is active.
PROMPT Keep this SQL*Plus session open for at least 30 seconds.
PROMPT
