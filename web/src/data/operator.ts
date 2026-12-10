const tokenKey = 'countersign.operator-token'
const listeners = new Set<() => void>()

export function getOperatorToken() {
  try {
    return sessionStorage.getItem(tokenKey)
  } catch {
    return null
  }
}

export function hasOperatorToken() {
  return Boolean(getOperatorToken())
}

export function setOperatorToken(token: string | null) {
  if (token) sessionStorage.setItem(tokenKey, token)
  else sessionStorage.removeItem(tokenKey)
  listeners.forEach((notify) => notify())
}

export function subscribeOperatorToken(notify: () => void) {
  listeners.add(notify)
  return () => { listeners.delete(notify) }
}
