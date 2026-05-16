# notion_sync

A manually started, long-running local Notion sync session.

The architecture is intentionally split into three layers:

```text
Clipboard watcher
  - watches clipboard
  - accepts only valid sync JSON
  - writes queue files to queue/pending
  - never writes Notion

File queue
  - pending
  - processing
  - done
  - error

Queue sync worker
  - scans queue/pending
  - validates local payload
  - checks Notion schema
  - maps fields to Notion properties
  - creates or updates Notion pages
  - is the only path that writes Notion