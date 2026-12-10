/** Where a transformation's dbt project is, as the form edits it. */
export type Repository = {
  repository_url: string
  ref: string
  subdirectory: string
  git_username: string
  // Empty: none, or, for a saved transformation, keep the saved one.
  git_token: string
}

// The control plane's rules, for the `v` flag of the pattern attribute.
const URL_PATTERN = '(https?|file)://\\S+'
const REF_PATTERN = '[A-Za-z0-9._][A-Za-z0-9._\\/\\-]*'

/** The Git repository of a dbt project, the ref to run and how to get in. */
export function RepositoryFields({
  value,
  onChange,
  hasSavedToken = false,
}: {
  value: Repository
  onChange: (value: Repository) => void
  hasSavedToken?: boolean
}) {
  const set = (change: Partial<Repository>) => onChange({ ...value, ...change })

  return (
    <>
      <label>
        Repository URL
        <input
          required
          type="url"
          pattern={URL_PATTERN}
          maxLength={500}
          placeholder="https://github.com/acme/analytics.git"
          value={value.repository_url}
          onChange={(event) => set({ repository_url: event.target.value })}
        />
        <small className="text-muted">
          The URL to clone, over HTTPS. <code>file://</code> URLs work only where the control
          plane allows local repositories, as in development.
        </small>
      </label>
      <label>
        Branch or tag
        <input
          required
          pattern={REF_PATTERN}
          maxLength={255}
          value={value.ref}
          onChange={(event) => set({ ref: event.target.value })}
        />
      </label>
      <label>
        Folder
        <input
          maxLength={255}
          placeholder="the repository's root"
          value={value.subdirectory}
          onChange={(event) => set({ subdirectory: event.target.value })}
        />
        <small className="text-muted">
          The folder that holds <code>dbt_project.yml</code>, such as{' '}
          <code>examples/dbt-shop</code>.
        </small>
      </label>
      <label>
        Access token
        <input
          type="password"
          autoComplete="new-password"
          maxLength={1000}
          placeholder={hasSavedToken ? 'saved; type a new one to replace it' : 'none'}
          value={value.git_token}
          onChange={(event) => set({ git_token: event.target.value })}
        />
        <small className="text-muted">
          For a private repository: a token that may read it, such as a GitHub fine-grained
          token or a GitLab deploy token. It is stored encrypted and never shown again.
        </small>
      </label>
      <label>
        User name for the token
        <input
          maxLength={100}
          placeholder="x-access-token"
          value={value.git_username}
          onChange={(event) => set({ git_username: event.target.value })}
        />
        <small className="text-muted">Most Git servers take any; GitLab deploy tokens need theirs.</small>
      </label>
    </>
  )
}
