-- Oracle Diagnostic Platform — reference diagnostic queries (Person 1)
-- The collectors in backend/collector/ execute these read-only queries with
-- DIAG_MONITOR. They are never corrective or destructive.
-- The 5 rules are documented in docs/rules_catalog.md.

-- R1 HIGH_CPU: instance CPU usage percentage samples.
-- "CPU Usage Per Sec" is in centiseconds of CPU per second; dividing by
-- CPU_COUNT (from v$parameter) gives a percentage of total capacity.
SELECT begin_time, end_time, value
FROM v$sysmetric_history
WHERE metric_name = 'CPU Usage Per Sec'
ORDER BY begin_time;

SELECT value FROM v$parameter WHERE name = 'cpu_count';

-- R2 TABLESPACE_NEAR_CAPACITY: permanent tablespaces, maximum-capacity aware.
-- used_space is in blocks (DBA_TABLESPACES.block_size). TEMPORARY and UNDO
-- tablespaces are excluded by t.contents = 'PERMANENT'.
SELECT t.tablespace_name,
       t.contents,
       t.block_size,
       t.status,
       m.used_space,
       m.tablespace_size,
       NVL((SELECT SUM(CASE
                         WHEN f.autoextensible = 'YES' AND f.maxbytes > f.bytes
                         THEN f.maxbytes
                         ELSE f.bytes
                       END)
            FROM dba_data_files f
            WHERE f.tablespace_name = t.tablespace_name), 0) AS max_bytes,
       (SELECT COUNT(*) FROM dba_data_files f
         WHERE f.tablespace_name = t.tablespace_name) AS datafile_count,
       (SELECT COUNT(*) FROM dba_data_files f
         WHERE f.tablespace_name = t.tablespace_name
           AND f.autoextensible = 'YES') AS autoextend_count
FROM dba_tablespaces t
JOIN dba_tablespace_usage_metrics m
  ON m.tablespace_name = t.tablespace_name
WHERE t.contents = 'PERMANENT'
ORDER BY t.tablespace_name;

-- R3 INVALID_OBJECTS: invalid application objects + compilation errors.
-- Oracle-maintained schemas are excluded in the collector query.
SELECT owner, object_name, object_type, status, created, last_ddl_time
FROM dba_objects
WHERE status = 'INVALID'
ORDER BY owner, object_name;

SELECT owner, name, type, line, position, text
FROM dba_errors
ORDER BY owner, name, type, line;

-- R4 BLOCKING_SESSIONS: blocking relationships and wait durations.
SELECT sid, serial#, username, status, event, seconds_in_wait, sql_id,
       blocking_session, blocking_session_status, blocking_session_serial#
FROM v$session
WHERE type = 'USER'
ORDER BY sid;

-- R5 LONG_RUNNING_QUERY: active SQL executions with SQL_EXEC_START.
-- Duration is computed from SQL_EXEC_START, never LAST_CALL_ET alone.
SELECT s.sid,
       s.serial#,
       s.username,
       s.sql_id,
       s.sql_exec_start,
       s.status,
       s.event,
       s.seconds_in_wait,
       SUBSTR(q.sql_text, 1, 200) AS sql_text_preview
FROM v$session s
LEFT JOIN v$sql q
  ON q.sql_id = s.sql_id
 AND q.child_number = s.sql_child_number
WHERE s.status = 'ACTIVE'
  AND s.type = 'USER'
  AND s.sql_id IS NOT NULL
  AND s.sql_exec_start IS NOT NULL
  AND s.username IS NOT NULL
  AND s.username <> 'DIAG_MONITOR'
ORDER BY s.sql_exec_start;
