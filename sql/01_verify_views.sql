-- =====================================================================
-- Verify that the monitoring account can read every view used by the
-- collectors.  Run while connected as the monitoring account:
--
--   sqlplus DIAG_MONITOR/<password>@//host:port/service @sql/01_verify_views.sql
--
-- Every query is read-only.  A "VIEW" column showing MISSING means the
-- corresponding grant in sql/00_create_users.sql was not applied.
-- =====================================================================

SET ECHO OFF
SET FEEDBACK ON
SET LINESIZE 160
SET PAGESIZE 200
COLUMN view_name FORMAT A34
COLUMN status FORMAT A10

PROMPT
PROMPT 1) Current user and instance
SELECT USER AS connected_as,
       SYS_CONTEXT('USERENV', 'DB_NAME') AS db_name,
       SYS_CONTEXT('USERENV', 'SERVER_HOST') AS server_host
  FROM dual;

PROMPT
PROMPT 2) Required views
WITH required_views AS (
    SELECT 'V$SYSMETRIC_HISTORY' AS view_name FROM dual UNION ALL
    SELECT 'V$CON_SYSMETRIC_HISTORY' FROM dual UNION ALL
    SELECT 'V$PARAMETER' FROM dual UNION ALL
    SELECT 'V$SESSION' FROM dual UNION ALL
    SELECT 'V$SQL' FROM dual UNION ALL
    SELECT 'V$VERSION' FROM dual UNION ALL
    SELECT 'DBA_OBJECTS' FROM dual UNION ALL
    SELECT 'DBA_ERRORS' FROM dual UNION ALL
    SELECT 'DBA_TABLESPACES' FROM dual UNION ALL
    SELECT 'DBA_DATA_FILES' FROM dual UNION ALL
    SELECT 'DBA_TEMP_FILES' FROM dual UNION ALL
    SELECT 'DBA_TABLESPACE_USAGE_METRICS' FROM dual
)
SELECT view_name,
       CASE
           WHEN EXISTS (
               SELECT 1
                 FROM all_views v
                WHERE v.view_name = r.view_name
           )
           OR EXISTS (
               SELECT 1
                 FROM v$fixed_view_definition f
                WHERE f.view_name = r.view_name
           )
           THEN 'OK'
           ELSE 'CHECK'
       END AS status
  FROM required_views r
 ORDER BY view_name;

PROMPT
PROMPT 3) Functional smoke checks (one row each)
SELECT COUNT(*) AS cpu_history_samples
  FROM v$con_sysmetric_history
 WHERE metric_name = 'CPU Usage Per Sec'
   AND con_id = SYS_CONTEXT('USERENV', 'CON_ID');

SELECT COUNT(*) AS tablespaces FROM dba_tablespaces;

SELECT COUNT(*) AS invalid_objects
  FROM dba_objects
 WHERE status = 'INVALID';

SELECT COUNT(*) AS sessions_visible
  FROM v$session;

SELECT COUNT(*) AS blocking_relationships
  FROM v$session
 WHERE blocking_session IS NOT NULL;

SELECT COUNT(*) AS active_sql
  FROM v$session
 WHERE status = 'ACTIVE'
   AND sql_id IS NOT NULL;

PROMPT
PROMPT If every statement returned a result, the account is ready.
PROMPT
