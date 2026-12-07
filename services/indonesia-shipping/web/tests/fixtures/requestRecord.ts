export interface RequestRecord {
  method: string
  path: string
  query: Record<string, string>
  body: any
  headers: Record<string, string>
}
