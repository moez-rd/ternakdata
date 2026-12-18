import {
  AppWindow,
  Archive,
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  Bin,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronsUpDown,
  CircleAlert,
  CircleCheck,
  Clock,
  Copy,
  Download,
  Eye,
  File,
  FilePlus,
  Folder,
  FolderOpen,
  Info,
  GitBranch,
  KeyRound,
  Layers,
  LayoutDashboard,
  Link,
  Map as MapIcon,
  LogOut,
  Monitor,
  Moon,
  Menu,
  MoreHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Plug,
  Plus,
  RefreshCw,
  Save,
  Settings,
  Shapes,
  Share2,
  Sun,
  SquarePen,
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
  catalog: Shapes,
  check: Check,
  'chevron-down': ChevronDown,
  'chevron-right': ChevronRight,
  'chevrons-up-down': ChevronsUpDown,
  close: X,
  'connected-apps': Link,
  connections: Plug,
  copy: Copy,
  delete: Bin,
  download: Download,
  file: File,
  'file-new': FilePlus,
  error: CircleAlert,
  folder: Folder,
  'folder-open': FolderOpen,
  info: Info,
  ingestions: Workflow,
  jobs: Clock,
  logout: LogOut,
  'mcp-clients': AppWindow,
  members: Users,
  'move-down': ArrowDown,
  'move-up': ArrowUp,
  menu: Menu,
  more: MoreHorizontal,
  overview: LayoutDashboard,
  'panel-close': PanelLeftClose,
  'panel-open': PanelLeftOpen,
  play: Play,
  plus: Plus,
  preview: Eye,
  projects: Layers,
  query: Terminal,
  refresh: RefreshCw,
  rename: SquarePen,
  save: Save,
  'service-accounts': KeyRound,
  settings: Settings,
  success: CircleCheck,
  shared: Share2,
  sharing: Webhook,
  table: Table,
  'theme-dark': Moon,
  'theme-light': Sun,
  'theme-system': Monitor,
  transformations: GitBranch,
  upload: Upload,
  users: Users,
  volume: Archive,
  warning: TriangleAlert,
  workspace: MapIcon,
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
