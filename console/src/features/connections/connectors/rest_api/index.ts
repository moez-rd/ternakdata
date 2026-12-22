/**
 * REST API forms: its auth is a choice of shapes with a secret label of each, and its
 * resources are edited and tried one card each, which the generated forms cannot do.
 */
import type { RestResource } from '@/api/client'
import { ResourceEditor } from '@/features/connections/connectors/rest_api/ResourceEditor'
import { resourceColumns } from '@/features/connections/connectors/rest_api/resourceColumns'
import { newResource, resourceProblem } from '@/features/connections/connectors/rest_api/resources'
import { RestApiSettingsDetails } from '@/features/connections/connectors/rest_api/SettingsDetails'
import { RestApiSettingsFields } from '@/features/connections/connectors/rest_api/SettingsFields'
import type { ConnectorOverride } from '@/features/connections/connectors/types'

export const restApi: ConnectorOverride = {
  SettingsFields: RestApiSettingsFields,
  SettingsDetails: RestApiSettingsDetails,
  SourceFields: ResourceEditor,
  itemColumns: resourceColumns,
  newSource: () => ({ resources: [newResource()] }),
  sourceProblem: (source) => {
    const resources = (source.resources ?? []) as RestResource[]
    if (resources.length === 0) {
      return 'add a resource'
    }
    return resources.map((r) => resourceProblem(r, resources)).find((p) => p !== null) ?? null
  },
}
