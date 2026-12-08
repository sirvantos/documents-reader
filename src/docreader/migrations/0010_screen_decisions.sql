-- Feature 12e (branch 018): analyst decisions taken on the screen and the SC-004 record
-- (specs/018-review-on-screen/research.md R-7, R-9; data-model.md).
--
-- A decision taken on the screen has no answers file: its answers_sha256 is NULL. A
-- non-null value is still the SHA-256 of the answers file it came from (the CHECK of 0008
-- holds for non-null values).
ALTER TABLE field_decision ALTER COLUMN answers_sha256 DROP NOT NULL;

-- The time of reviewing values on the screen and on the queue page (SC-004) is a record of
-- the results table, stage 'review_time'. Must match docreader.outcomes.EvalStage.
ALTER TABLE eval_result DROP CONSTRAINT eval_result_stage_check;
ALTER TABLE eval_result ADD CONSTRAINT eval_result_stage_check CHECK (stage IN (
    'fields', 'rules', 'search_plain', 'search_rerank', 'gold_blind', 'checks', 'highlight',
    'review_time'));
