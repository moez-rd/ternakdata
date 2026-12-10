# Authentication & Users

Ternakdata delegates human logins and machine OAuth2 tokens to any standards-compliant
**OpenID Connect (OIDC) identity provider** (Keycloak, Microsoft Entra ID, Google, Okta,
Auth0, …). The identity provider proves *who* someone is; Ternakdata decides *whether*
they may enter and *what* they may access.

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
   email on a project's **Members** page or an endpoint's **Consumers** list.
3. **Subject binding**: On a registered person's first login with a verified matching
   email, their account is permanently bound to their IdP `(issuer, sub)` pair. Anyone not
   registered receives a `403` "No access" screen.
4. **Revoking access**: Removing a user on **Users** terminates their active console
   sessions immediately.

## Setting up an identity provider

Configure your OIDC provider with:

1. **OIDC Discovery** at `<OIDC_ISSUER>/.well-known/openid-configuration`.
2. **A confidential client** for Ternakdata's control plane (`OIDC_CLIENT_ID` /
   `OIDC_CLIENT_SECRET`):
   - **Authorization Code flow with PKCE (`S256`)** for browser console logins.
   - **Client Credentials grant** so the control plane, runners and Spark can obtain
     tokens to talk to Lakekeeper.
   - **Redirect URI**: `https://<your-host>/auth/callback` (locally:
     `http://localhost:8000/auth/callback` or `http://127.0.0.1:8000/auth/callback`).
   - **Post-logout redirect URI**: `https://<your-host>/console/`.
3. **API audience (`OIDC_AUDIENCE`)**: Bearer tokens presented by scripts or service
   accounts to `/api/v1` and `/mcp` must include this value in `aud`. It **must differ**
   from `OIDC_CLIENT_ID` so ID tokens cannot be replayed as API access tokens.
4. **Lakekeeper audience**: Tokens obtained by the control plane's client credentials must
   carry the audience expected by Lakekeeper (`LAKEKEEPER__OPENID_AUDIENCE`). If your IdP
   selects audience via scope (for example Microsoft Entra ID), set
   `LAKEKEEPER_TOKEN_SCOPE=api://<lakekeeper-app-id>/.default`.
5. **Groups claim (optional)**: Defaults to `groups` (`OIDC_GROUPS_CLAIM`).

## How issuers and internal URLs fit together

- **Issuers (`iss`)**: Tokens carry the issuer URL configured on the IdP. When browsers
  reach a local IdP at `http://127.0.0.1:8180` while containers inside Docker Compose reach
  `http://keycloak:8080`, configure Lakekeeper to trust both via
  `LAKEKEEPER__OPENID_PROVIDER_URI` and `LAKEKEEPER__OPENID_ADDITIONAL_ISSUERS`.
- **Internal IdP URL (`OIDC_INTERNAL_URL`)**: Containers inside Docker Compose (the control
  plane, Spark, and runners) cannot reach a `127.0.0.1` issuer on the host. Point
  `OIDC_INTERNAL_URL` at the compose-reachable IdP base URL (for example
  `http://keycloak:8080/realms/ternakdata`). Browser redirects and token `iss` validation
  stay on `OIDC_ISSUER`, while discovery, JWKS and token calls use `OIDC_INTERNAL_URL`.

For a ready-to-run local setup with realm, users and service account client preconfigured,
see [`examples/idp-keycloak`](https://github.com/moez-rd/ternakdata/tree/main/examples/idp-keycloak).
