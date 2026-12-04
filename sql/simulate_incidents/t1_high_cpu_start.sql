-- T1: High CPU simulation for Oracle Diagnostic Platform
-- Run as SYS in ORCLPDB. The test creates sixteen temporary scheduler jobs,
-- each consuming CPU for 10 minutes. It does not use or store a password.

DECLARE
    v_job_prefix CONSTANT VARCHAR2(30) := 'DIAG_T1_CPU';
    v_job_name    VARCHAR2(30);
BEGIN
    FOR v_worker IN 1..16 LOOP
        v_job_name := v_job_prefix || '_' || v_worker;

        BEGIN
            DBMS_SCHEDULER.DROP_JOB(v_job_name, force => TRUE);
        EXCEPTION
            WHEN OTHERS THEN
                NULL;
        END;

        DBMS_SCHEDULER.CREATE_JOB(
            job_name        => v_job_name,
            job_type        => 'PLSQL_BLOCK',
            job_action      => '
                DECLARE
                    t0 NUMBER := DBMS_UTILITY.GET_TIME;
                    x  NUMBER := 0;
                    y  NUMBER;
                BEGIN
                    WHILE (DBMS_UTILITY.GET_TIME - t0) / 100 < 600 LOOP
                        FOR i IN 1..10000 LOOP
                            x := MOD(x * 7 + i, 1000003);
                            y := MOD(x * 13 + i, 100003);
                        END LOOP;
                    END LOOP;
                END;',
            start_date      => SYSTIMESTAMP,
            enabled         => TRUE,
            auto_drop       => TRUE,
            comments        => 'Temporary high-CPU test for Oracle Diagnostic Platform'
        );
    END LOOP;
END;
/

SELECT job_name, enabled, state, run_count
FROM user_scheduler_jobs
WHERE job_name LIKE 'DIAG_T1_CPU_%'
ORDER BY job_name;

PROMPT
PROMPT T1 CPU stress started: 16 workers for 10 minutes.
PROMPT Wait at least 3 monitoring intervals, then run:
PROMPT   python scripts/run_collection_once.py
PROMPT Stop the test with:
PROMPT   @sql/simulate_incidents/t1_high_cpu_stop.sql
PROMPT