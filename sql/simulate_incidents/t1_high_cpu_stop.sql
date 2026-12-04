-- T1 cleanup: stop all temporary CPU stress jobs.

BEGIN
    FOR r IN (
        SELECT job_name
        FROM user_scheduler_jobs
        WHERE job_name LIKE 'DIAG_T1_CPU_%'
    ) LOOP
        BEGIN
            DBMS_SCHEDULER.STOP_JOB(r.job_name, force => TRUE);
        EXCEPTION
            WHEN OTHERS THEN
                NULL;
        END;

        BEGIN
            DBMS_SCHEDULER.DROP_JOB(r.job_name, force => TRUE);
        EXCEPTION
            WHEN OTHERS THEN
                NULL;
        END;
    END LOOP;
END;
/

SELECT job_name, enabled, state
FROM user_scheduler_jobs
WHERE job_name LIKE 'DIAG_T1_CPU_%';

PROMPT
PROMPT T1 CPU stress stopped. Wait for several monitoring cycles for the
PROMPT HIGH_CPU incident to auto-clear if evidence remains healthy.
PROMPT
