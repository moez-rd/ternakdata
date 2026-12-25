import type { ReactNode } from 'react'
import { FormSection } from '@/components/templates/FormPage'
import { BackupDocs } from '@/features/backups/BackupDocs'

const S3 = `BACKUP_S3_ENDPOINT=https://s3.eu-central-1.amazonaws.com
BACKUP_S3_BUCKET=my-backups
BACKUP_S3_FOLDER=ternakdata
BACKUP_S3_ACCESS_KEY=...
BACKUP_S3_SECRET_KEY=...`

/** While backups are off: how to turn them on, which only someone with access to the server can. */
export function SetUpBackups() {
  return (
    <FormSection title="Set up backups">
      <p>
        If this server is lost, everything on it is lost. A backup copies all of it every day,
        encrypted, to S3 storage or a folder of your choice. You set it up on the server, in the
        folder with <code>compose.yaml</code>:
      </p>
      <ol className="flex list-decimal flex-col gap-5 pl-5">
        <Step
          title={
            <>
              Say in <code>.env</code> where backups go
            </>
          }
        >
          <Lines label="Settings for S3 storage">{S3}</Lines>
          <p className="text-muted">Or an empty folder on another disk:</p>
          <Lines label="Setting for a folder">BACKUP_FOLDER=/mnt/disk/ternakdata-backups</Lines>
        </Step>
        <Step title="Save the recovery password outside the server">
          <p className="text-muted">
            It is <code className="wrap-anywhere">BACKUP_RECOVERY_PASSWORD</code> in{' '}
            <code>.env</code>. Nobody can open a backup without it.
          </p>
        </Step>
        <Step
          title={
            <>
              Let the service read <code>.env</code> again
            </>
          }
        >
          <Lines label="Command">docker compose up -d</Lines>
          <p className="text-muted">This page then shows when the first backup is made.</p>
        </Step>
      </ol>
      <p>
        <BackupDocs to="#set-up">Rights of the S3 key, and all settings</BackupDocs>
      </p>
    </FormSection>
  )
}

function Step({ title, children }: { title: ReactNode; children: ReactNode }) {
  return (
    <li className="pl-1">
      <p className="mb-2 font-medium">{title}</p>
      <div className="flex flex-col gap-2 [&>*]:m-0">{children}</div>
    </li>
  )
}

/** Lines to copy. In the tab order, as a narrow screen scrolls them sideways. */
function Lines({ label, children }: { label: string; children: string }) {
  return (
    <pre
      tabIndex={0}
      aria-label={label}
      className="overflow-x-auto rounded-md border border-border bg-bg p-3 font-mono text-code"
    >
      {children}
    </pre>
  )
}
