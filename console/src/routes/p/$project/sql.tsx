import { useQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState } from 'react'
import { meQuery } from '@/api/me'
import { Icon } from '@/components/Icon'
import { EditorPage } from '@/components/templates/EditorPage'
import { Explorer } from '@/components/templates/Explorer'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { catalogsQuery } from '@/features/catalogs/api'
import { InsertCatalogTree } from '@/features/catalogs/InsertCatalogTree'
import { NameTargetLine } from '@/features/catalogs/NameTargetLine'
import { useRunQuery } from '@/features/query/api'
import { QueryResults, type QueryRunState } from '@/features/query/QueryResults'
import { loadSql, saveSql } from '@/features/query/savedSql'
import { SaveSqlDialog, type SavedTo } from '@/features/query/SaveSqlDialog'
import { CodeMirror } from '@/features/workspaces/editors/CodeMirror'
import { createNameTarget, NameTargetContext } from '@/features/workspaces/editors/nameTarget'
import { mineLabel, workspaceFileLink } from '@/features/workspaces/workspacePaths'

// The SQL editor: the catalog on the left, the SQL and its results on the right. A query reads
// any active catalog of the project by full name, so there is no catalog to choose.
export const Route = createFileRoute('/p/$project/sql')({
  staticData: { template: true },
  loader: ({ context, params }) => context.queryClient.ensureQueryData(catalogsQuery(params.project)),
  component: SqlEditor,
})

const ROW_LIMITS = [100, 1000, 10000]

// The shortcut as the keyboard in use writes it.
const RUN_KEYS = /Mac|iPhone|iPad/.test(navigator.userAgent) ? '⌘Enter' : 'Ctrl+Enter'

function SqlEditor() {
  const { project } = Route.useParams()
  const { data: me } = useQuery(meQuery())
  const [sql, setSql] = useState(() => loadSql(project))
  // A new key starts the editor over with `sql`, when the catalog panel puts a query in it.
  const [editorKey, setEditorKey] = useState(0)
  const [maxRows, setMaxRows] = useState(1000)
  const [run, setRun] = useState<QueryRunState>({ status: 'idle' })
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState<SavedTo>()
  const runQuery = useRunQuery(project)
  const [names] = useState(createNameTarget)

  function edit(value: string) {
    setSql(value)
    saveSql(project, value)
  }

  function replace(value: string) {
    edit(value)
    setEditorKey((key) => key + 1)
  }

  function start() {
    if (!sql.trim() || run.status === 'running') {
      return
    }
    const started = performance.now()
    setRun({ status: 'running' })
    runQuery.mutate(
      { sql, max_rows: maxRows },
      {
        onSuccess: (result) => setRun({ status: 'succeeded', result, durationMs: performance.now() - started }),
        onError: (error) => setRun({ status: 'failed', error, durationMs: performance.now() - started }),
      },
    )
  }

  return (
    <NameTargetContext value={names}>
      <Explorer
        name="sql"
        label="Catalog"
        title="Catalog"
        onPanelFocusChange={names.setPanelFocused}
        views={[
          {
            label: 'Catalog',
            panel: <InsertCatalogTree project={project} onQuery={replace} />,
            footer: <NameTargetLine />,
          },
        ]}
      >
        <h1 className="sr-only">SQL editor</h1>
        <EditorPage
          path={[{ label: 'SQL editor' }]}
          actions={
            <>
              <Select
                size="sm"
                aria-label="Row limit"
                value={String(maxRows)}
                onValueChange={(value) => setMaxRows(Number(value))}
                options={ROW_LIMITS.map((limit) => ({ value: String(limit), label: `${limit.toLocaleString()} rows` }))}
              />
              <Button type="button" variant="quiet" size="sm" disabled={!sql.trim()} onClick={() => setSaving(true)}>
                <Icon name="save" />
                Save to workspace
              </Button>
              <Button
                type="button"
                size="sm"
                disabled={!sql.trim() || run.status === 'running'}
                aria-keyshortcuts="Control+Enter Meta+Enter"
                onClick={start}
              >
                <Icon name="play" />
                {run.status === 'running' ? 'Running…' : 'Run'}
              </Button>
              <kbd className="text-xs text-muted">{RUN_KEYS}</kbd>
            </>
          }
          status="Spark SQL that reads data. Name tables in full: catalog.namespace.table."
        >
          <div className="flex h-full min-h-0 flex-col">
            <div className="h-[45%] min-h-32 shrink-0">
              <CodeMirror
                key={editorKey}
                initial={sql}
                language="sql"
                label="SQL"
                name="the query"
                onChange={edit}
                onRun={start}
                fill
                bare
              />
            </div>
            <section aria-label="Results" className="flex min-h-0 flex-1 flex-col border-t border-border">
              {saved && (
                <Banner tone="ok" role="status" className="mx-6 mt-4 max-md:mx-4" onDismiss={() => setSaved(undefined)}>
                  Saved as{' '}
                  <Link {...workspaceFileLink(project, saved.workspace, saved.path)}>
                    {saved.path}
                  </Link>{' '}
                  in {mineLabel(me)}.
                </Banner>
              )}
              <div className="min-h-0 flex-1">
                <QueryResults run={run} />
              </div>
            </section>
          </div>
        </EditorPage>
        <SaveSqlDialog project={project} sql={sql} open={saving} onOpenChange={setSaving} onSaved={setSaved} />
      </Explorer>
    </NameTargetContext>
  )
}
