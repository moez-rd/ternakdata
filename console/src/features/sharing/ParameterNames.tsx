import type { EndpointParameter } from '@/api/client'

/** An endpoint's parameters in a table cell, by name. */
export function ParameterNames({ parameters }: { parameters: EndpointParameter[] }) {
  if (parameters.length === 0) {
    return <span className="text-muted">-</span>
  }
  return parameters.map((parameter, index) => (
    <span key={parameter.name}>
      {index > 0 && ', '}
      <code>{parameter.name}</code>
    </span>
  ))
}
