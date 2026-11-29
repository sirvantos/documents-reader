-- Feature 12b (branch 014): the check of quote highlighting on the screen is a record of
-- the results table, stage 'highlight' (specs/014-page-view-and-highlight/research.md R-9).
-- Must match docreader.outcomes.EvalStage. Case outcomes (correct, wrong, unlabeled) exist.
ALTER TABLE eval_result DROP CONSTRAINT eval_result_stage_check;
ALTER TABLE eval_result ADD CONSTRAINT eval_result_stage_check CHECK (stage IN (
    'fields', 'rules', 'search_plain', 'search_rerank', 'gold_blind', 'checks', 'highlight'));
