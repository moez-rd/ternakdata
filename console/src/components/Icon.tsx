import {
  AppWindow,
  Archive,
  ArrowLeft,
  Bin,
  Check,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  Clock,
  Copy,
  Database,
  Download,
  Eye,
  File,
  Folder,
  FolderOpen,
  GitBranch,
  KeyRound,
  Layers,
  LayoutDashboard,
  Link,
  LogOut,
  Menu,
  Play,
  Plug,
  Plus,
  RefreshCw,
  Settings,
  Share2,
  Table,
  Terminal,
  TriangleAlert,
  Users,
  Webhook,
  Upload,
  Workflow,
  X,
  type IconProps,
} from '@keyline-icons/react/sharp'
import { cn } from '@/lib/cn'

const ICONS = {
  back: ArrowLeft,
  catalogs: Database,
  check: Check,
  'chevron-down': ChevronDown,
  'chevron-right': ChevronRight,
  close: X,
  'connected-apps': Link,
  connections: Plug,
  copy: Copy,
  delete: Bin,
  download: Download,
  file: File,
  error: CircleAlert,
  folder: Folder,
  'folder-open': FolderOpen,
  ingestions: Workflow,
  jobs: Clock,
  logout: LogOut,
  'mcp-clients': AppWindow,
  members: Users,
  menu: Menu,
  overview: LayoutDashboard,
  play: Play,
  plus: Plus,
  preview: Eye,
  projects: Layers,
  query: Terminal,
  refresh: RefreshCw,
  'service-accounts': KeyRound,
  settings: Settings,
  shared: Share2,
  sharing: Webhook,
  table: Table,
  transformations: GitBranch,
  upload: Upload,
  users: Users,
  volume: Archive,
  warning: TriangleAlert,
} as const

export type IconName = keyof typeof ICONS

/**
 * Renders a sharp-stroke Keyline icon with the console's default size and stroke weight.
 * Decorative by default (`aria-hidden="true"`), since console controls pair icons with text.
 */
export function Icon({
  name,
  size = 16,
  strokeWidth = 1.5,
  className,
  ...props
}: IconProps & { name: IconName }) {
  const Component = ICONS[name]
  return (
    <Component
      size={size}
      strokeWidth={strokeWidth}
      aria-hidden="true"
      className={cn('shrink-0 align-middle', className)}
      {...props}
    />
  )
}
