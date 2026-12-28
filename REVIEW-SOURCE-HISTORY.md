# Review source history

Starting when migration `11-review-source-snapshots.sql` and the matching application code are installed, the application saves source versions with each police approval or withdrawal, queue transition, and final coverage decision. Police reviews preserve that report and its linked documents; queue transitions and final decisions preserve all evidence and documents on the claim. The snapshots contain the document bytes and evidence fields available at the action time. They do not prove which items the reviewer read or that any account is true. They do not preserve an entire policy or claim record.

The reviewer must give a reason for a police approval, police withdrawal, request for information, and final decision. A note when moving a claim back to review is optional. Existing review and decision reasons remain in their original records. Each new history item links to its saved source versions; old items remain visible but cannot be backfilled reliably and are labelled as having no saved versions.

Snapshots are saved in the same transaction as the action; an error rolls back both. Access to their pages and files uses the application's existing sign-in and claim access behavior. Copies of document bytes are saved per action, so database storage and backups will grow as reviews occur.

Apply the migration to existing databases before deploying the updated application. Docker initialization scripts only run automatically for a fresh database. Never recreate a database volume just to apply this migration.
