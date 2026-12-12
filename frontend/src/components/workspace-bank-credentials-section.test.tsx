import { fireEvent, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { renderWithProviders } from '@/test/utils'

const { list, save, clear } = vi.hoisted(() => ({ list: vi.fn(), save: vi.fn(), clear: vi.fn() }))
vi.mock('@/lib/api', () => ({ workspaceBankCredentials: { list, save, clear } }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

import { WorkspaceBankCredentialsSection } from './workspace-bank-credentials-section'

const status = (over: Record<string, unknown> = {}) => ({
  name: 'pluggy',
  configured: false,
  fields: { pluggy_client_id: { configured: false }, pluggy_client_secret: { configured: false } },
  instance_configured: true,
  can_store_secrets: true,
  connections: 0,
  ...over,
})

describe('WorkspaceBankCredentialsSection', () => {
  beforeEach(() => {
    list.mockReset().mockResolvedValue([status()])
    save.mockReset().mockResolvedValue(status({ configured: true }))
    clear.mockReset().mockResolvedValue(undefined)
  })

  it('saves both fields at once and clears the inputs', async () => {
    renderWithProviders(<WorkspaceBankCredentialsSection canEdit />)
    expect(await screen.findByText("This workspace uses the instance's Pluggy application.")).toBeInTheDocument()

    const button = screen.getByRole('button', { name: 'Save' })
    expect(button).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Client ID'), { target: { value: ' my-id ' } })
    expect(button).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Client secret'), { target: { value: 'my-secret' } })
    fireEvent.click(button)

    await waitFor(() => expect(save).toHaveBeenCalledWith('pluggy', { pluggy_client_id: 'my-id', pluggy_client_secret: 'my-secret' }))
    await waitFor(() => expect(screen.getByLabelText('Client ID')).toHaveValue(''))
    expect(screen.queryByRole('button', { name: "Use the instance's" })).not.toBeInTheDocument()
  })

  it('shows its own application, the connections on it, and goes back to the instance', async () => {
    list.mockResolvedValue([status({ configured: true, connections: 2 })])
    renderWithProviders(<WorkspaceBankCredentialsSection canEdit />)
    expect(await screen.findByText('This workspace uses its own Pluggy application.')).toBeInTheDocument()
    expect(screen.getByText(/Connections made on this application: 2/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: "Use the instance's" }))
    await waitFor(() => expect(clear).toHaveBeenCalledWith('pluggy'))
  })

  it('cannot be edited without a strong SECRET_KEY or write access', async () => {
    list.mockResolvedValue([status({ can_store_secrets: false, instance_configured: false })])
    renderWithProviders(<WorkspaceBankCredentialsSection canEdit />)
    expect(await screen.findByText(/SECRET_KEY of at least 32 characters/)).toBeInTheDocument()
    expect(screen.getByText(/Neither this workspace nor the instance/)).toBeInTheDocument()
    expect(screen.getByLabelText('Client ID')).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
  })
})
