-- Sprint 4.2: extend pending actions to reschedule and cancellation.
ALTER TABLE pending_actions DROP CONSTRAINT IF EXISTS pending_actions_action_type_check;
ALTER TABLE pending_actions ADD CONSTRAINT pending_actions_action_type_check
    CHECK (action_type IN ('BOOK', 'RESCHEDULE', 'CANCEL'));
