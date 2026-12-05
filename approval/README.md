# CartGuard buyer-intent review and Oasis handoff

`routes.router` preserves the shared pending/review contract and adds context
metadata plus `POST /api/approvals/{action_id}/oasis`.

Set `OASIS_API_KEY` on the backend. The adapter discovers the workspace, creates a
dedicated buyer-intent review teammate and private room, and posts each held checkout
once. Existing resources can be selected with `OASIS_ORG_ID`, `OASIS_AGENT_ID`,
and `OASIS_ROOM_ID`. `DASHBOARD_PUBLIC_URL` supplies the exact human review link.
See `frontend/README.md` for operation, environment variables and limitations.

Oasis delivery never authorizes capture. The human confirms buyer intent at the dashboard review link;
the shared policy gate rechecks every approved purchase before capture. When Oasis is unreachable,
the local human buttons remain available and auditable. The shared endpoint is
deliberately unauthenticated for synthetic demo data only.
