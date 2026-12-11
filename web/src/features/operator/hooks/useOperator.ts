import { createContext, useContext, useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from 'react'

import { ApiResponseError } from '@/data/api'
import { getOperatorToken, subscribeOperatorToken } from '@/data/operator'
import { useApi } from '@/data/useApi'
import { useAppMode } from '@/features/demo/hooks/useAppMode'

type Action = (operatorName: string) => Promise<void>
type SignInRequest = { retry?: Action; rejected?: boolean; upload?: boolean }

const rejectedToken = 'That token was not accepted. Check it with your Countersign operator; tokens are case-sensitive.'
const uploadRejectedToken = `${rejectedToken} Your upload will continue after sign-in.`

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
  const hasToken = useSyncExternalStore(subscribeOperatorToken, api.hasOperatorToken)
  const [name, setName] = useState<string | null>(null)
  const [request, setRequest] = useState<SignInRequest | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [switchNotice, setSwitchNotice] = useState<string | null>(null)
  const tokenInput = useRef<HTMLInputElement>(null)
  const requestId = useRef(0)
  const checking = useRef(false)
  const signedIn = live && hasToken && name !== null

  useEffect(() => {
    if (!live || !api.hasOperatorToken()) return
    let active = true
    const id = requestId.current
    api.getOperator().then(({ name }) => {
      if (active && id === requestId.current && api.hasOperatorToken()) setName(name)
    }, (failure: unknown) => {
      if (active && id === requestId.current && failure instanceof ApiResponseError && failure.status === 401) {
        api.setOperatorToken(null)
      }
    })
    return () => { active = false }
  }, [api, live])

  useEffect(() => {
    if (!switchNotice) return
    const timer = setTimeout(() => setSwitchNotice(null), 4_000)
    return () => clearTimeout(timer)
  }, [switchNotice])

  useEffect(() => () => { requestId.current += 1 }, [])

  async function execute(action: Action, operatorName: string, upload?: boolean) {
    try {
      await action(operatorName)
    } catch (failure) {
      if (!(failure instanceof ApiResponseError) || failure.status !== 401) throw failure
      if (!api.hasOperatorToken()) setName(null)
      setError(null)
      setRequest({ retry: action, rejected: true, upload })
    }
  }

  function run(action: Action, options?: { upload: boolean }) {
    if (!live) return
    if (signedIn && name && api.hasOperatorToken()) void execute(action, name, options?.upload)
    else setRequest({ retry: action, upload: options?.upload })
  }

  function openSignIn() {
    if (live) setRequest({})
  }

  function closeSignIn() {
    requestId.current += 1
    checking.current = false
    if (tokenInput.current) tokenInput.current.value = ''
    setPending(false)
    setError(null)
    setRequest(null)
  }

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const token = tokenInput.current?.value.trim()
    if (!live || !request || checking.current) return
    if (!token) {
      setError('Enter your operator token.')
      return
    }
    const sameOperator = `You are already signed in as ${name}. Use a different operator token to switch.`
    if (signedIn && token === getOperatorToken()) {
      setError(sameOperator)
      return
    }
    const id = ++requestId.current
    checking.current = true
    setPending(true)
    setError(null)
    let operatorName: string
    try {
      const identity = await api.getOperator(token)
      if (id !== requestId.current) return
      if (signedIn && identity.name === name) {
        setError(sameOperator)
        checking.current = false
        setPending(false)
        return
      }
      api.setOperatorToken(token)
      operatorName = identity.name
      setName(operatorName)
      if (signedIn) setSwitchNotice(`${identity.name} is signing now`)
    } catch (failure) {
      if (id !== requestId.current) return
      setError(failure instanceof ApiResponseError && failure.status === 401
        ? request.upload ? uploadRejectedToken : rejectedToken
        : 'Could not verify or save your operator token. Try again.')
      checking.current = false
      setPending(false)
      return
    }

    closeSignIn()
    if (request.retry) void execute(request.retry, operatorName, request.upload)
  }

  function signOut() {
    api.setOperatorToken(null)
    setName(null)
    setSwitchNotice(null)
    closeSignIn()
  }

  return {
    live, signedIn, name: signedIn ? name : null, switchNotice, request, error, pending, tokenInput,
    rejectionMessage: request?.upload ? uploadRejectedToken : rejectedToken,
    run, openSignIn, closeSignIn, signIn, signOut,
  }
}
