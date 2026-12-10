import type { ReactNode } from 'react'

import { OperatorSignIn } from './components/OperatorSignIn'
import { OperatorContext, useOperatorSession } from './hooks/useOperator'

export function OperatorProvider({ children }: { children: ReactNode }) {
  const operator = useOperatorSession()
  return (
    <OperatorContext.Provider value={operator}>
      {children}
      {operator.live && <OperatorSignIn operator={operator} />}
    </OperatorContext.Provider>
  )
}
