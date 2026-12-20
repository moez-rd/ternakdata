import type { PythonParameter, Transformation } from '@/api/client'

/** A parameter's value in a run request, as JSON has it: a date is "2026-12-31". */
export type ParameterValue = string | number | boolean
export type ParameterValues = Record<string, ParameterValue>

/** The parameters a run of the transformation may set: a Python or notebook one's; none
 * for dbt. */
export function parametersOf(transformation: Transformation): PythonParameter[] {
  return transformation.kind === 'dbt' ? [] : transformation.settings.parameters
}

/** A parameter's default, written as text in the settings, as a run request's value. */
export function defaultOf(parameter: PythonParameter): ParameterValue | undefined {
  const text = parameter.default
  if (text === null || text === undefined) {
    return undefined
  }
  switch (parameter.type) {
    case 'integer':
    case 'number':
      return Number(text)
    case 'boolean':
      return text.toLowerCase() === 'true'
    default:
      return text
  }
}

/** The values a form starts with: those given, else the defaults. A boolean is never unset. */
export function initialValues(
  parameters: PythonParameter[],
  given: Record<string, unknown> = {},
): ParameterValues {
  const values: ParameterValues = {}
  for (const parameter of parameters) {
    const value = given[parameter.name] ?? defaultOf(parameter)
    if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
      values[parameter.name] = value
    } else if (parameter.type === 'boolean') {
      values[parameter.name] = false
    }
  }
  return values
}

/** Whether a run must be given values: a parameter has no default. */
export function needsValues(parameters: PythonParameter[]): boolean {
  return parameters.some((parameter) => parameter.default === null || parameter.default === undefined)
}
