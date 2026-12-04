-- =====================================================================
-- Manual diagnostic queries (read-only)
-- =====================================================================
-- These queries mirror rules R1-R5 for troubleshooting when the platform is
-- not available.  Run as the monitoring account (DIAG_MONITOR).
--
--   sqlplus DIAG_MONITOR/<password>@//host:port/service @sql/diagnostic_queries.sql
--
-- Never use the output of this file as an automatic corrective action.
-- =====================================================================

SET ECHO OFF
SET FEEDBACK ON
SET LINESIZE 200
SET PAGESIZE 500
SET LONG 200
SET TIMING OFF

PROMPT
PROMPT =====================================================================
PROMPT R1 - CPU usage history (last 15 samples, percent of all CPUs)
PROMPT =====================================================================
-- "CPU Usage Per Sec" is stored in centiseconds per second; dividing by
-- CPU_COUNT gives a percentage of the whole instance.  From a PDB use the
-- container-aware view (V$SYSMETRIC_HISTORY is empty inside a PDB).
SELECT sample_time, cpu_usage_pct
  FROM (
       SELECT TO_CHAR(h.begin_time, 'YYYY-MM-DD HH24:MI:SS') AS sample_time,
              ROUND(
                  h.value / NVL(
                      (SELECT TO_NUMBER(value)
                         FROM v$parameter
                        WHERE name = 'cpu_count'), 1), 2
              ) AS cpu_usage_pct
         FROM v$con_sysmetric_history h
        WHERE h.metric_name = 'CPU Usage Per Sec'
          AND h.con_id = SYS_CONTEXT('USERENV', 'CON_ID')
        ORDER BY h.begin_time DESC
        FETCH FIRST 15 ROWS ONLY
  )
 ORDER BY sample_time ASC;

PROMPT
PROMPT =====================================================================
PROMPT R2 - Permanent tablespace capacity (warn >= 80%, critical >= 90%)
PROMPT =====================================================================
SELECT t.tablespace_name AS name,
       t.contents,
       ROUND(m.used_percent, 2) AS used_pct,
       ROUND(m.used_space * t.block_size / 1024 / 1024) AS used_mb,
       ROUND(m.tablespace_size * t.block_size / 1024 / 1024) AS allocated_mb,
       df.autoextend
  FROM dba_tablespace_usage_metrics m
  JOIN dba_tablespaces t
    ON t.tablespace_name = m.tablespace_name
  LEFT JOIN (
       SELECT tablespace_name,
              MAX(CASE WHEN autoextensible = 'YES' THEN 'YES' ELSE 'NO' END)
                  AS autoextend
         FROM dba_data_files
        GROUP BY tablespace_name
  ) df
    ON df.tablespace_name = t.tablespace_name
 WHERE t.contents = 'PERMANENT'
 ORDER BY m.used_percent DESC;

PROMPT
PROMPT =====================================================================
PROMPT R3 - Invalid objects with compilation errors
PROMPT =====================================================================
SELECT o.owner,
       o.object_name,
       o.object_type,
       o.status,
       TO_CHAR(o.last_ddl_time, 'YYYY-MM-DD HH24:MI:SS') AS last_ddl_time,
       e.line AS error_line,
       e.position AS error_position,
       e.text AS error_text
  FROM dba_objects o
  LEFT JOIN dba_errors e
    ON e.owner = o.owner
   AND e.name = o.object_name
   AND e.type = o.object_type
 WHERE o.status = 'INVALID'
   AND o.owner NOT IN ('SYS', 'SYSTEM', 'OUTLN', 'DBSNMP', 'AUDSYS')
 ORDER BY o.owner, o.object_name, e.sequence;

PROMPT
PROMPT =====================================================================
PROMPT R4 - Blocking sessions (waiting > 30 seconds)
PROMPT =====================================================================
SELECT s.sid AS blocker_sid,
       s.serial# AS blocker_serial,
       s.username AS blocker_user,
       s.status AS blocker_status,
       w.sid AS victim_sid,
       w.serial# AS victim_serial,
       w.username AS victim_user,
       w.event AS victim_event,
       NVL(w.seconds_in_wait, 0) AS seconds_in_wait,
       w.sql_id AS victim_sql_id
  FROM v$session w
  JOIN v$session s
    ON s.sid = w.blocking_session
 WHERE w.blocking_session IS NOT NULL
   AND NVL(w.seconds_in_wait, 0) >= 30
 ORDER BY seconds_in_wait DESC, blocker_sid, victim_sid;

PROMPT
PROMPT =====================================================================
PROMPT R5 - Long-running active SQL (>= 300 seconds)
PROMPT =====================================================================
SELECT s.sid,
       s.serial# AS serial,
       s.username,
       s.sql_id,
       TO_CHAR(s.sql_exec_start, 'YYYY-MM-DD HH24:MI:SS') AS sql_exec_start,
       ROUND((CAST(SYSTIMESTAMP AS DATE) - CAST(s.sql_exec_start AS DATE)) * 86400, 1)
           AS exec_seconds,
       s.event,
       SUBSTR(q.sql_text, 1, 200) AS sql_text
  FROM v$session s
  LEFT JOIN v$sql q
    ON q.sql_id = s.sql_id
   AND q.child_number = s.sql_child_number
 WHERE s.status = 'ACTIVE'
   AND s.sql_id IS NOT NULL
   AND s.sql_exec_start IS NOT NULL
   AND s.username IS NOT NULL
 ORDER BY exec_seconds DESC
 FETCH FIRST 100 ROWS ONLY;

PROMPT
PROMPT Done.  Correlate findings with docs/rules_catalog.md.
PROMPT
