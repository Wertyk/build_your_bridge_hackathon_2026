export function shortHash(hash: string) {
  return hash.length > 17 ? `${hash.slice(0, 10)}…${hash.slice(-6)}` : hash
}

export function stellarTransactionUrl(hash: string, network = 'testnet') {
  return `https://stellar.expert/explorer/${network === 'mainnet' || network === 'public' ? 'public' : 'testnet'}/tx/${encodeURIComponent(hash)}`
}

export function batchUrl(id: string) {
  return `/app/batches#batch-${encodeURIComponent(id)}`
}

export function payoutUrl(id: string) {
  return `/app/payouts/${encodeURIComponent(id)}`
}

export function passportUrl(id: string) {
  return `/app/passports/${encodeURIComponent(id)}`
}
