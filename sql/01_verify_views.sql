-- Verify DIAG_MONITOR privileges and view access.
-- Run connected AS DIAG_MONITOR (not SYS/SYSTEM):
--   sqlplus DIAG_MONITOR/<password>@localhost:1521/ORCLPDB
--   @sql/01_verify_views.sql
-- Every query must return rows without ORA-00942/ORA-01031.

SET SERVEROUTPUT ON

PROMPT Current user (must be DIAG_MONITOR):
SELECT USER AS current_user FROM dual;

PROMPT Instance and database:
SELECT name, dbid, open_mode FROM v$database;
SELECT instance_name, version_full FROM v$instance;

PROMPT Required view access:
SELECT COUNT(*) AS v_sysmetric_rows FROM v$sysmetric;
SELECT COUNT(*) AS v_sysmetric_history_rows FROM v$sysmetric_history;
SELECT COUNT(*) AS v_session_rows FROM v$session;
SELECT COUNT(*) AS v_sql_rows FROM v$sql;
SELECT COUNT(*) AS v_parameter_rows FROM v$parameter;
SELECT COUNT(*) AS dba_tablespaces_rows FROM dba_tablespaces;
SELECT COUNT(*) AS dba_usage_metrics_rows FROM dba_tablespace_usage_metrics;
SELECT COUNT(*) AS dba_data_files_rows FROM dba_data_files;
SELECT COUNT(*) AS dba_objects_rows FROM dba_objects;
SELECT COUNT(*) AS dba_errors_rows FROM dba_errors;

PROMPT All required views are readable when no ORA error was shown above.
