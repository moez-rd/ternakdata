import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { AccessChange, Catalog, Grant, Member } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Autocomplete } from '@/components/ui/Autocomplete'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, FieldRow, Fieldset } from '@/components/ui/Field'
import { RadioGroup, RadioItem } from '@/components/ui/RadioGroup'
import { Select, type SelectOption } from '@/components/ui/Select'
import { catalogsQuery, namespacesQuery, tablesQuery, volumesQuery } from '@/features/catalogs/api'
import { catalogLink, namespaceLink, toNamespaceParam, volumeLink } from '@/features/catalogs/paths'
import {
  grantsQuery,
  useGiveGrant,
  useTakeGrant,
  waitingChangesQuery,
} from '@/features/grants/api'
import {
  ACCESS_LABELS,
  accessOf,
  ALL_PEOPLE,
  losersOf,
  objectIcon,
  objectName,
  objectOf,
  receiverDetail,
  receiverName,
  receiverOf,
  receiverOptions,
  receiverToGive,
  RECEIVER_ICONS,
  type Access,
  type GrantObject,
} from '@/features/grants/grants'
import { membersQuery, useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { formatDateTime } from '@/lib/format'
import { toast } from '@/lib/toast'

export const Route = createFileRoute('/p/$project/access')({
  staticData: { template: true },
  component: AccessPage,
})

const ACCESS_OPTIONS: SelectOption<Access>[] = [
  { value: 'read', label: ACCESS_LABELS.read },
  { value: 'write', label: ACCESS_LABELS.write },
]

const STATE_LABELS: Record<Grant['state'], string> = {
  applied: '',
  not_applied: 'not applied yet',
  waiting_for_object: 'waiting for object',
}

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
  const { data: waiting } = useSuspenseQuery(waitingChangesQuery(project))
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const { data: members } = useSuspenseQuery(membersQuery(project))
  const change = useGiveGrant(project)
  const take = useTakeGrant(project)
  const [giving, setGiving] = useState(false)

  const give = (variant?: 'quiet') => (
    <Button type="button" variant={variant} onClick={() => setGiving(true)}>
      <Icon name="plus" />
      Give access
    </Button>
  )

  function onChange({ receiver, object }: Grant, access: Access) {
    take.reset()
    change.mutate(
      { receiver: receiverToGive(receiver), object, access },
      {
        onSuccess: (grant) => toast.add({ title: givenText(receiverName(receiver), grant) }),
      },
    )
  }

  function onTake(grant: Grant) {
    change.reset()
    take.mutate(grant.id, {
      onSuccess: (applied) =>
        toast.add({
          title:
            `Access of ${nameInSentence(grant)} to ${objectName(grant.object)} ` +
            (applied ? 'taken away.' : 'is taken away once the catalog server has the change.'),
        }),
    })
  }

  const columns: ListColumn<Grant>[] = [
    {
      header: 'Receiver',
      rowHeader: true,
      width: '28%',
      sortValue: ({ receiver }) => receiverName(receiver),
      cell: ({ receiver }) => (
        <span className="inline-flex items-center gap-2">
          <Icon name={RECEIVER_ICONS[receiver.kind]} className="text-muted" />
          <span className="flex flex-col">
            {receiver.kind === 'service_account' ? (
              <Link
                to="/p/$project/service-accounts/$account"
                params={{ project, account: receiver.id }}
              >
                {receiver.name}
              </Link>
            ) : (
              receiverName(receiver)
            )}
            {receiverDetail(receiver) && (
              <span className="text-sm font-normal text-muted">{receiverDetail(receiver)}</span>
            )}
          </span>
        </span>
      ),
    },
    {
      header: 'Object',
      width: '26%',
      sortValue: (grant) => objectName(grant.object),
      cell: (grant) => (
        <span className="inline-flex items-center gap-2">
          <Icon name={objectIcon(grant.object)} className="text-muted" />
          <span className="flex flex-col items-start gap-1 [overflow-wrap:anywhere]">
            <span>
              <ObjectName project={project} grant={grant} />
            </span>
            {grant.state !== 'applied' && (
              <Badge tone={grant.state === 'not_applied' ? 'warn' : 'neutral'}>
                {STATE_LABELS[grant.state]}
              </Badge>
            )}
          </span>
        </span>
      ),
    },
    {
      header: 'Access',
      width: '12%',
      sortValue: (grant) => grant.access,
      // All people read at most.
      cell: (grant) =>
        grant.receiver.kind === 'all_people' ? (
          ACCESS_LABELS[grant.access]
        ) : (
          <Select
            size="sm"
            aria-label={`Access of ${nameInSentence(grant)} to ${objectName(grant.object)}`}
            disabled={change.isPending || take.isPending}
            value={grant.access}
            onValueChange={(access) => {
              if (access !== grant.access) {
                onChange(grant, access)
              }
            }}
            options={ACCESS_OPTIONS}
          />
        ),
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
          aria-label={`Take away the access of ${nameInSentence(grant)} to ${objectName(grant.object)}`}
          disabled={change.isPending || take.isPending}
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
              Owners and platform admins reach every catalog without a grant. Everyone else reaches
              only what is given here.
            </p>
            <ErrorMessage error={change.error ?? take.error} />
            <WaitingChanges changes={waiting} />
          </div>
        }
        noun={['grant', 'grants']}
        rows={grants}
        columns={columns}
        rowKey={(grant) => grant.id}
        filterText={(grant) =>
          [
            receiverName(grant.receiver),
            receiverDetail(grant.receiver),
            objectName(grant.object),
            STATE_LABELS[grant.state],
            ACCESS_LABELS[grant.access],
            giverOf(grant),
          ].join(' ')
        }
        filterPlaceholder="Filter by receiver, object or giver"
        initialSort={{ column: 1, direction: 'ascending' }}
        empty={
          <EmptyState title="No grants" action={catalogs.length > 0 && give('quiet')}>
            A grant gives a person, a service account or all people access to a catalog, a
            namespace, a table or a volume.
          </EmptyState>
        }
      />
      <GiveAccessDialog
        project={project}
        catalogs={catalogs}
        members={members}
        grants={grants}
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

function nameInSentence({ receiver }: Grant): string {
  return receiver.kind === 'all_people' ? 'all people' : receiverName(receiver)
}

function givenText(name: string, grant: Grant): string {
  const may = grant.access === 'write' ? 'read and write' : 'read'
  const when = {
    applied: '',
    not_applied: ' once the catalog server has the change',
    waiting_for_object: ' once it is there',
  }[grant.state]
  return `${name} may ${may} ${objectName(grant.object)}${when}.`
}

/** Says that some changes, of grants or of people, are saved but do not work yet. */
function WaitingChanges({ changes }: { changes: AccessChange[] }) {
  if (changes.length === 0) {
    return null
  }
  const losing = losersOf(changes)
  return (
    <Banner
      tone="warn"
      role="status"
      className="mb-0"
      title={
        changes.length === 1
          ? '1 change of access is not applied yet'
          : `${changes.length} changes of access are not applied yet`
      }
    >
      The catalog server did not take {changes.length === 1 ? 'it' : 'them'}. This is tried again
      until it works.
      {losing && ` Until then, nothing new runs as ${losing}: no queries, no runs.`}
    </Banner>
  )
}

/** The object's name, with a link to its catalog, namespace or volume where that is there. A
 * table has none of its own: it may be a view, which has no page. */
function ObjectName({ project, grant }: { project: string; grant: Grant }) {
  const { catalog, namespace, table, volume } = grant.object
  if (grant.state !== 'applied') {
    return objectName(grant.object)
  }
  if (!namespace) {
    return <Link {...catalogLink(project, catalog)}>{catalog}</Link>
  }
  if (volume) {
    return (
      <Link {...volumeLink(project, catalog, toNamespaceParam(namespace), volume)}>
        {objectName(grant.object)}
      </Link>
    )
  }
  return (
    <>
      <Link {...namespaceLink(project, catalog, namespace)}>
        {objectName({ catalog, namespace })}
      </Link>
      {table && `.${table}`}
    </>
  )
}

interface GiveAccessProps {
  project: string
  catalogs: Catalog[]
  members: Member[]
  grants: Grant[]
}

function GiveAccessDialog({
  open,
  onOpenChange,
  ...props
}: GiveAccessProps & { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Give access"
        description="Access to a catalog or a namespace covers all it holds, now and later."
      >
        <GiveAccessForm {...props} onGiven={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  )
}

/** Mounted while the dialog is open, so each opening starts afresh. */
function GiveAccessForm({
  project,
  catalogs,
  members,
  grants,
  onGiven,
}: GiveAccessProps & { onGiven: () => void }) {
  const give = useGiveGrant(project)
  // Those of the opening: giving changes them while the dialog still closes.
  const [before] = useState(grants)
  const [picked, setPicked] = useState('')
  const [catalog, setCatalog] = useState(catalogs.length === 1 ? catalogs[0].sql_name : '')
  const [namespace, setNamespace] = useState('')
  const [table, setTable] = useState('')
  const [volume, setVolume] = useState('')
  const [chosen, setChosen] = useState<Access>('read')

  const options = receiverOptions(members)
  const receiver = receiverOf(picked, members)
  const name = options.find((option) => option.value === picked)?.label ?? ''
  // All people read at most.
  const access = picked === ALL_PEOPLE ? 'read' : chosen
  const object = objectOf(catalog, namespace, table, volume)
  const has = picked && catalog ? accessOf(before, receiver, object) : null
  const there = useObjects(project, object)

  function namespaceHint(): string {
    if (namespace === '') {
      return 'Empty: the whole catalog.'
    }
    if (there.namespaces === null || there.namespaces.includes(namespace.toLowerCase())) {
      return ''
    }
    if (volume !== '') {
      return 'Not there: a volume must exist.'
    }
    return access === 'write' && table === ''
      ? 'Not there yet: it is created.'
      : 'Not there yet: the access waits for it.'
  }

  function tableHint(): string {
    if (table === '') {
      return namespace === '' || volume !== '' ? '' : 'Empty: the whole namespace.'
    }
    // Views are not among the tables, so this cannot say that nothing has the name.
    return there.tables?.includes(table.toLowerCase())
      ? ''
      : 'Not one of its tables: access starts once something has this name.'
  }

  function volumeHint(): string {
    return volume === '' || there.volumes === null || there.volumes.includes(volume)
      ? ''
      : 'Not there: a volume must exist.'
  }

  return (
    <DialogForm
      submit={has === null || has === access ? 'Give access' : 'Change access'}
      pending="Giving…"
      error={give.error}
      isPending={give.isPending}
      disabled={picked === '' || catalog === '' || has === access}
      onSubmit={() =>
        give.mutate(
          { receiver, object, access },
          {
            onSuccess: (grant) => {
              onGiven()
              toast.add({ title: givenText(name, grant) })
            },
          },
        )
      }
    >
      <Field label="To" hint="Owners are not listed: they read every catalog.">
        <Select
          placeholder="Pick who gets access"
          value={picked}
          onValueChange={setPicked}
          options={options}
        />
      </Field>
      <Field label="Catalog">
        <Select
          placeholder="Pick a catalog"
          value={catalog}
          onValueChange={(next) => {
            setCatalog(next)
            setNamespace('')
            setTable('')
            setVolume('')
          }}
          options={catalogs.map((each) => ({
            value: each.sql_name,
            label: each.display_name,
            detail: each.sql_name,
          }))}
        />
      </Field>
      <Field label="Namespace" optional disabled={catalog === ''} hint={namespaceHint()}>
        <Autocomplete
          items={there.namespaces ?? []}
          value={namespace}
          onValueChange={(next) => {
            setNamespace(next)
            if (next === '') {
              setTable('')
              setVolume('')
            }
          }}
          pattern="[^.]+(\.[^.]+)*"
          title="Write a dot between levels only, as in raw.shop."
        />
      </Field>
      {/* One of the two. */}
      <FieldRow>
        <Field
          label="Table or view"
          optional
          disabled={namespace === '' || volume !== ''}
          hint={tableHint()}
        >
          <Autocomplete
            items={there.tables ?? []}
            value={table}
            onValueChange={setTable}
            maxLength={128}
          />
        </Field>
        <Field
          label="Volume"
          optional
          disabled={namespace === '' || table !== ''}
          hint={volumeHint()}
        >
          <Autocomplete
            items={there.volumes ?? []}
            value={volume}
            onValueChange={setVolume}
            pattern="[a-z_][a-z0-9_]*"
            title="Lowercase letters, digits and _, not starting with a digit."
            maxLength={63}
          />
        </Field>
      </FieldRow>
      <Fieldset
        legend="Access"
        hint={has && `Has ${has} access to ${objectName(object)} now.`}
        className="gap-2"
      >
        <RadioGroup value={access} onValueChange={setChosen}>
          <RadioItem value="read">Read</RadioItem>
          <RadioItem value="write" disabled={picked === ALL_PEOPLE}>
            Write
          </RadioItem>
        </RadioGroup>
        <p className="m-0 text-sm text-muted">
          Write also lets them upload and delete files, manage the volumes of a namespace and the
          namespaces of a catalog. Runs of a service account also change tables, and create and
          drop them. The SQL editor only reads.
        </p>
      </Fieldset>
    </DialogForm>
  )
}

/** What is there to pick from, in lowercase as grants name it: the namespaces beside the one
 * typed, and its tables and volumes. Null while that is not known. */
function useObjects(project: string, { catalog, namespace }: GrantObject) {
  const levels = namespace ?? []
  const parent = levels.slice(0, -1)
  const { data: beside } = useQuery({
    ...namespacesQuery(project, catalog, parent),
    // Two dots in a row, while typing, name no namespace.
    enabled: catalog !== '' && !parent.includes(''),
    retry: false,
  })
  const namespaces = beside?.map((each) => toNamespaceParam(each).toLowerCase()) ?? null
  const { data: tables } = useQuery({
    ...tablesQuery(project, catalog, levels),
    enabled: namespaces?.includes(toNamespaceParam(levels)) ?? false,
    retry: false,
  })
  const { data: volumes } = useQuery({
    ...volumesQuery(project, catalog),
    enabled: catalog !== '',
    retry: false,
  })
  const name = toNamespaceParam(levels)
  return {
    namespaces,
    tables: tables?.map((each) => each.toLowerCase()) ?? null,
    volumes:
      volumes
        ?.filter((each) => each.namespace.toLowerCase() === name)
        .map((each) => each.name) ?? null,
  }
}
