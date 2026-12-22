import type { IconProps } from '@keyline-icons/react/sharp'
import type { ReactNode } from 'react'

// Drawn for the console on Keyline's 24px canvas, for 16px at a 1.5 stroke: the set has none
// that tells a workspace from a folder.

function WorkspaceSvg({ size = 24, strokeWidth = 1.5, children, ...props }: IconProps & { children: ReactNode }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinejoin="round"
      {...props}
    >
      {/* The editor's file list. */}
      <path d="M2.25 3.75H8.25V20.25H2.25Z" fill="currentColor" stroke="none" />
      {children}
    </svg>
  )
}

/** An editor window. */
export function WorkspacePrivate(props: IconProps) {
  return (
    <WorkspaceSvg {...props}>
      <path d="M2.25 3.75H21.75V20.25H2.25ZM12 8.25H18M12 12.75H16.5" />
    </WorkspaceSvg>
  )
}

/** An editor window with a user. */
export function WorkspaceShared(props: IconProps) {
  return (
    <WorkspaceSvg {...props}>
      <path d="M11.25 20.25H2.25V3.75H21.75V8.25M12 8.25H15" />
      <circle cx="18" cy="12.75" r="2.25" />
      <path d="M12.75 21.75V21C12.75 18.9 14.4 17.25 16.5 17.25H19.5C21.6 17.25 23.25 18.9 23.25 21V21.75Z" />
    </WorkspaceSvg>
  )
}
