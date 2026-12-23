import { SecretField } from '@/components/SecretField'
import { Banner } from '@/components/ui/Banner'
import { Checkbox } from '@/components/ui/Checkbox'

/** The optional secret of a repository, such as its access token. A saved one is never shown:
 * leaving the field empty keeps it, and it can be removed. */
export function SavedSecretField({
  label,
  hint,
  has,
  isMoved,
  value,
  remove,
  onChange,
}: {
  label: string
  hint: string
  /** One is saved. */
  has: boolean
  /** The form names another repository, for which the saved one is not kept. */
  isMoved: boolean
  value: string
  /** Removes the saved one. */
  remove: boolean
  onChange: (value: string, remove: boolean) => void
}) {
  const name = label.toLowerCase()
  const isKept = has && !isMoved && !remove
  return (
    <>
      {(isMoved || !remove) && (
        <SecretField
          label={isKept ? `New ${name}` : label}
          required={false}
          value={value}
          onChange={(next) => onChange(next, remove)}
          hint={isKept ? 'Leave empty to keep the saved one.' : hint}
        />
      )}
      {has &&
        (isMoved ? (
          <Banner tone="warn" className="mb-0">
            The saved {name} is removed with a new repository URL: enter one for the new repository
            if it needs it.
          </Banner>
        ) : (
          <Checkbox checked={remove} onCheckedChange={(next) => onChange('', next)}>
            Remove the saved {name}
          </Checkbox>
        ))}
    </>
  )
}
