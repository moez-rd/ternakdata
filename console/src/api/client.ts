import createClient from 'openapi-fetch'
import type { components, paths } from '@/api/schema'

export type Project = components['schemas']['ProjectRead']
export type ProjectCreate = components['schemas']['ProjectCreate']
export type ProjectStatus = components['schemas']['ProjectStatus']
export type Catalog = components['schemas']['CatalogRead']
export type CatalogCreate = components['schemas']['CatalogCreate']
export type CatalogUpdate = components['schemas']['CatalogUpdate']
export type CatalogStatus = components['schemas']['CatalogStatus']
export type Me = components['schemas']['MeRead']
export type Member = components['schemas']['MemberRead']
export type MemberAdd = components['schemas']['MemberAdd']
export type ProjectRole = components['schemas']['ProjectRole']
export type Grant = components['schemas']['GrantRead']
export type GrantGive = components['schemas']['GrantGive']
export type MissingGrant = components['schemas']['MissingGrantRead']
export type Group = components['schemas']['GroupRead']
export type AccessChange = components['schemas']['AccessChangeRead']
export type User = components['schemas']['UserRead']
export type UserCreate = components['schemas']['UserCreate']
export type ServiceAccount = components['schemas']['ServiceAccountRead']
export type ServiceAccountCreate = components['schemas']['ServiceAccountCreate']
export type ServiceAccountUpdate = components['schemas']['ServiceAccountUpdate']
export type ServiceAccountRef = components['schemas']['ServiceAccountRef']
export type RunAs = components['schemas']['RunAsRead']
export type ServiceAccountDetail = components['schemas']['ServiceAccountDetail']
export type Token = components['schemas']['TokenRead']
export type TokenCreate = components['schemas']['TokenCreate']
export type Authorization = components['schemas']['AuthorizationRead']
export type ConnectedApp = components['schemas']['ConnectedAppRead']
export type McpClient = components['schemas']['McpClientRead']
export type McpClientCreate = components['schemas']['McpClientCreate']
export type QueryRun = components['schemas']['QueryRun']
export type QueryResult = components['schemas']['QueryResultRead']
export type EndpointResult = components['schemas']['EndpointResultRead']
export type TableDescription = components['schemas']['TableDescription']
export type Volume = components['schemas']['VolumeRead']
export type VolumeCreate = components['schemas']['VolumeCreate']
export type VolumeEntry = components['schemas']['EntryRead']
export type Upload = components['schemas']['UploadRead']
export type Workspace = components['schemas']['WorkspaceRead']
export type WorkspaceCreate = components['schemas']['WorkspaceCreate']
export type WorkspaceEntry = components['schemas']['WorkspaceEntryRead']
export type WorkspaceFile = components['schemas']['WorkspaceFileRead']
export type FileType = components['schemas']['WorkspaceFileTypeRead']
export type Editor = components['schemas']['Editor']
// One variant per connector, as the API declares them.
export type Connection =
  paths['/api/v1/projects/{project_id}/connections/{connection_id}']['get']['responses'][200]['content']['application/json']
export type ConnectionCreate = NonNullable<
  paths['/api/v1/projects/{project_id}/connections']['post']['requestBody']
>['content']['application/json']
export type ConnectionUpdate = components['schemas']['ConnectionUpdate']
export type RestApiSettings = components['schemas']['RestApiSettings']
export type RestAuth = NonNullable<RestApiSettings['auth']>
export type SourceObject = components['schemas']['SourceObjectRead']
export type Sample = components['schemas']['SampleRead']
export type SampleRequest = components['schemas']['SampleRequest']
export type Connector = components['schemas']['ConnectorRead']
/**
 * A connector ingestions read through, which has a source: every one but custom, whose
 * settings and secret only a Python ingestion's code uses.
 */
export type SourceConnector = Connector & {
  readable: true
  source_schema: { [key: string]: unknown }
  source_items: string
}
export type PythonIngestionSource = components['schemas']['PythonIngestionSource']
export type VolumeSourceRead = components['schemas']['VolumeSourceRead']
export type Capability = Connector['capabilities'][number]
export type Ingestion = components['schemas']['IngestionRead']
export type IngestionCreate = components['schemas']['IngestionCreate']
export type IngestionUpdate = components['schemas']['IngestionUpdate']
export type IngestionSource = Ingestion['source']
export type RestResource = components['schemas']['RestResource']
export type Paginator = NonNullable<RestResource['paginator']>
export type Run = components['schemas']['RunRead']
export type NodeResult = components['schemas']['NodeResultRead']
export type IngestionResultRead = components['schemas']['IngestionResultRead']
export type FilesResultRead = components['schemas']['FilesResultRead']
export type TransformationResultRead = components['schemas']['TransformationResultRead']
export type RunStatus = components['schemas']['RunStatus']
export type RunCause = components['schemas']['RunCause']
export type RunLog = components['schemas']['RunLogRead']
export type TargetKind = components['schemas']['TargetKind']
export type TargetRef = components['schemas']['TargetRef']
export type IngestionRunRequest = components['schemas']['IngestionRunRequest']
export type DbtRunRequest = components['schemas']['DbtRunRequest']
export type PythonRunRequest = components['schemas']['PythonRunRequest']
// What one run of a transformation is asked to do: the run request of its kind.
export type TransformationRunRequest = DbtRunRequest | PythonRunRequest
export type Job = components['schemas']['JobRead']
export type JobCreate = components['schemas']['JobCreate']
export type JobUpdate = components['schemas']['JobUpdate']
export type JobRunRequest = components['schemas']['JobRunRequest']
export type JobTrigger = components['schemas']['TriggerRead']
export type ScriptCreate = components['schemas']['ScriptCreate']
export type ScriptUpdate = components['schemas']['ScriptUpdate']
export type ScriptParameter = components['schemas']['ScriptParameter']
export type ScheduleTrigger = components['schemas']['ScheduleTrigger']
export type AfterTrigger = components['schemas']['AfterTrigger']
export type Orchestrator = components['schemas']['OrchestratorRead']
export type Endpoint = components['schemas']['EndpointRead']
export type EndpointCreate = components['schemas']['EndpointCreate']
export type EndpointUpdate = components['schemas']['EndpointUpdate']
export type EndpointParameter = components['schemas']['EndpointParameter']
export type ParameterType = components['schemas']['ParameterType']
export type Collection = components['schemas']['CollectionRead']
export type CollectionCreate = components['schemas']['CollectionCreate']
export type CollectionUpdate = components['schemas']['CollectionUpdate']
export type SharedCollection = components['schemas']['SharedCollectionRead']
export type Protocol = components['schemas']['ProtocolRead']
export type ProtocolKind = Protocol['kind']
export type Consumer = components['schemas']['ConsumerRead']
export type ConsumerAdd = components['schemas']['ConsumerAdd']
// One model per kind, told apart by `kind`.
export type Transformation =
  | components['schemas']['DbtTransformationRead']
  | components['schemas']['PythonTransformationRead']
  | components['schemas']['NotebookTransformationRead']
export type TransformationCreate =
  | components['schemas']['DbtTransformationCreate']
  | components['schemas']['PythonTransformationCreate']
  | components['schemas']['NotebookTransformationCreate']
export type PythonSettings = components['schemas']['PythonSettings']
export type PythonParameter = components['schemas']['PythonParameter']
export type TransformationUpdate = components['schemas']['TransformationUpdate']
export type TransformationKind = components['schemas']['TransformationKindRead']
export type CodeSource = components['schemas']['CodeSourceRead']
export type Version = components['schemas']['VersionRead']
export type VersionDetail = components['schemas']['VersionDetail']
export type VersionChanges = components['schemas']['VersionChangesRead']
export type Environment = components['schemas']['EnvironmentRead']
export type EnvironmentDetail = components['schemas']['EnvironmentDetail']
export type EnvironmentStatus = components['schemas']['EnvironmentStatus']

// Paths in schema.ts already start with /api/v1, and the console is served from the
// same origin as the API (the Vite proxy in development), so no base URL is needed.
export const api = createClient<paths>()

// 401: not signed in, or the session ran out. To the sign-in page, then back here.
// Never happens while the control plane has no IdP configured.
api.use({
  onResponse({ response }) {
    if (response.status === 401) {
      logIn()
    }
  },
})

const LOGIN_PAGE = `${import.meta.env.BASE_URL}login`

/** Leaves for the sign-in page (routes/login.tsx), which comes back here after signing in. */
export function logIn() {
  if (window.location.pathname === LOGIN_PAGE) {
    return
  }
  const here = window.location.pathname + window.location.search
  window.location.assign(`${LOGIN_PAGE}?${new URLSearchParams({ next: here })}`)
}

export class ApiError extends Error {
  readonly status: number
  /** The field of the request the message is about, such as a name that is taken. */
  readonly field: string | null

  constructor(status: number, message: string, field: string | null = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.field = field
  }
}

/** The message of an error about the request's `field`, to show under it; null for another. */
export function fieldError(error: unknown, field: string): string | null {
  return error instanceof ApiError && error.field === field ? error.message : null
}

type FetchResult<T> = { data?: T; error?: unknown; response: Response }

/** Returns the response data, or throws an ApiError with the API's message. */
export async function unwrap<T>(request: Promise<FetchResult<T>>): Promise<T> {
  const { data, error, response } = await request
  if (!response.ok) {
    throw new ApiError(response.status, errorMessage(error, response), errorField(error))
  }
  return data as T
}

/** The field an error answer names: {"detail": "...", "field": "display_name"}. */
function errorField(error: unknown): string | null {
  const field = (error as { field?: unknown } | undefined)?.field
  return typeof field === 'string' ? field : null
}

/** The API's message from an error answer, or its status. */
export function errorMessage(error: unknown, response: Response): string {
  const detail = (error as { detail?: unknown } | undefined)?.detail
  // Our own errors: {"detail": "Catalog 'lab' not found"}.
  if (typeof detail === 'string') {
    return detail
  }
  // Request validation (422): {"detail": [{"loc": [...], "msg": "..."}]}.
  if (Array.isArray(detail)) {
    return detail.map((item: { msg?: string }) => item.msg).join('; ')
  }
  return `${response.status} ${response.statusText}`.trim()
}
