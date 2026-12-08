import request, { requestData } from './request'

export type AccountRole = 'user' | 'counselor' | 'admin'
export type AccountStatus = 'active' | 'inactive'

export interface AdminAccount {
  id: number
  username: string
  email: string
  role: AccountRole | 'super_admin'
  status: AccountStatus | 'deleted'
  tenant_id: number
  nickname: string | null
  has_counselor_profile: boolean
  must_change_password: boolean
  last_login_at: string | null
  created_at: string | null
}

export interface AccountListResult {
  items: AdminAccount[]
  total: number
  page: number
  page_size: number
}

export interface AccountListQuery {
  page?: number
  page_size?: number
  role?: AccountRole
  status?: AccountStatus
  keyword?: string
}

export interface AccountCreatePayload {
  username: string
  email: string
  password: string
  role: AccountRole
  nickname?: string
  license_number?: string
  specialty?: string
}

export interface AccountMutationResult {
  id: number
  username: string
  role: string
  status: string
  must_change_password: boolean
}

export const adminAccountsApi = {
  list: (params: AccountListQuery) =>
    requestData<AccountListResult>(request.get('/admin/accounts', { params })),

  create: (payload: AccountCreatePayload) =>
    requestData<AccountMutationResult>(request.post('/admin/accounts', payload)),

  updateStatus: (id: number, status: AccountStatus) =>
    requestData<AccountMutationResult>(
      request.patch(`/admin/accounts/${id}/status`, { status })
    ),

  updateRole: (id: number, role: AccountRole) =>
    requestData<AccountMutationResult>(
      request.patch(`/admin/accounts/${id}/role`, { role })
    ),

  resetPassword: (id: number, newPassword: string) =>
    requestData<AccountMutationResult>(
      request.post(`/admin/accounts/${id}/reset-password`, { new_password: newPassword })
    ),
}
