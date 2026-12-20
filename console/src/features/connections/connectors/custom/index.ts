import { CustomSettingsDetails } from '@/features/connections/connectors/custom/SettingsDetails'
import type { ConnectorOverride } from '@/features/connections/connectors/types'

export const custom: ConnectorOverride = {
  SettingsDetails: CustomSettingsDetails,
}
