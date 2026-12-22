# Roles and permissions

One table decides who may do what inside an organisation: `ROLE_PERMISSIONS` in `backend/app/core/permissions.py`. This page mirrors it. Change both together; `tests/core/test_permissions.py` checks the code against the table below.

## Who has a role in an organisation
- A member has the role on their `memberships` row: `owner`, `admin`, `member`, `committee` or `investor` (investor is PROVISIONAL, see open-questions Q13).
- A consultant has the role `consultant` only while a live `consultant_grants` row exists for them (accepted, not revoked, `expires_at` in the future). A consultant is never a member, and the role is read-only.
- Platform staff (`users.is_platform_admin`) get nothing automatic over client data. They belong to no organisation: the API refuses (403 `platform_admin_has_no_organisation`) when a platform admin creates an organisation, accepts an invitation or accepts consultant access, and `python -m app.platform_admins grant` refuses an account that is a member of an organisation or has live consultant access. Someone who needs both uses two accounts. On the website they land on `/admin` after signing in, are sent there from any organisation's page, and keep only the admin panel and their account.

`current_org` re-checks the membership or grant on every request, so a removed member or an ended grant loses access at once (404 `not_found`).

An archived organisation (archived by platform staff in the admin panel, Phase 8) is view-only: it cannot be chosen as the active organisation, and only `organisation.view`, `team.view`, `assessments.view`, `ideas.view` and `audit.view` still work, so results and the activity log stay readable. `require_permission(...)` enforces this; `require_role(...)` checks the role only, so routes that change data use `require_permission(...)`.

## Matrix (Phases 2 to 7)

| Permission | Code | owner | admin | member | committee | investor | consultant |
|---|---|---|---|---|---|---|---|
| View the organisation | `organisation.view` | yes | yes | yes | yes | yes | yes |
| Edit organisation profile and currency | `organisation.edit` | yes | yes | no | no | no | no |
| Manage members and invitations | `members.manage` | yes | yes | no | no | no | no |
| Change roles | `members.change_role` | yes | yes | no | no | no | no |
| Manage consultant access | `consultants.manage` | yes | yes | no | no | no | no |
| View the team | `team.view` | yes | yes | yes | yes | yes | no |
| View assessments and results | `assessments.view` | yes | yes | yes | yes | yes | yes |
| Answer a readiness assessment | `assessments.answer` | yes | yes | yes | yes | no | no |
| Manage assessments (start, consensus, finalise) | `assessments.manage` | yes | yes | no | no | no | no |
| View ideas and their IQ assessments | `ideas.view` | yes | yes | yes | yes | yes | yes |
| Add an idea (and edit, submit and confirm one's own) | `ideas.create` | yes | yes | yes | yes | no | no |
| Edit, submit, confirm or archive anyone's idea | `ideas.manage` | yes | yes | no | no | no | no |
| Set dimension importance (orders tied priorities only) | `weights.manage` | yes | yes | no | no | no | no |
| Set target scores per dimension | `targets.manage` | yes | yes | no | no | no | no |
| Ask the AI for advice on a result | `advice.request` | yes | yes | yes | yes | no | no |
| Make a PDF report of a result | `reports.request` | yes | yes | yes | yes | no | no |
| View the activity log | `audit.view` | yes | yes | no | no | no | no |

An investor watches: they see assessments, ideas and results but neither answers nor adds ideas. A consultant (Amy) reads assessments, ideas and results only while their grant is live; the service layer additionally limits consultants to assessments that are `final` and to ideas whose latest IQ assessment is confirmed.

Dimension importance (which dimensions matter more) is read by everyone who views the organisation and set by owners and admins. It never changes a score or the IQ; it only orders priorities whose scores tie (Amy Q2, PROVISIONAL Q23).

Targets (the score an organisation wants to reach on a dimension, on either scale) are read by everyone who views results and set by owners and admins. A target changes no score; the gap is the target minus the current score (PROVISIONAL Q8: targets per dimension only).

A PDF report shows what the app shows for one result. Making one needs `reports.request`; downloading one needs only the permission to see its result (`assessments.view` or `ideas.view`), so an investor or a consultant can download every report of a result they may see, but cannot make one (PROVISIONAL, to confirm with Haroon).

The activity log lists the organisation's recorded actions (who, what, when). It is read-only for everyone: no route changes or deletes an event. Owners and admins may view, filter and export it.

The person who added an idea is its owner: they may edit it, send it for scoring and confirm or change the AI's proposed scores (Amy Q1) without `ideas.manage`. Owners and admins may do the same for every idea, and archive ideas.

## Owner rules (service layer, `app/services/members.py`)
- Only an owner may give the owner role (by role change or invitation), change an owner's role, or remove an owner. An admin gets 403 `owner_only`.
- The last owner can be neither demoted nor removed: 409 `last_owner`.
- Every team change (roles, removals, invitations, consultant access) locks the organisation row and re-reads the actor's own role first, so two people acting at once cannot leave the organisation without an owner, and a role removed a moment ago no longer counts.
- Any member who may manage the team may remove themselves, unless they are the last owner. Members without that permission cannot leave on their own yet.

## Errors
- No valid session: 401 `not_authenticated`.
- No active organisation picked: 409 `no_active_organisation`.
- Not a member and no live grant for the active organisation: 404 `not_found` (the organisation's existence is not revealed).
- A role without the permission: 403 `forbidden`.
- An owner-only action by an admin: 403 `owner_only`. Demoting or removing the last owner: 409 `last_owner`.
- A member, invitation or grant id from another organisation: 404 `not_found`.
- An edit in an archived organisation: 403 `organisation_archived`. Choosing an archived organisation as the active one: 409 `organisation_archived`.
- Unsafe method without a matching `X-CSRF-Token` header: 403 `csrf_failed`.

## The admin panel (platform staff, Phase 8)
`/api/v1/admin/*` and the website's `/admin` pages are for `users.is_platform_admin` only; anyone else gets 404 (`platform_admin` in `app/core/deps.py`). They show:
- accounts (name, email, status, organisations and roles), with disable and enable. Disabling ends the account's sessions at once; enabling does not revive them. An admin cannot disable their own account;
- organisations with counts only (members, final readiness results, ideas), with archive and restore. Archiving shows in the organisation's own activity log;
- platform health (database, Redis, worker, email, AI), the method version in use (question set versions, AI models and prompt versions, report template), AI usage and cost, report failures, and a test email to the admin's own address;
- the platform's own trail: events outside any organisation (sign-ins, password resets) and every admin action.

Nothing there returns a client's results, answers, idea text, advice or reports. Every change is an audit event with the admin as actor. Platform staff are made and unmade only on the server: `python -m app.platform_admins grant|revoke <email>` (recorded with no actor), so no admin can make another from the panel.
