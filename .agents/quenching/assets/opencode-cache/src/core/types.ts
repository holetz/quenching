// One chat's last request, as the band needs it. Kept in the host's storage, so a restart keeps the countdown.
export type Rec = {
  at: number // ms epoch when the last request ended (the cache refresh)
  prefix: number // tokens the next request re-sends
  out: number // last reply's output tokens: written, not read, by the next request
  model: string
  read: number
  write: number
  ttlMin: number // 60, or 5 when the reply wrote the 5-minute cache or the checkout forces it
  warned: boolean // expiry pop-up already shown for this request
  window?: number // the model's context window in tokens
  resetBy?: 'model' | 'compact' // cache gone before its time ran out; cleared by the next reply
}
