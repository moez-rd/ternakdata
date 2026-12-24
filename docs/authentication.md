# Authentication & Users

Ternakdata delegates human logins to any standards-compliant **OpenID Connect (OIDC)
identity provider** (Keycloak, Microsoft Entra ID, Google, Okta, Auth0, …). The identity
provider (IdP) proves *who* someone is; Ternakdata decides *whether* they may enter and
*what* they may access. No IdP token is accepted outside the login: a person's AI agent
signs in through Ternakdata ([AI agents](#ai-agents)), and Ternakdata issues machine
identities itself ([Machine identities](#machine-identities)).

Without `OIDC_ISSUER` configured, authentication is off and unauthenticated requests act
as the local platform admin (for local development). Service account tokens (`tdk_…`)
still enforce their account's exact permissions even when OIDC is off.

![Who trusts whom](./images/identity.svg)

## Registration and admission

Logging in at the IdP is not sufficient on its own—only **registered users** are admitted:

1. **First platform admin (`PLATFORM_ADMINS`)**: List one or more email addresses in
   `PLATFORM_ADMINS` in `.env`. When a user logs in and the IdP marks their
   email as verified (`email_verified: true`), Ternakdata registers them automatically as
   a platform admin.
2. **Inviting people**: Platform admins register people on the **Users** page (optionally
   granting platform admin), and project owners register people simply by adding their
   email on a project's **Members** page or a collection's **Consumers** list.
3. **Subject binding**: On a registered person's first login with a verified matching
   email, their account is permanently bound to their IdP `(issuer, sub)` pair. Anyone not
   registered lands on the console's sign-in page with a "not registered" message, logged
   out at the IdP so they can pick another account.
4. **Revoking access**: Removing a user on **Users** terminates their active console
   sessions immediately.

## Setting up an identity provider

The IdP needs one **confidential client** for the control plane (`OIDC_CLIENT_ID` /
`OIDC_CLIENT_SECRET`), and nothing for Lakekeeper, Spark or the runners:

| Setting | Value |
|---|---|
| Discovery | `<OIDC_ISSUER>/.well-known/openid-configuration` |
| Flow | Authorization Code with PKCE (`S256`) |
| Redirect URI | `https://<your-host>/auth/callback` (locally `http://localhost:8000/auth/callback` or `http://127.0.0.1:8000/auth/callback`) |
| Post-logout redirect URI | `https://<your-host>/console/login` (the sign-in page), if the IdP has an `end_session_endpoint`. Without one, logging out ends only the Ternakdata session |
| Groups claim (`OIDC_GROUPS_CLAIM`) | Optional, `groups` by default. Shown on the user, not used for access |

The login asks the IdP to let the person pick an account (`prompt=select_account`).

### Google

| Variable | Value |
|---|---|
| `OIDC_ISSUER` | `https://accounts.google.com` |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | An OAuth client of type *Web application* (Google Cloud console → APIs & Services → Credentials), with the redirect URI above |
| `PLATFORM_ADMINS` | Your Google email |

Google sends no groups claim and has no `end_session_endpoint`: logging out ends the
Ternakdata session, and the next login offers the Google account picker.

### Internal IdP URL

When browsers reach the IdP at a `127.0.0.1` URL that the control plane container cannot,
set `OIDC_INTERNAL_URL` to the address it reaches inside compose (for example
`http://keycloak:8080/realms/ternakdata`). Discovery, JWKS and token calls use it; browser
redirects and the tokens' `iss` stay on `OIDC_ISSUER`.

## AI agents

The control plane is the OAuth authorization server of its MCP server. A person's agent
signs in through the control plane's own login, the person consents in the console, and
the agent gets Ternakdata's opaque tokens: the IdP knows nothing of it. The flow, clients
and tokens are in [AI Agents & MCP](./agents-and-mcp.md#signing-an-agent-in).

## Machine identities

The control plane is an OIDC **issuer** of its own, at `ISSUER_URL`
(`http://control-plane:8000` in compose):

| Endpoint | Serves |
|---|---|
| `/.well-known/openid-configuration` | Discovery |
| `/.well-known/jwks.json` | The public keys tokens are signed with |
| `/oauth/token` | Renews a run token (RFC 8693 token exchange). Also issues [agents' tokens](./agents-and-mcp.md#tokens) |

- Lakekeeper trusts this issuer only (`LAKEKEEPER__OPENID_PROVIDER_URI`, audience
  `lakekeeper`), with authentication always on. It starts once the control plane is
  healthy, and the control plane bootstraps it, becoming its operator (every right).
- Tokens are JWTs signed with RSA keys kept in PostgreSQL, sealed with
  `SECRETS_ENCRYPTION_KEY`. A new key is published an hour before it signs and replaces
  the old one every 7 days; the old one stays published until its tokens expire.
- Each token names a subject, which Lakekeeper's audit log shows
  ([Catalog grants](#catalog-grants)). Subjects hold full ids, so names can change.
- A **run token** is a run's token. Its subject is the run's
  [run-as account](./jobs-and-runs.md#run-as-account), whose
  [grants](./projects-and-catalogs.md#grants) decide what it reads and writes. It lasts
  `RUN_TOKEN_LIFETIME` (10 minutes) and names its run (`run_id`). The runner, or Spark for
  it, renews it at `/oauth/token` while the run is running; once the run ends or is
  cancelled, or the account is disabled, renewal is refused. See
  [Jobs & Runs](./jobs-and-runs.md#run-tokens).
- A **query token** is a query session's token, to read only. Its subject is who runs the
  query: the person or service account that asks, or a query endpoint's
  [run-as account](./data-sharing.md#run-as-account), whoever calls it. Their grants decide
  what it reads. It outlasts one query (`QUERY_TIMEOUT`) and is never renewed.
- The same tokens get S3 requests for the files of volumes signed, at `/volume-signer`, on
  the same terms ([Volumes](./volumes.md#from-runs)). A disabled service account's tokens
  are refused there at once; Lakekeeper accepts them until they expire.
- No IdP secret leaves the control plane: a run spec holds the run token only.

## Catalog grants

Lakekeeper checks every request against grants kept in OpenFGA
(`LAKEKEEPER__AUTHZ_BACKEND=openfga`). The control plane writes them, from the members and
[grants](./projects-and-catalogs.md#grants) in PostgreSQL. Groups have theirs
through Lakekeeper roles, two in each project and two for each
[group](./projects-and-catalogs.md#groups):

| Role | Its members | Lakekeeper assignment |
|---|---|---|
| `all-people:read` | Every person in the project | `select` on each object All people have a grant on |
| `group:<group id>:read` | The `:read` and `:write` subjects of the group's members | `select` on each object the group has a grant on, `read` or `write` |
| `group:<group id>:write` | The `:write` subjects of its service accounts | With `write`: also `write` and `modify`, and but for a table `create` |
| `owners:read` | The project's owners, all platform admins, and the local user while there is no login | `select` on the warehouse of every catalog |

A person or service account given access itself has it directly. An object is a catalog's
warehouse, a namespace, a table or a view; an assignment also holds for all in it. The subjects:

| Subject | Lakekeeper assignments | Used by |
|---|---|---|
| `project:<project id>:user:<user id>:read` | `select` on each object they have a grant on, `read` or `write`, besides the roles | A person's queries: SQL editor, MCP |
| `project:<project id>:user:local:read` | None, only the owners' role | Everyone's queries while there is no login |
| `project:<project id>:sa:<user id>:read` | `select` on each object it has a grant on, `read` or `write` | A service account's queries, and calls of the query endpoints that run as it |
| `project:<project id>:sa:<user id>:write` | With `read`: `select`. With `write`: also `write` and `modify`, to commit and drop, and but for a table `create`, to create and rename in it | Runs that run as the service account |
| `user:<id>` | `operator` on the server | A platform admin, while the role lasts |
| `ternakdata` | `operator` on the server | The control plane: warehouses, grants, browsing catalogs |

- A token reaches only the objects granted to its subject, and sees the names of the namespace
  and catalog they are in. Another object is a 404, a write with a query token a 403.
- A change of people, groups, owners, platform admins or grants reaches Lakekeeper in the same
  request, and works at once, also for tokens issued before. It is saved first, with a row in
  `access_changes` that goes once it is applied. If Lakekeeper refuses or is unreachable, the
  control plane tries again, at most 5 seconds apart, and brings Lakekeeper in line with
  PostgreSQL as it is then. See
  [While Lakekeeper is down](./projects-and-catalogs.md#while-lakekeeper-is-down).
- Until then, whoever loses access by it gets no new query or run token, and none is renewed
  (`grants/losses.py`). One issued before works until it expires.
- Every catalog has Lakekeeper's **managed access** on before it counts as active. Whoever
  creates a table, view or namespace owns it in Lakekeeper, but cannot give others access
  to it.
- An owner in Lakekeeper reaches what they own without a grant. So after each run the control
  plane takes ownership away from what is new in the catalogs the run may have changed
  (`grants/after_runs.py`). It lists their objects with ids, and reads the assignments only of
  those not checked before (`checked_objects`) or that have another name now. It does ten at a
  time, each ten under a lock of their own: a change of access gets its turn between them, and a
  check that stops goes on with the rest next time.
- What a run that still goes on created is still owned. So when `write` is taken away or lowered
  to `read`, or a service account leaves a group that has it, the control plane deletes the Lakekeeper user of the `:write` subject,
  which removes all it owns, and makes it again with what its other grants and groups give. A run of the
  same service account that uses something else at that moment may be refused once.
- When a person leaves a project or is removed from Ternakdata, a service account is deleted,
  or a platform admin loses that role, the control plane deletes their Lakekeeper users: all
  they were given, their roles and what they own go with those. Other projects have users of
  their own. Deleting a project deletes all of its users.
- An assignment is on an object, a grant on a [name](./projects-and-catalogs.md#grants-go-by-name).
  The control plane looks up what has the name when it applies the grant.
- Deleting a catalog deletes its warehouse, and all grants on it.
- `PLATFORM_ADMINS` promotes at login, also while Lakekeeper is not up yet.
- At every start and every hour the control plane checks everything
  ([The full check](#the-full-check)).
- Each change of a grant or a group is logged with who did it.

### The full check

Finds what was changed in Lakekeeper itself, and makes it match PostgreSQL again
(`grants/full_check.py`). It compares:

| Where | What stays |
|---|---|
| Server | `operator` for the control plane and platform admins |
| Project | The control plane's rights, and the roles above with their members. Other roles are deleted, and nobody else owns a role |
| Catalog | Managed access |
| Catalog, namespace, table, view | The control plane's rights, and what the grants give. Nobody else owns anything |
| Users | Who has or may have access. Others are deleted |

- Each repair is a warning in the control plane's log, with its object and subject. The last
  line says how long the check took, and how many objects it read:

  ```text
  Access repaired on catalog 01a2…, ops.orders: took select from project:01a2…:user:01a2…:read
  Access checked in 12.4 s: 3 project(s), 214 object(s) read, 1 repair(s)
  ```

- It checks ten objects at a time, and then rests three times as long as those took, so that
  queries hardly notice it. 5,000 tables take about 5 minutes. A change of access waits for
  twenty objects at most: once to be saved, and once to be applied.
- An object that Lakekeeper refuses is a warning too, and does not hold up the others.
- If Lakekeeper is unreachable the check ends. It starts again after 2 seconds, as it does after
  a refused object, then after twice as long each time, up to 5 minutes.
- With several control planes, one checks at a time.

## Debugging Lakekeeper

People reach data through Ternakdata. To look at Lakekeeper itself, a platform admin
asks for a token: it lasts 15 minutes, is not renewable, and is logged with its subject.
Lakekeeper's port is on `127.0.0.1` only, its Swagger UI is off, and its web UI cannot
log in (the issuer has no login).

```sh
# Logged in to the console as a platform admin: its ternakdata_session cookie. A POST with
# a cookie must name the console's origin.
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/catalog-server/tokens \
  -H "Cookie: ternakdata_session=$SESSION" -H "Origin: http://localhost:8000" \
  | jq -r .access_token)
LK=http://127.0.0.1:8181

H="Authorization: Bearer $TOKEN"

curl -s -H "$H" $LK/management/v1/whoami
curl -s -H "$H" $LK/management/v1/project-list
curl -s -H "$H" -H "x-project-id: <project-id>" $LK/management/v1/warehouse
curl -s -H "$H" $LK/management/v1/permissions/warehouse/<catalog-id>/assignments
curl -s -H "$H" $LK/catalog/v1/<catalog-id>/namespaces
curl -s -H "$H" $LK/catalog/v1/<catalog-id>/namespaces/<namespace>/tables/<table>
```

A catalog's Lakekeeper warehouse id is its Ternakdata id (`GET /api/v1/projects/<p>/catalogs`),
and a project's Lakekeeper project id is its Ternakdata id. Without an IdP there is no
signed-in admin, so no token.

For a ready-to-run local setup with a realm and users, see
[Keycloak IdP](/examples/idp-keycloak).
