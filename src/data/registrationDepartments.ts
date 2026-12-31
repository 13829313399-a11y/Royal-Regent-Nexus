export type RegistrationDepartmentId =
  | 'management'
  | 'engineering'
  | 'sales-business'
  | 'production'
  | 'three-d-printing'
  | 'pmc-warehouse'
  | 'shipping'
  | 'qa'
  | 'qc'
  | 'carton'

export interface RegistrationDepartment {
  id: RegistrationDepartmentId
  name: string
  shortName: string
}

export const registrationDepartments: readonly RegistrationDepartment[] = [
  { id: 'management', name: '总务', shortName: '总务' },
  { id: 'engineering', name: '工程部', shortName: '工程' },
  { id: 'sales-business', name: '业务部', shortName: '业务' },
  { id: 'production', name: '生产部（啤喷装）', shortName: '啤喷装' },
  { id: 'three-d-printing', name: '3D打印部', shortName: '3D打印' },
  { id: 'pmc-warehouse', name: '仓库', shortName: '仓库' },
  { id: 'shipping', name: '船务部', shortName: '船务' },
  { id: 'qa', name: 'QA部', shortName: 'QA' },
  { id: 'qc', name: 'QC部', shortName: 'QC' },
  { id: 'carton', name: '纸箱部', shortName: '纸箱' },
]

export const registrationDepartmentMap = Object.fromEntries(
  registrationDepartments.map((department) => [department.id, department]),
) as Record<RegistrationDepartmentId, RegistrationDepartment>

export function registrationDepartmentLabel(departmentId: string) {
  return registrationDepartmentMap[departmentId as RegistrationDepartmentId]?.name ?? departmentId
}
