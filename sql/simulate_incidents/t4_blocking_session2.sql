-- T4 victim session: run in a second SQL*Plus connection.
-- Run only after t4_blocking_session1.sql completes and remains uncommitted.
-- Connect as SYSDBA in the second window before running this script.

BEGIN
    IF SYS_CONTEXT('USERENV', 'CON_ID') = '1' THEN
        EXECUTE IMMEDIATE 'ALTER SESSION SET CONTAINER = ORCLPDB';
    END IF;
END;
/

SELECT SYS_CONTEXT('USERENV', 'SID') AS victim_sid FROM dual;

-- Verify that the test row is currently locked by another session.
SELECT s.sid AS blocker_sid,
       s.serial# AS blocker_serial,
       s.username AS blocker_user,
       s.status,
       s.event
FROM v$session s
WHERE s.sid IN (
    SELECT DISTINCT l.session_id
    FROM v$locked_object l
    JOIN dba_objects o ON o.object_id = l.object_id
    WHERE o.owner = 'LOCK_TEST'
      AND o.object_name = 'LOCK_DEMO'
)
AND s.sid != SYS_CONTEXT('USERENV', 'SID');

SET TIMING ON
UPDATE lock_test.lock_demo
SET val = 'victim waiting'
WHERE id = 1;

PROMPT
PROMPT If this command waits, T4 blocking is active.
PROMPT Keep this SQL*Plus session open for at least 30 seconds.
PROMPT Run collection now; do not commit or interrupt the waiting session.
PROMPT
