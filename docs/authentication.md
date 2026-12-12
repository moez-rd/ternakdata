# Authentication & Users

Ternakdata delegates human logins to any standards-compliant **OpenID Connect (OIDC)
identity provider** (Keycloak, Microsoft Entra ID, Google, Okta, Auth0, …). The identity
provider (IdP) proves *who* someone is; Ternakdata decides *whether* they may enter and
*what* they may access. Machines inside the platform never get IdP tokens: Ternakdata
issues their identities itself ([Machine identities](#machine-identities)).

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
   email on a project's **Members** page or a share's **Consumers** list.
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
| API audience (`OIDC_AUDIENCE`) | The `aud` that IdP bearer tokens sent by scripts and service accounts to `/api/v1` and `/mcp` must carry. It **must differ** from `OIDC_CLIENT_ID`, so ID tokens cannot be replayed as access tokens |
| Groups claim (`OIDC_GROUPS_CLAIM`) | Optional, `groups` by default. Shown on the user, not used for access |

The login asks the IdP to let the person pick an account (`prompt=select_account`).

### Google

| Variable | Value |
|---|---|
| `OIDC_ISSUER` | `https://accounts.google.com` |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | An OAuth client of type *Web application* (Google Cloud console → APIs & Services → Credentials), with the redirect URI above |
| `OIDC_AUDIENCE` | Any value other than the client ID, such as `ternakdata-api`. Google's access tokens are opaque, so no Google token passes as an API token: scripts and agents use `tdk_…` tokens |
| `PLATFORM_ADMINS` | Your Google email |

Google sends no groups claim and has no `end_session_endpoint`: logging out ends the
Ternakdata session, and the next login offers the Google account picker.

### Internal IdP URL

When browsers reach the IdP at a `127.0.0.1` URL that the control plane container cannot,
set `OIDC_INTERNAL_URL` to the address it reaches inside compose (for example
`http://keycloak:8080/realms/ternakdata`). Discovery, JWKS and token calls use it; browser
redirects and the tokens' `iss` stay on `OIDC_ISSUER`.

## Machine identities

The control plane is an OIDC **issuer** of its own, at `ISSUER_URL`
(`http://control-plane:8000` in compose):

| Endpoint | Serves |
|---|---|
| `/.well-known/openid-configuration` | Discovery |
| `/.well-known/jwks.json` | The public keys tokens are signed with |
| `/oauth/token` | Renews a run token (RFC 8693 token exchange) |

- Lakekeeper trusts this issuer only (`LAKEKEEPER__OPENID_PROVIDER_URI`, audience
  `lakekeeper`), with authentication always on. It starts once the control plane is
  healthy, and the control plane bootstraps it, becoming its first admin.
- Tokens are JWTs signed with RSA keys kept in PostgreSQL, sealed with
  `SECRETS_ENCRYPTION_KEY`. A new key is published an hour before it signs and replaces
  the old one every 7 days; the old one stays published until its tokens expire.
- Subjects: `ternakdata` (the control plane: managing catalogs, query sessions),
  `catalog:<id>:writer` and `catalog:<id>:reader` (runs).
- A **run token** is a run's token for one catalog: writer for the catalog the run writes,
  reader for the others. It lasts `RUN_TOKEN_LIFETIME` (10 minutes) and names its run
  (`run_id`). The runner, or Spark for it, renews it at `/oauth/token` while the run is
  running; once the run ends or is cancelled, renewal is refused. See
  [Jobs & Runs](./jobs-and-runs.md#run-tokens).
- No IdP secret leaves the control plane: a run spec holds run tokens only.

Lakekeeper still allows everything to any valid token from this issuer (no grants yet);
see [Known gaps](./architecture.md#known-gaps).

For a ready-to-run local setup with realm, users and an example service account, see
[Keycloak IdP](/examples/idp-keycloak).
