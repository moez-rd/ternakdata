import { useState } from 'react'
import type { Endpoint, EndpointParameter } from '@/api/client'
import {
  fromDraft,
  parametersInSql,
  toDraft,
  type ParameterDraft,
} from '@/features/sharing/endpoints'
import { slugify } from '@/lib/slug'

export type EndpointValues = {
  display_name: string
  slug: string
  description: string
  sql: string
  parameters: EndpointParameter[]
  max_rows: number
}

/**
 * Shared state and builders for creating or editing a query endpoint, used by both `FormPage`
 * (new endpoint) and the endpoint Settings tab.
 */
export function useEndpointForm(endpoint?: Endpoint) {
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [description, setDescription] = useState(endpoint?.description ?? '')
  const [sql, setSql] = useState(endpoint?.sql ?? '')
  const [parameters, setParameters] = useState<ParameterDraft[]>(
    endpoint?.parameters.map(toDraft) ?? [],
  )
  const [maxRows, setMaxRows] = useState(endpoint?.max_rows ?? 1000)

  const slug = editedSlug ?? slugify(displayName)
  const declared = new Set(parameters.map((parameter) => parameter.name))
  const missing = parametersInSql(sql).filter((name) => !declared.has(name))

  function change(index: number, update: Partial<ParameterDraft>) {
    setParameters(parameters.map((p, i) => (i === index ? { ...p, ...update } : p)))
  }

  function buildValues(): EndpointValues {
    return {
      display_name: displayName,
      slug,
      description,
      sql,
      parameters: parameters.map(fromDraft),
      max_rows: maxRows,
    }
  }

  function syncFrom(updated: Endpoint) {
    setDescription(updated.description)
    setSql(updated.sql)
    setParameters(updated.parameters.map(toDraft))
    setMaxRows(updated.max_rows)
  }

  return {
    isEditing: Boolean(endpoint),
    displayName,
    setDisplayName,
    slug,
    setEditedSlug,
    description,
    setDescription,
    sql,
    setSql,
    parameters,
    setParameters,
    maxRows,
    setMaxRows,
    missing,
    change,
    buildValues,
    syncFrom,
  }
}

export type EndpointFormState = ReturnType<typeof useEndpointForm>
