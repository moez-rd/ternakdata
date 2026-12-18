// The SQL being written on a project's Query page, kept in this browser tab, so leaving the
// page keeps it and other pages can hand it a query to start from.

function key(project: string): string {
  return `ternakdata.query.${project}`
}

export function loadSql(project: string): string {
  return sessionStorage.getItem(key(project)) ?? ''
}

export function saveSql(project: string, sql: string): void {
  sessionStorage.setItem(key(project), sql)
}
