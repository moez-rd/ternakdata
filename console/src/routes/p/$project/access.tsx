import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { Catalog, Grant, Member } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, Fieldset } from '@/components/ui/Field'
import { RadioGroup, RadioItem } from '@/components/ui/RadioGroup'
import { Select, type SelectOption } from '@/components/ui/Select'
import { catalogsQuery } from '@/features/catalogs/api'
import { catalogLink } from '@/features/catalogs/paths'
import { grantsQuery, useGiveGrant, useTakeGrant } from '@/features/grants/api'
import {
  ACCESS_LABELS,
  accessOf,
  ALL_PEOPLE,
  receiverDetail,
  receiverName,
  receiverOf,
  receiverOptions,
  receiverToGive,
  RECEIVER_ICONS,
  type Access,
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
        onSuccess: () => toast.add({ title: givenText(receiverName(receiver), object.catalog, access) }),
      },
    )
  }

  function onTake(grant: Grant) {
    change.reset()
    take.mutate(grant.id, {
      onSuccess: () =>
        toast.add({
          title: `Access of ${nameInSentence(grant)} to ${grant.object.catalog} taken away.`,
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
      width: '20%',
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
      width: '12%',
      sortValue: (grant) => grant.access,
      // All people read at most.
      cell: (grant) =>
        grant.receiver.kind === 'all_people' ? (
          ACCESS_LABELS[grant.access]
        ) : (
          <Select
            size="sm"
            aria-label={`Access of ${nameInSentence(grant)} to ${grant.object.catalog}`}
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
          aria-label={`Take away the access of ${nameInSentence(grant)} to ${grant.object.catalog}`}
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
              Owners and platform admins read every catalog without a grant. Everyone else reaches
              only what is given here.
            </p>
            <ErrorMessage error={change.error ?? take.error} />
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
            grant.object.catalog,
            ACCESS_LABELS[grant.access],
            giverOf(grant),
          ].join(' ')
        }
        filterPlaceholder="Filter by receiver, object or giver"
        initialSort={{ column: 1, direction: 'ascending' }}
        empty={
          <EmptyState title="No grants" action={catalogs.length > 0 && give('quiet')}>
            A grant gives a person, a service account or all people access to a catalog and all it
            holds.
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

function givenText(name: string, catalog: string, access: Access): string {
  return `${name} may ${access === 'write' ? 'read and write' : 'read'} ${catalog}.`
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
        description="Access to a catalog covers all it holds, and works at once."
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
  const [chosen, setChosen] = useState<Access>('read')

  const options = receiverOptions(members)
  const receiver = receiverOf(picked, members)
  const name = options.find((option) => option.value === picked)?.label ?? ''
  // All people read at most.
  const access = picked === ALL_PEOPLE ? 'read' : chosen
  const has = picked && catalog ? accessOf(before, receiver, catalog) : null

  return (
    <DialogForm
      submit={has && has !== access ? 'Change access' : 'Give access'}
      pending="Giving…"
      error={give.error}
      isPending={give.isPending}
      disabled={picked === '' || catalog === '' || has === access}
      onSubmit={() =>
        give.mutate(
          { receiver, object: { catalog }, access },
          {
            onSuccess: () => {
              onGiven()
              toast.add({ title: givenText(name, catalog, access) })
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
      <Field label="Catalog" hint={has && `Has ${has} access to it now.`}>
        <Select
          placeholder="Pick a catalog"
          value={catalog}
          onValueChange={setCatalog}
          options={catalogs.map((each) => ({
            value: each.sql_name,
            label: each.display_name,
            detail: each.sql_name,
          }))}
        />
      </Field>
      <Fieldset legend="Access" className="gap-2">
        <RadioGroup value={access} onValueChange={setChosen}>
          <RadioItem value="read">Read</RadioItem>
          <RadioItem value="write" disabled={picked === ALL_PEOPLE}>
            Write
          </RadioItem>
        </RadioGroup>
        <p className="m-0 text-sm text-muted">
          Write also lets the runs of a service account create, change and drop tables. The SQL
          editor only reads.
        </p>
      </Fieldset>
    </DialogForm>
  )
}
