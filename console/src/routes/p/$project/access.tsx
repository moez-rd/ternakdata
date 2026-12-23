import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { Catalog, Grant } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Banner } from '@/components/ui/Banner'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field } from '@/components/ui/Field'
import { Select } from '@/components/ui/Select'
import { catalogsQuery } from '@/features/catalogs/api'
import { catalogLink } from '@/features/catalogs/paths'
import { grantsQuery, useGiveGrant, useTakeGrant } from '@/features/grants/api'
import { ACCESS_LABELS, closedCatalogs, RECEIVER_LABELS } from '@/features/grants/grants'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { formatDateTime } from '@/lib/format'
import { toast } from '@/lib/toast'

export const Route = createFileRoute('/p/$project/access')({
  staticData: { template: true },
  component: AccessPage,
})

function AccessPage() {
  const { project } = Route.useParams()
  const breadcrumb = [useProjectCrumb(project), { label: 'Access' }]

  if (!useCanManageProject(project)) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Access" />
        <p className="m-0 text-muted">
          Only the project&apos;s owners see and change who has access.
        </p>
      </div>
    )
  }
  return <Grants project={project} breadcrumb={breadcrumb} />
}

function Grants({ project, breadcrumb }: { project: string; breadcrumb: BreadcrumbItem[] }) {
  const { data: grants } = useSuspenseQuery(grantsQuery(project))
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const take = useTakeGrant(project)
  const [giving, setGiving] = useState(false)

  const give = (variant?: 'quiet') => (
    <Button type="button" variant={variant} onClick={() => setGiving(true)}>
      <Icon name="plus" />
      Give access
    </Button>
  )

  function onTake(grant: Grant) {
    take.mutate(grant.id, {
      onSuccess: () =>
        toast.add({
          title: `${RECEIVER_LABELS[grant.receiver.kind]} no longer read ${grant.object.catalog}.`,
        }),
    })
  }

  const columns: ListColumn<Grant>[] = [
    {
      header: 'Receiver',
      rowHeader: true,
      width: '24%',
      sortValue: (grant) => RECEIVER_LABELS[grant.receiver.kind],
      cell: (grant) => (
        <span className="inline-flex items-center gap-2">
          <Icon name="members" className="text-muted" />
          {RECEIVER_LABELS[grant.receiver.kind]}
        </span>
      ),
    },
    {
      header: 'Object',
      width: '24%',
      sortValue: (grant) => grant.object.catalog,
      cell: (grant) => (
        <span className="inline-flex items-center gap-2">
          <Icon name="catalog" className="text-muted" />
          <Link {...catalogLink(project, grant.object.catalog)}>{grant.object.catalog}</Link>
        </span>
      ),
    },
    {
      header: 'Access',
      width: '10%',
      sortValue: (grant) => grant.access,
      cell: (grant) => ACCESS_LABELS[grant.access],
    },
    {
      header: 'Given by',
      sortValue: giverOf,
      cell: (grant) => giverOf(grant) || <span className="text-muted">Unknown</span>,
    },
    {
      header: 'Given',
      sortValue: (grant) => grant.given_at,
      cell: (grant) => (
        <span className="whitespace-nowrap tabular-nums">{formatDateTime(grant.given_at)}</span>
      ),
    },
    {
      header: 'Actions',
      cell: (grant) => (
        <Button
          type="button"
          variant="quiet"
          size="sm"
          disabled={take.isPending}
          onClick={() => onTake(grant)}
        >
          Take away
        </Button>
      ),
    },
  ]

  return (
    <>
      <ListPage
        breadcrumb={breadcrumb}
        title="Access"
        action={give()}
        banner={
          <div className="flex flex-col gap-3">
            <p className="m-0 text-muted">
              Owners, platform admins and service accounts read every catalog without a grant.
            </p>
            <ErrorMessage error={take.error} />
          </div>
        }
        noun={['grant', 'grants']}
        rows={grants}
        columns={columns}
        rowKey={(grant) => grant.id}
        filterText={(grant) =>
          [
            RECEIVER_LABELS[grant.receiver.kind],
            grant.object.catalog,
            ACCESS_LABELS[grant.access],
            giverOf(grant),
          ].join(' ')
        }
        filterPlaceholder="Filter by receiver, object or giver"
        initialSort={{ column: 1, direction: 'ascending' }}
        empty={
          <EmptyState title="No grants" action={catalogs.length > 0 && give('quiet')}>
            A grant lets the people of the project read a catalog and all it holds.
          </EmptyState>
        }
      />
      <GiveAccessDialog
        project={project}
        catalogs={closedCatalogs(catalogs, grants)}
        open={giving}
        onOpenChange={setGiving}
      />
    </>
  )
}

/** Who gave it; empty once they are removed, or when there was no login. */
function giverOf(grant: Grant): string {
  return grant.given_by?.display_name ?? grant.given_by?.email ?? ''
}

function GiveAccessDialog({
  project,
  catalogs,
  open,
  onOpenChange,
}: {
  project: string
  /** Those all people do not read yet. */
  catalogs: Catalog[]
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Give access"
        description="All people of the project may then read the catalog and all it holds."
      >
        <GiveAccessForm project={project} catalogs={catalogs} onGiven={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  )
}

/** Mounted while the dialog is open, so each opening starts afresh. */
function GiveAccessForm({
  project,
  catalogs,
  onGiven,
}: {
  project: string
  catalogs: Catalog[]
  onGiven: () => void
}) {
  const give = useGiveGrant(project)
  // Those of the opening: giving takes one away while the dialog still closes.
  const [offered] = useState(catalogs)
  const [catalog, setCatalog] = useState(offered[0]?.sql_name ?? '')

  return (
    <>
      {offered.length === 0 && (
        <Banner tone="info">All people read every catalog of the project already.</Banner>
      )}
      <DialogForm
        submit="Give access"
        pending="Giving…"
        error={give.error}
        isPending={give.isPending}
        disabled={offered.length === 0}
        onSubmit={() =>
          give.mutate(
            { receiver: { kind: 'all_people' }, object: { catalog }, access: 'read' },
            {
              onSuccess: () => {
                onGiven()
                toast.add({ title: `All people may read ${catalog}.` })
              },
            },
          )
        }
      >
        {offered.length > 0 && (
          <Field label="Catalog">
            <Select
              value={catalog}
              onValueChange={setCatalog}
              options={offered.map((each) => ({
                value: each.sql_name,
                label: each.display_name,
                detail: each.sql_name,
              }))}
            />
          </Field>
        )}
      </DialogForm>
    </>
  )
}
