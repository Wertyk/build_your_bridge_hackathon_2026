import { createContext, useContext, useRef, useState, useSyncExternalStore, type FormEvent } from 'react'

import { ApiResponseError } from '@/data/api'
import { subscribeOperatorToken } from '@/data/operator'
import { useApi } from '@/data/useApi'
import { useAppMode } from '@/features/demo/hooks/useAppMode'

type Action = () => Promise<void>
type SignInRequest = { retry?: Action; rejected?: boolean }

export const OperatorContext = createContext<ReturnType<typeof useOperatorSession> | null>(null)

export function useOperator() {
  const operator = useContext(OperatorContext)
  if (!operator) throw new Error('useOperator requires OperatorProvider')
  return operator
}

export function useOperatorSession() {
  const api = useApi()
  const mode = useAppMode()
  const live = mode.status === 'ready' && mode.meta.mode === 'live'
  const signedIn = useSyncExternalStore(subscribeOperatorToken, api.hasOperatorToken)
  const [request, setRequest] = useState<SignInRequest | null>(null)
  const [error, setError] = useState<string | null>(null)
  const tokenInput = useRef<HTMLInputElement>(null)

  async function execute(action: Action) {
    try {
      await action()
    } catch (error) {
      if (!(error instanceof ApiResponseError) || error.status !== 401) throw error
      setError(null)
      setRequest({ retry: action, rejected: true })
    }
  }

  function run(action: Action) {
    if (!live) return
    if (api.hasOperatorToken()) void execute(action)
    else setRequest({ retry: action })
  }

  function openSignIn() {
    if (live) setRequest({})
  }

  function closeSignIn() {
    if (tokenInput.current) tokenInput.current.value = ''
    setError(null)
    setRequest(null)
  }

  function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const token = tokenInput.current?.value.trim()
    if (!live || !request) return
    if (!token) {
      setError('Enter your operator token.')
      return
    }
    try {
      api.setOperatorToken(token)
    } catch {
      setError('Could not save your operator token. Check that session storage is available.')
      return
    }
    closeSignIn()
    if (request.retry) void execute(request.retry)
  }

  function signOut() {
    api.setOperatorToken(null)
    closeSignIn()
  }

  return { live, signedIn, request, error, tokenInput, run, openSignIn, closeSignIn, signIn, signOut }
}
