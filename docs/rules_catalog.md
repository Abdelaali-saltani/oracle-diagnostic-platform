# Oracle Diagnostic Platform — Diagnostic Rules Catalogue

This catalogue documents the five deterministic Oracle diagnostic rules implemented by the Oracle Diagnostic Platform. It follows the structure of the Project 21 engineering handbook and is intended to be used as the reference for implementation, testing, review and defence.

> Evaluation note: every boundary, positive and negative outcome listed in this document is an **expected outcome**. It is not a measured result. Actual observations must be recorded separately in `docs/test_reports/` with timestamps and evidence.

---

## 1. General Rules

The platform applies the following principles to every diagnostic rule:

- The platform is a deterministic rule-based diagnostic system. The same metric input always produces the same diagnostic result.
- The platform does not use machine learning and does not depend on an external artificial-intelligence service.
- A rule evaluates only when all of its required metrics have status `OK`.
- A metric with status `UNAVAILABLE` causes the rule to be skipped. The condition is not treated as healthy.
- A metric with status `FAILED` causes the rule to be skipped and the collection error to be reported.
- A valid numeric zero is different from missing data. A measured zero is a real observation; missing data is not.
- A valid empty list means the collection succeeded and found no matching objects. An empty list is a valid measurement.
- Missing or failed metrics must never be treated as a healthy measurement, and they must never cause an incident to be auto-resolved.
- Every `DiagnosticResult` must have `automatic_execution` set to `false`.
- Corrective recommendations require human approval. The severity and evidence of a finding do not authorise automatic correction.
- Approval records a human decision but never executes corrective Oracle SQL. The platform never sends destructive or corrective statements to the database.

For each of the five rules, the following sections are provided: rule ID, incident type, purpose, business relevance, required metric, Oracle source views, important input fields, detection condition, warning threshold, critical threshold, insufficient-data behavior, evidence included in the finding, stable fingerprint, probable causes, investigative recommendations, corrective recommendations, possible false positives, limitations, boundary unit tests, positive test, negative test, simulation files, cleanup procedure and expected result.

---

## R1 — HIGH CPU

**Rule ID**

R1

**Incident type**

HIGH_CPU

**Purpose**

Detect sustained high Oracle instance CPU usage rather than a single short CPU spike.

**Business relevance**

Sustained high CPU can increase query response time, delay transactions, slow batch jobs, and reduce database availability.

**Required metric**

`cpu.instance_usage_pct`

**Expected metric value**

A chronological list of Oracle instance CPU percentage samples.

**Supporting metrics**

These metrics enrich R1 evidence only. Missing or failed supporting metrics do not skip the rule, change its severity, or fabricate a value.

- `cpu.host_utilization_pct` from `V$SYSMETRIC` metric `Host CPU Utilization (%)`
- `query.top_sql_cpu` from `V$SQL` for the top SQL IDs by CPU in the recent window
- `sessions.counts` from `V$SESSION` for the active-session count
- `cpu_count` metadata on `cpu.instance_usage_pct`, sourced from `V$PARAMETER` with `V$OSSTAT` fallback

**Oracle source views**

- `V$SYSMETRIC`
- `V$SYSMETRIC_HISTORY`
- `V$CON_SYSMETRIC_HISTORY` when appropriate inside a PDB
- `V$PARAMETER` for `CPU_COUNT` when required
- `V$SQL` for supporting SQL evidence
- `V$SESSION` for supporting active-session evidence

**Important input fields**

- CPU sample value
- Sample timestamp
- Metric status
- Database or instance identifier

**Detection condition**

The last configured number of consecutive CPU samples must all be greater than or equal to a threshold.

Default sustained sample count: **3 consecutive samples**.

**Warning threshold**

All 3 consecutive samples are greater than or equal to 80 percent.

**Critical threshold**

All 3 consecutive samples are greater than or equal to 90 percent.

**Insufficient-data behavior**

- Fewer than 3 valid samples means the rule is skipped.
- An `UNAVAILABLE` metric means the rule is skipped.
- A `FAILED` metric means the rule is skipped and the collection error is reported.
- Insufficient data must not be interpreted as healthy CPU.

**Evidence**

- Consecutive CPU samples
- Sample timestamps
- Sample count
- Warning threshold
- Critical threshold
- Highest sample
- Latest sample
- CPU count when available
- Host CPU percentage when available
- Active session count when available
- Top three SQL statements by CPU when available
- Source views
- Instance identifier

**Fingerprint**

`HIGH_CPU:ORCL`

**Probable causes**

- Expensive SQL statements
- Excessive concurrent workload
- Inefficient execution plans
- Missing or ineffective indexes
- PL/SQL calculation loops
- Multiple batch jobs running simultaneously
- High parsing or compilation workload

**Investigative recommendations**

- Review SQL statements ordered by CPU usage.
- Review active Oracle sessions.
- Review execution plans for expensive SQL.
- Compare Oracle CPU usage with host CPU usage.
- Check whether batch jobs or maintenance tasks are running.
- Review recent application deployments or workload changes.

**Corrective recommendations**

- Tune the identified SQL statements.
- Review indexes and optimizer statistics.
- Reduce unnecessary concurrency.
- Reschedule heavy workloads.
- Correct inefficient PL/SQL logic.

Corrective recommendations require human approval and are never executed automatically.

**Possible false positives**

- Planned batch processing
- Statistics collection
- Database maintenance
- A temporarily high but expected workload
- Incorrect metric units
- Samples not collected in chronological order

**Limitations**

- Three samples may represent different real durations depending on the collection interval.
- CPU percentage alone does not identify the responsible SQL statement.
- PDB-level metric availability may differ between Oracle installations.

**Boundary unit tests**

- `[79.9, 79.9, 79.9]` → no finding
- `[80.0, 80.0, 80.0]` → WARNING
- `[80.1, 80.1, 80.1]` → WARNING
- `[89.9, 89.9, 89.9]` → WARNING
- `[90.0, 90.0, 90.0]` → CRITICAL
- `[90.1, 90.1, 90.1]` → CRITICAL
- `[95.0, 70.0, 95.0]` → no sustained finding
- `[90.0, 90.0]` → insufficient data
- `[]` with status `OK` → insufficient data
- Metric status `UNAVAILABLE` → skipped
- Metric status `FAILED` → skipped

**Positive test**

Run a controlled, time-bounded CPU workload long enough to produce at least 3 collection samples above the warning threshold.

**Negative test**

Run the platform under normal database workload and confirm that no HIGH_CPU finding is produced.

**Simulation files**

- `sql/simulate_incidents/t1_high_cpu_start.sql`
- `sql/simulate_incidents/t1_high_cpu_stop.sql`

**Cleanup procedure**

The T1 anonymous PL/SQL block stops automatically and creates no permanent database objects.

**Expected result**

A WARNING or CRITICAL HIGH_CPU finding is produced only when the required number of consecutive samples satisfies the threshold.

---

## R2 — TABLESPACE NEAR CAPACITY

**Rule ID**

R2

**Incident type**

TABLESPACE_NEAR_CAPACITY

**Purpose**

Detect permanent Oracle tablespaces approaching their maximum configured capacity.

**Business relevance**

A full tablespace can prevent inserts, updates, object creation, index growth, and other database operations.

**Required metric**

`storage.tablespaces`

**Expected metric value**

A list of tablespaces with allocation and capacity information.

**Oracle source views**

- `DBA_TABLESPACE_USAGE_METRICS`
- `DBA_TABLESPACES`
- `DBA_DATA_FILES`
- `DBA_FREE_SPACE`

**Important input fields**

- Tablespace name
- Contents type
- Allocated bytes
- Maximum bytes
- Used bytes
- Free bytes
- Used percentage
- Autoextend information

**Detection condition**

Evaluate each permanent tablespace using maximum-capacity-aware usage.

Exclude:

- TEMPORARY tablespaces
- UNDO tablespaces

**Warning threshold**

`used_pct` greater than or equal to 80 percent.

**Critical threshold**

`used_pct` greater than or equal to 90 percent.

**Insufficient-data behavior**

- Missing capacity values cause that tablespace evaluation to be skipped.
- An `UNAVAILABLE` storage metric causes the rule to be skipped.
- A `FAILED` storage metric causes the rule to be skipped and the error to be reported.
- An empty list with status `OK` means no tablespaces were returned and must be recorded as a valid empty result.

**Evidence**

- Tablespace name
- Tablespace contents type
- Used percentage
- Used bytes
- Allocated bytes
- Maximum bytes
- Free bytes
- Warning threshold
- Critical threshold
- Autoextend information

**Fingerprint**

`TABLESPACE_NEAR_CAPACITY:<TABLESPACE_NAME>`

Example: `TABLESPACE_NEAR_CAPACITY:DIAG_TS`

**Probable causes**

- Rapid data growth
- Maximum datafile size reached
- Autoextend disabled
- Autoextend maximum reached
- Large test objects
- Data retention problems
- Unexpected index or segment growth

**Investigative recommendations**

- Review the largest segments.
- Check datafile sizes.
- Check autoextend settings and maximum file sizes.
- Review recent tablespace growth.
- Identify unexpected data growth.
- Verify that the percentage uses maximum capacity correctly.

**Corrective recommendations**

- Add or resize a datafile after review.
- Configure appropriate autoextend limits.
- Archive approved historical data.
- Remove unnecessary test data.
- Review retention and growth policies.

Corrective recommendations require human approval and are never executed automatically.

**Possible false positives**

- Intentionally small test tablespace
- Incorrect block-to-byte conversion
- Metric collected during simulation cleanup
- Maximum capacity incorrectly calculated
- Temporary or undo tablespace accidentally included

**Limitations**

- `DBA_TABLESPACE_USAGE_METRICS` values may be block-based.
- Autoextend maximum values must be interpreted correctly.
- Growth trends require historical measurements that may not yet exist.

**Boundary unit tests**

- 79.9 percent → no finding
- 80.0 percent → WARNING
- 80.1 percent → WARNING
- 89.9 percent → WARNING
- 90.0 percent → CRITICAL
- 90.1 percent → CRITICAL
- TEMPORARY tablespace → excluded
- UNDO tablespace → excluded
- Empty valid list → no finding
- Missing maximum bytes → skipped for that tablespace
- `UNAVAILABLE` metric → skipped
- `FAILED` metric → skipped

**Positive test**

Create a controlled test tablespace and fill it beyond the configured threshold.

**Negative test**

Use a permanent tablespace below 80 percent and confirm that no finding is produced.

**Simulation files**

- `sql/simulate_incidents/t2_tablespace_setup.sql`
- `sql/simulate_incidents/t2_tablespace_fill.sql`
- `sql/simulate_incidents/t2_tablespace_cleanup.sql`

**Cleanup procedure**

Remove the test table and test tablespace using the dedicated cleanup script after confirming that no session is using the objects.

**Expected result**

One TABLESPACE_NEAR_CAPACITY finding is produced for every permanent tablespace at or above the warning threshold.

---

## R3 — INVALID OBJECTS

**Rule ID**

R3

**Incident type**

INVALID_OBJECTS

**Purpose**

Detect invalid non-Oracle database objects and distinguish temporary invalidation from real compilation errors.

**Business relevance**

Invalid procedures, functions, packages, views, or triggers may cause application failures and failed deployments.

**Required metric**

`objects.invalid`

**Expected metric value**

A list of invalid objects with available compilation errors.

**Oracle source views**

- `DBA_OBJECTS`
- `DBA_ERRORS`

**Important input fields**

- Owner
- Object name
- Object type
- Object status
- Created time
- Last DDL time
- Compilation error line
- Compilation error position
- Compilation error text

**Detection condition**

- Exclude Oracle-maintained schemas.
- Group invalid objects by owner.
- Apply the configured grace period.
- Separate invalid objects without compilation errors from objects with compilation errors.

Default grace period: **2 minutes**.

Information severity: invalid objects exist after the grace period but no compilation error is available.

**Warning threshold**

At least one invalid object has compilation errors after the grace period.

**Critical threshold**

At least 10 invalid objects have compilation errors.

**Insufficient-data behavior**

- An unavailable invalid-object metric causes the rule to be skipped.
- A failed invalid-object metric causes the rule to be skipped and the error to be reported.
- If the required compilation-error metric is unavailable, the rule must not incorrectly claim that no compilation errors exist.
- An empty list with status `OK` means no invalid application objects were found.

**Evidence**

- Owner
- Invalid object count
- Object names
- Object types
- Object status
- Last DDL times
- Compilation errors
- Grace period
- Warning and critical conditions

**Fingerprint**

`INVALID_OBJECTS:<OWNER>`

Example: `INVALID_OBJECTS:DIAG_TEST`

**Probable causes**

- Compilation syntax error
- Missing dependency
- Changed package specification
- Dropped or renamed object
- Invalid referenced column
- Failed application deployment
- Invalid synonym or view dependency

**Investigative recommendations**

- Review `DBA_ERRORS`.
- Review dependent objects.
- Check recent deployments.
- Verify referenced tables, columns, views, functions, and packages.
- Compare object source code with the last known working version.

**Corrective recommendations**

- Correct the source code.
- Restore missing dependencies.
- Recompile the object after review.
- Roll back a faulty deployment when appropriate.

Corrective recommendations require human approval and are never executed automatically.

**Possible false positives**

- Object temporarily invalid during deployment
- Dependency invalidation without a source-code error
- Object currently being recompiled
- Invalid Oracle-maintained object not correctly excluded

**Limitations**

- An invalid status does not always mean the application is currently failing.
- Compilation errors may be unavailable because of insufficient privileges.
- Dependency chains may require additional investigation.

**Boundary unit tests**

- Empty list with status `OK` → no finding
- Object inside 2-minute grace period → no finding
- Object without compilation errors after grace period → INFO
- One object with compilation errors → WARNING
- Nine objects with compilation errors → WARNING
- Ten objects with compilation errors → CRITICAL
- Objects grouped by owner
- Oracle-maintained schema excluded
- `UNAVAILABLE` metric → skipped
- `FAILED` metric → skipped

**Positive test**

Create an intentionally invalid procedure in the DIAG_TEST schema and wait until the grace period expires.

**Negative test**

Verify that a valid procedure produces no INVALID_OBJECTS finding.

**Simulation files**

- `sql/simulate_incidents/t3_invalid_object_create.sql`
- `sql/simulate_incidents/t3_invalid_object_cleanup.sql`

**Cleanup procedure**

Drop the intentionally invalid procedure and verify that it no longer exists.

**Expected result**

The platform produces an owner-specific INVALID_OBJECTS finding with the compilation error included as evidence.

---

## R4 — BLOCKING SESSIONS

**Rule ID**

R4

**Incident type**

BLOCKING_SESSIONS

**Purpose**

Detect sessions holding locks that block other Oracle sessions and identify the root blocker.

**Business relevance**

Blocking sessions can delay transactions, cause application timeouts, increase response times, and affect multiple users.

**Required metric**

`sessions.blocking`

**Expected metric value**

Blocking relationships between blocker and waiting sessions.

**Oracle source views**

- `V$SESSION`
- `V$LOCK` when additional lock information is required
- `V$SQL` for supporting SQL evidence

**Important input fields**

- Blocking SID
- Blocking SERIAL#
- Blocking username
- Waiting SID
- Waiting SERIAL#
- Waiting username
- Wait event
- Wait duration
- SQL_ID
- Blocking relationship

**Detection condition**

- Build the blocking relationship graph.
- Identify the root blocker.
- Count blocked victim sessions.
- Calculate maximum wait duration.

**Warning threshold**

Maximum wait duration greater than or equal to 30 seconds.

**Critical threshold**

- Maximum wait duration greater than or equal to 120 seconds
- Or at least 3 blocked victim sessions

**Root-blocker rule**

For a chain where Session A blocks Session B and Session B blocks Session C, the root blocker is Session A.

**Insufficient-data behavior**

- Missing session identifiers cause the malformed relationship to be excluded or reported.
- An `UNAVAILABLE` blocking metric causes the rule to be skipped.
- A `FAILED` blocking metric causes the rule to be skipped and the error to be reported.
- An empty list with status `OK` means no blocking sessions were detected.

**Evidence**

- Root blocker SID
- Root blocker SERIAL#
- Root blocker username
- Waiting session identifiers
- Wait events
- Wait durations
- SQL_ID values
- Victim count
- Warning and critical thresholds
- Blocking chain

**Fingerprint**

`BLOCKING_SESSIONS:<ROOT_SID>:<SERIAL_NUMBER>`

**Probable causes**

- Uncommitted transaction
- Long-running transaction
- Application session left open
- Conflicting updates
- Missing transaction handling
- Manual SQL session holding a lock

**Investigative recommendations**

- Review the root blocker transaction.
- Review blocker SQL.
- Identify the application or user responsible.
- Check the transaction start time.
- Review business impact.
- Contact the responsible application owner before corrective action.

**Corrective recommendations**

- Commit or roll back the blocking transaction.
- Correct application transaction handling.
- Terminate a blocker only through an authorized manual procedure.

Corrective recommendations require human approval and are never executed automatically.

**Possible false positives**

- Expected short transaction lock
- Test simulation
- Wait already ended before confirmation
- Incorrect root-blocker graph calculation
- Duplicate blocking relationships

**Limitations**

- The platform does not automatically terminate blockers.
- Session identifiers may be reused after a session disconnects.
- Complex distributed transactions may need additional analysis.

**Boundary unit tests**

- Empty valid list → no finding
- 29 seconds → no finding
- 30 seconds → WARNING
- 119 seconds → WARNING
- 120 seconds → CRITICAL
- Three blocked sessions → CRITICAL
- A blocks B and B blocks C → root blocker A
- Missing root session data → controlled error or skipped relationship
- `UNAVAILABLE` metric → skipped
- `FAILED` metric → skipped

**Positive test**

Use two separate Oracle sessions. Session 1 updates a row without committing. Session 2 attempts to update the same row and waits.

**Negative test**

Commit or roll back the first session and verify that no blocking finding remains after subsequent successful evaluations.

**Simulation files**

- `sql/simulate_incidents/t4_blocking_session1.sql`
- `sql/simulate_incidents/t4_blocking_session2.sql`
- `sql/simulate_incidents/t4_blocking_cleanup.sql`

**Cleanup procedure**

Cancel or release the waiting statement, issue `ROLLBACK` in both sessions, and remove the test table when appropriate.

**Expected result**

The platform produces one BLOCKING_SESSIONS finding for the root blocker with all blocked victims included as evidence.

---

## R5 — LONG-RUNNING QUERY

**Rule ID**

R5

**Incident type**

LONG_RUNNING_QUERY

**Purpose**

Detect active SQL executions exceeding the configured duration.

**Business relevance**

Long-running SQL can consume CPU, I/O, memory, temporary space, and database capacity, and it may delay other workloads.

**Required metric**

`query.long_running`

**Expected metric value**

A list of active SQL executions.

**Oracle source views**

- `V$SESSION`
- `V$SQL`

**Important input fields**

- SID
- SERIAL#
- Username
- SQL_ID
- SQL execution start time
- Execution seconds
- Session status
- Wait event
- SQL text preview

**Detection condition**

Evaluate active SQL executions using execution duration calculated from `SQL_EXEC_START`.

Duration rule: use the difference between the current Oracle time and `SQL_EXEC_START`. Do not use `LAST_CALL_ET` alone as SQL execution duration.

**Warning threshold**

`exec_seconds` greater than or equal to 300 seconds.

**Critical threshold**

`exec_seconds` greater than or equal to 900 seconds.

**Insufficient-data behavior**

- Missing `SQL_EXEC_START` means the row cannot be classified as a current long-running execution.
- An `UNAVAILABLE` query metric causes the rule to be skipped.
- A `FAILED` query metric causes the rule to be skipped and the error to be reported.
- An empty list with status `OK` means no active long-running SQL was found.

**Evidence**

- SID
- SERIAL#
- Username
- SQL_ID
- SQL execution start time
- Execution seconds
- Session status
- Wait event
- SQL text preview
- Warning threshold
- Critical threshold

**Fingerprint**

`LONG_RUNNING_QUERY:<SID>:<SERIAL_NUMBER>:<SQL_ID>:<SQL_EXEC_START>`

**Probable causes**

- Inefficient execution plan
- Full table scan
- Missing index
- Stale optimizer statistics
- Large data volume
- Blocking or resource wait
- Expensive aggregation or join
- Unexpected application workload

**Investigative recommendations**

- Review the execution plan.
- Review session waits.
- Review table and index statistics.
- Review index usage.
- Compare estimated and actual row counts.
- Confirm whether the query is an approved batch operation.

**Corrective recommendations**

- Tune the SQL statement.
- Update optimizer statistics after review.
- Add or modify an index after testing.
- Reschedule an approved batch query.
- Cancel a query only through authorized manual action.

Corrective recommendations require human approval and are never executed automatically.

**Possible false positives**

- Planned reporting query
- Approved batch query
- Maintenance statement
- Incorrect use of `LAST_CALL_ET`
- SQL execution that completed between collection and review

**Limitations**

- `SQL_ID` may represent multiple child cursors.
- SQL text may be truncated.
- Execution time alone does not prove that the SQL is inefficient.

**Boundary unit tests**

- 299 seconds → no finding
- 300 seconds → WARNING
- 301 seconds → WARNING
- 899 seconds → WARNING
- 900 seconds → CRITICAL
- 901 seconds → CRITICAL
- Missing `SQL_EXEC_START` → no finding from that row
- Large `LAST_CALL_ET` with no current execution → no finding
- Empty valid list → no finding
- Monitoring account query excluded
- `UNAVAILABLE` metric → skipped
- `FAILED` metric → skipped

**Positive test**

Run a safe, time-bounded active SQL operation that remains visible through `SQL_EXEC_START` beyond the configured threshold.

**Negative test**

Use an idle session with a large `LAST_CALL_ET` value and verify that no LONG_RUNNING_QUERY finding is produced.

**Simulation file**

- `sql/simulate_incidents/t5_long_query.sql`

**Cleanup procedure**

Allow the time-bounded query to finish or cancel it manually through the approved database tool.

**Expected result**

The platform produces a LONG_RUNNING_QUERY finding for every qualifying active SQL execution and includes SQL execution evidence.

---

## Final Catalogue Summary

| Rule | Incident type | Required metric | Warning | Critical | Fingerprint |
| --- | --- | --- | --- | --- | --- |
| R1 | HIGH_CPU | `cpu.instance_usage_pct` | 3 samples at or above 80% | 3 samples at or above 90% | `HIGH_CPU:ORCL` |
| R2 | TABLESPACE_NEAR_CAPACITY | `storage.tablespaces` | `used_pct` at or above 80% | `used_pct` at or above 90% | `TABLESPACE_NEAR_CAPACITY:<TABLESPACE_NAME>` |
| R3 | INVALID_OBJECTS | `objects.invalid` | At least one object with compilation errors | At least 10 objects with compilation errors | `INVALID_OBJECTS:<OWNER>` |
| R4 | BLOCKING_SESSIONS | `sessions.blocking` | Wait at or above 30 seconds | Wait at or above 120 seconds or at least 3 victims | `BLOCKING_SESSIONS:<ROOT_SID>:<SERIAL_NUMBER>` |
| R5 | LONG_RUNNING_QUERY | `query.long_running` | `exec_seconds` at or above 300 | `exec_seconds` at or above 900 | `LONG_RUNNING_QUERY:<SID>:<SERIAL_NUMBER>:<SQL_ID>:<SQL_EXEC_START>` |
